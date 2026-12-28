import { useEffect, useState } from 'react'
import { Button, Checkbox, Input, InputNumber, Select } from '@arco-design/web-react'
import { api, errorText, type Conflict, type FunctionField, type FunctionInputs, type FunctionRef, type Run, type RunEvent, type SceneSnapshot } from './api'
import { ErrorBanner, Fields, Panel } from './components'
import { assignmentDiff, decisionContext } from './decisionContext'
import { publishedForScene, trialInputError } from './functionDraft'
import { preparationSummary } from './replayFile'

export function useValidation(ref?: FunctionRef, kind?: string, sceneId?:string) {
  const [attempt, retry] = useState(0)
  const [result, setResult] = useState<{key:string; error?:string; fields?:FunctionField[]}>()
  const code = ref?.code, revision = ref?.revision
  const key = JSON.stringify([code, revision, kind, sceneId, attempt])
  useEffect(() => {
    if (!code || !revision) return
    const controller = new AbortController()
    api.functions(controller.signal).then(rows => {
      if (controller.signal.aborted) return
      const fn = publishedForScene(rows,{kind:kind ?? '',id:sceneId ?? ''}).find(row => row.code === code && row.revision === revision)
      if (!fn) setResult({key, error: '本体服务缺少此版本的核验函数。请恢复绑定版本，或重新发布场景。'})
      else setResult({key, fields: fn.input_fields?.filter(f => !f.hidden) ?? (kind === 'shelter-allocation'
        ? [{code:'closed_site_id',label:'模拟关闭安置点',type:'object',object_type:'shelter'}] : [])})
    }).catch(error => { if (!controller.signal.aborted) setResult({key, error:errorText(error)}) })
    return () => controller.abort()
  }, [code, revision, kind, sceneId, key])
  const current = result?.key === key ? result : undefined
  return {fields:current?.fields ?? [], loading: Boolean(ref) && !current, error:current?.error, retry:() => retry(attempt + 1)}
}

export function ConditionFields({fields, snapshot, inputs, onChange, previous = {}, disabled}: {
  fields: FunctionField[]; snapshot: SceneSnapshot; inputs: FunctionInputs; onChange: (value:FunctionInputs) => void
  previous?: FunctionInputs; disabled?: boolean
}) {
  return <>{fields.map(field => {
    const value = inputs[field.code]
    const multi = field.type === 'object_list'
    const update = (next?: string | string[] | number | boolean) => {
      const {[field.code]: old, ...rest} = inputs
      onChange(next == null || next === '' || (Array.isArray(next) && !next.length) ? rest : {...rest, [field.code]:next})
    }
    const locked = previous[field.code]
    const options = snapshot.objects.filter(o => o.type === field.object_type).map(o => ({
      value:o.id, label:o.name, disabled: Array.isArray(locked) ? locked.includes(o.id) : locked === o.id,
    }))
    return <div key={field.code} className="condition-row">
      <b>{field.label}{field.required && '（必填）'}</b>
      {multi || field.type === 'object'
        ? <Select aria-label={field.label} allowClear disabled={disabled} mode={multi ? 'multiple' : undefined}
          value={typeof value === 'boolean' ? undefined : value} options={options} onChange={update} placeholder={field.required ? '请选择' : '不额外限制'}/>
        : field.type === 'boolean'
          ? <Select aria-label={field.label} disabled={disabled} allowClear value={value === undefined ? undefined : String(value)}
            options={[{value:'true',label:'是'},{value:'false',label:'否'}]} onChange={val => update(val == null ? undefined : val === 'true')}/>
          : ['number','integer'].includes(field.type)
            ? <InputNumber aria-label={field.label} disabled={disabled} style={{width:'100%'}}
              value={typeof value==='number' ? value : undefined} onChange={val=>update(Number.isFinite(val) ? val : undefined)}/>
            : <Input aria-label={field.label} disabled={disabled} value={String(value ?? '')} onChange={update}/>}
    </div>
  })}</>
}

function sitesClosed(inputs: FunctionInputs) {
  return new Set([inputs.closed_site_id, inputs.closed_site_ids, inputs.closed_hubs].flat().filter(v => typeof v === 'string'))
}

export function Recalculate({run, snapshot, prepared}: {run:Run; snapshot:SceneSnapshot; prepared?:RunEvent}) {
  const ref = run.validation?.function ?? snapshot.scene.delivery?.validation?.function ?? snapshot.scene.delivery?.discussion?.function
  const {fields, error, loading, retry} = useValidation(ref, snapshot.scene.kind,snapshot.scene.id)
  const [extra,setExtra] = useState<FunctionInputs>({})
  const [reason,setReason] = useState('')
  const [busy,setBusy] = useState(false)
  const [failure,setFailure] = useState('')
  const old = run.function_inputs ?? (prepared?.payload.inputs as FunctionInputs) ?? {}
  const previous = {...old, closed_site_ids:[...sitesClosed(old)]}
  const inputError = trialInputError(fields,{...old,...extra})
  async function create() {
    setBusy(true)
    setFailure('')
    try {
      const child = await api.recalculate(run.id, extra, reason.trim())
      window.location.hash = 'tasks/runs/' + encodeURIComponent(child.id)
    } catch (err) { setFailure(errorText(err)) }
    finally { setBusy(false) }
  }
  return <details className="decision-summary">
    <summary>发起独立复算 · 保留原任务</summary>
    <p>沿用原场景版本、团队、模型与已有条件。新增停用点将累加，原任务和裁决保留，新任务重新核验。</p>
    <p>原条件 · {prepared && preparationSummary(prepared.payload)?.facts || (Object.keys(old).length ? JSON.stringify(old) : '无额外条件')}</p>
    {loading && <p role="status">核对原版本函数…</p>}
    {error && <ErrorBanner action={<Button onClick={retry}>重试</Button>}>{error}</ErrorBanner>}
    <ConditionFields fields={fields} inputs={extra} previous={previous} snapshot={snapshot} onChange={setExtra} disabled={busy}/>
    {inputError && <p>{inputError}</p>}
    <Input.TextArea aria-label="复算依据" value={reason} onChange={setReason} placeholder="写明复算原因和新增条件" maxLength={4000}/>
    {failure && <ErrorBanner>{failure}</ErrorBanner>}
    <Button type="primary" loading={busy} onClick={() => void create()} disabled={!!error || !!inputError || loading || reason.trim().length < 2}>创建复算任务</Button>
  </details>
}

export function PlacementChanges({ conflict }: { conflict?: Conflict }) {
  if (!conflict?.changes?.length) return null
  const household = conflict.changes.every(row => typeof row.people === 'number')
  const proposer = (key: string) => conflict.options.find(o => o.id === key)?.proposer
  return <div className="placement-changes">
    <table>
      <caption>{household ? '去向有变化的家庭' : '两案去向差异'} · {conflict.changes.length} {household ? '户' : '项'}</caption>
      <thead><tr><th>{household ? '家庭' : '对象'}</th><th>A · {proposer('domain_plan') ?? '领域方案'}</th><th>B · {proposer('metric_plan') ?? '指标方案'}</th></tr></thead>
      <tbody>{conflict.changes.map(row => <tr key={row.id}>
        <th scope="row">{row.name}{household && <small> {row.people} 人 · 优先级 {row.priority}{row.accessible ? ' · 需要无障碍' : ''}</small>}</th>
        {[row.domain_plan, row.metric_plan].map((site, i) =>
          <td key={i}>{site ? site.name : <strong>{household ? '等待安置' : '未分配'}</strong>}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}

type Option = Conflict['options'][number]

function PreviousApproval({run,candidate,household}: {run:Run;candidate:Option;household:boolean}) {
  const [previous,setPrevious] = useState<Option>()
  const [failure,setFailure] = useState('')
  useEffect(() => {
    if (!run.parent_run_id) return
    const controller = new AbortController()
    api.run(run.parent_run_id,controller.signal).then(parent => {
      if (controller.signal.aborted) return
      const choice = parent.conflicts?.find(c=>c.status==='decided' && c.decision)
      const option = choice?.options.find(o=>o.id===choice.decision?.option_id)
      if (!option || parent.id!==run.parent_run_id || parent.scene_id!==run.scene_id || parent.scene_revision!==run.scene_revision) {
        setFailure('未找到同版本的原批准方案。')
      } else setPrevious(option)
    }).catch(() => {if (!controller.signal.aborted) setFailure('原任务暂时无法读取。')})
    return () => controller.abort()
  },[run.parent_run_id,run.scene_id,run.scene_revision])
  if (!run.parent_run_id) return null
  if (!previous) return <p role="status">{failure || '正在读取上次批准的结果…'}</p>
  const changes = assignmentDiff(previous,candidate)
  return <div className="placement-changes">
    {household && previous.served != null && candidate.served != null
      ? <p>安置人数 · 上次批准 {previous.served} 人 → 本次 {candidate.served} 人</p>
      : <p>上次批准 · {previous.summary || previous.title}</p>}
    {changes.length > 0 && <table>
      <caption>相较原批准方案，{changes.length} {household?'户':'项'}去向发生变化</caption>
      <thead><tr><th>{household?'家庭':'对象'}</th><th>上次批准</th><th>本次重算</th></tr></thead>
      <tbody>{changes.map(row => <tr key={row.key}><th scope="row">{row.name}</th><td>{row.from}</td><td>{row.to}</td></tr>)}</tbody>
    </table>}
  </div>
}

function MetricComparison({initial,result,amended=false}:{
  initial?:Record<string,unknown>; result?:Record<string,unknown>; amended?:boolean
}) {
  if(!result)return null
  if(!initial)return amended?<Fields values={result}/>:null
  const rows=Object.entries(result).flatMap(([label,value])=>{
    const base=initial[label]
    return typeof base==='number' && typeof value==='number' ? [{label,base,value}] : []
  })
  const details=Object.fromEntries(Object.entries(result).filter(([key])=>!rows.some(row=>row.label===key)))
  return <>
    {!!rows.length && <div className="proposal-comparison">
      {rows.map(({label,base,value})=><div key={label}>
        <span>{label}</span>
        <b>{amended?'原':'A'} {base.toLocaleString()} <em>·</em> {amended?'新':'B'} {value.toLocaleString()}</b>
        <small>{value===base?(amended?'不变':'相同'):(amended?'较原案':'B 比 A ')+(value>base?'多 ':'少 ')+Math.abs(value-base).toLocaleString()}</small>
      </div>)}
    </div>}
    {amended&&Object.keys(details).length>0&&<Fields values={details}/>}
  </>
}

export function ConflictPanel({conflict, run, snapshot, prepared, onSubmitted, onEvidence, reviewData}: {
  reviewData?: Record<string,unknown>
  conflict: Conflict; run:Run; snapshot?:SceneSnapshot; prepared?:RunEvent; onSubmitted:()=>Promise<void>; onEvidence:(seq:number)=>void
}) {
  const [choice, setChoice] = useState('')
  const [adjusted, setAdjusted] = useState<Record<string,string>>()
  const [rationale, setRationale] = useState('')
  const [error, setError] = useState('')
  const [busy,setBusy] = useState(false)
  const [review,setReview] = useState(false)
  const [calculated,setCalculated] = useState<Awaited<ReturnType<typeof api.previewAdjustment>>>()
  const {confirmation,identical,preferred,proposals:options} = decisionContext(conflict,reviewData)
  const selected = options.find(o => o.id === choice)
  const homes = snapshot?.objects.filter(o => o.type === 'household') ?? []
  const closed = sitesClosed(run.function_inputs ?? (prepared?.payload.inputs as FunctionInputs) ?? {})
  const objectTypes = new Map(snapshot?.objects.map(o => [o.id,o.type]))
  const targetTypes = new Set(options.flatMap(o => Object.values(o.assignments ?? {})).map(id => objectTypes.get(id)))
  const dispatch = snapshot?.scene.delivery?.dispatch
  const sites = snapshot?.objects.filter(o => (dispatch ? o.type==='hub' : homes.length ? o.type === 'shelter' : targetTypes.has(o.type)) && !closed.has(o.id)) ?? []
  const locked = run.function_inputs?.locked_assignments
  const records = homes.length ? homes.map(h => ({id:h.id, name:h.name+' · '+String(h.properties.people)+' 人'}))
    : selected?.rows?.map(({id,name}) => ({id,name})) ?? []
  const waiting = homes.length ? '等待安置' : '不分配'
  const evidence = prepared && preparationSummary(prepared.payload)
  const total = homes.reduce((sum,h) => sum + Number(h.properties.people), 0)
  const reject = choice === '__reject__'
  const select = (id: string) => { setChoice(id); setAdjusted(undefined); setCalculated(undefined); setReview(false); setError('') }
  const preview = async () => {
    if(!choice||!adjusted)return
    setBusy(true)
    setError('')
    setCalculated(undefined)
    try {
      setCalculated(await api.previewAdjustment(run.id,conflict.id,choice,adjusted))
      return true
    } catch(err){setError(errorText(err));return false}
    finally{setBusy(false)}
  }
  const submit = async () => {
    if (!review) {
      if(adjusted&&!calculated&&!await preview())return
      setReview(true)
      return
    }
    setBusy(true)
    try {
      await api.decide(run.id, conflict.id, choice, rationale.trim(), adjusted)
      await onSubmitted()
    } catch (err) { setError(errorText(err)); setReview(false) }
    finally { setBusy(false) }
  }
  return <Panel title={confirmation ? '重算结果待确认' : '等待人工裁决'} className="conflict-panel"
    extra={prepared && <Button type="text" size="small" onClick={() => onEvidence(prepared.seq)}>查看本体核算 · #{prepared.seq}</Button>}>
    {evidence && <div className="facts-strip"><b>本体核算</b> {evidence.facts}</div>}
    {confirmation ? <>
      <p className="assessment"><b>重算改变了上次批准的方案，需要再次确认。</b>
        {identical ? '两位专家意见相同，提交了相同的分配结果。' : '两位专家本轮未产生分歧。'}</p>
      {preferred && <PreviousApproval run={run} candidate={preferred} household={homes.length>0}/>}
    </> : <p className="assessment"><b>评审判断</b> {conflict.title.replaceAll('domain_plan','方案 A').replaceAll('metric_plan','方案 B')}</p>}
    <div className="option-grid">{options.map((option, i) => {
      const id = option.id ?? `option-${i + 1}`
      return <button type="button" key={id} aria-pressed={choice === id} disabled={busy}
        onClick={() => select(id)} className={choice === id ? 'chosen' : ''}>
        <b>{identical ? '确认本轮共识' : String.fromCharCode(65+i)} · {option.title}</b>
        <span>{identical ? ' · ' + conflict.options.map(o=>o.proposer).filter(Boolean).join('、') : option.proposer && ' · ' + option.proposer} {choice === id && ' · 已选'}</span>
        {homes.length > 0 && typeof option.served === 'number' ? <p><strong>安置 {option.served} 人</strong>
          {!!homes.length && Number.isFinite(total) && <span> · 待安置 {total - option.served} 人</span>}</p>
          : option.summary && <p>{option.summary}</p>}
        <p>{option.objective || option.rationale}</p>
      </button>
    })}</div>
    {options.length===2&&<MetricComparison initial={options[0].verified} result={options[1].verified}/>}
    <PlacementChanges conflict={conflict}/>
    <details><summary>完整方案、专家依据与风险{confirmation ? '及评审原文' : ''}</summary>
      {confirmation && <p>本轮评审原文 · {String(reviewData?.reason || conflict.title)}</p>}
      {snapshot?.scene.business_rules && <p className="execution-rules"><b>本次场景说明</b> {snapshot.scene.business_rules}</p>}
      {conflict.options.map(o => <section key={o.id}><h4>{o.proposer} · {o.title}</h4><p>{o.rationale}</p><p>风险 · {o.risk || '未说明'}</p>
        {o.summary && <p>{o.summary}</p>}{o.verified && <Fields values={o.verified}/>}
        {!!o.rows?.length ? <div className="assignment-grid">{o.rows.map(row =>
          <span key={row.id}>{row.name} → {row.destination}</span>)}</div> : o.assignments && (homes.length ? <div className="assignment-grid">{homes.map(home =>
          <span key={home.id}>{home.name} → {sites.find(s => s.id === o.assignments?.[home.id])?.name ?? o.assignments?.[home.id] ?? '等待安置'}</span>)}</div>
          : <Fields values={o.assignments}/>)}
      </section>)}
    </details>
    <div className="run-inline-actions">
      <Button status="warning" type={reject ? 'primary' : 'outline'} disabled={busy} onClick={() => select('__reject__')}>退回全部方案</Button>
      {selected?.assignments && run.validation && records.length > 0 && sites.length > 0 && <Checkbox checked={!!adjusted} disabled={busy} onChange={checked => {
        setAdjusted(checked ? {...selected.assignments} : undefined); setReview(false);setCalculated(undefined);setError('')
      }}>调整所选方案并重新核验</Checkbox>}
    </div>
    {adjusted && <div className="assignment-grid">{records.map(h => <label key={h.id} className={adjusted[h.id]!==selected?.assignments?.[h.id]?'assignment-changed':''}>
      <span>{h.name}
        {adjusted[h.id]!==selected?.assignments?.[h.id]&&<small>原去向 · {sites.find(s=>s.id===selected?.assignments?.[h.id])?.name ?? waiting}</small>}
      </span>
      <select value={adjusted[h.id] || ''} disabled={busy||!!(locked&&typeof locked==='object'&&Object.hasOwn(locked,h.id))} onChange={event => {
        const {[h.id]:old,...rest} = adjusted
        setAdjusted(event.target.value ? {...rest,[h.id]:event.target.value} : rest); setReview(false);setCalculated(undefined);setError('')
      }}>
        <option value="">{waiting}</option>{sites.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
    </label>)}</div>}
    {adjusted&&<div className="amendment-preview">
      <div className="run-inline-actions">
        <Button disabled={busy} onClick={()=>void preview()}>试算调整结果</Button>
        <span>改动 {records.filter(row=>adjusted[row.id]!==selected?.assignments?.[row.id]).length} 项，试算不会提交裁决。</span>
      </div>
      {calculated&&<div role="status">
        <strong>核验通过</strong> · {calculated.summary||'可提交此方案'}
        {!!calculated.waiting?.length&&<p>待处理 · {calculated.waiting.join('、')}</p>}
        <MetricComparison amended initial={selected?.verified} result={calculated.verified}/>
      </div>}
    </div>}
    <Input.TextArea aria-label="裁决依据" rows={2} value={rationale} maxLength={4000} disabled={busy}
      onChange={text => {setRationale(text); setReview(false)}} placeholder={reject ? '告诉两位专家需要调整的内容（至少 2 个字）' : '填写裁决依据（至少 2 个字）'}/>
    {error && <ErrorBanner>{error}</ErrorBanner>}
    <div className="run-inline-actions" aria-live="polite">
      <Button type="primary" loading={busy} disabled={!choice || rationale.trim().length < 2}
        onClick={() => void submit()}>{!review ? '核对选择' : reject ? '确认退回' : confirmation ? '确认重算结果' : '提交裁决'}</Button>
      {!!choice && <span>{reject ? '原方案失效，两位专家根据反馈重新提案并评审。'
        : adjusted ? '调整后的方案通过本体核验后采用。' : '采用「' + selected?.title + '」，继续生成应用。'}</span>}
      {review && <strong>依据 · {rationale.trim()}</strong>}
    </div>
  </Panel>
}
