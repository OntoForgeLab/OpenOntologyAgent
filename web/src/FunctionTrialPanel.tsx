import { useEffect, useRef, useState } from 'react'
import { Button, Message, Modal, Select, Tag } from '@arco-design/web-react'
import { api, errorText, type FunctionInputs, type FunctionTrial, type OntologyFunction, type Run, type SceneSnapshot } from './api'
import { ErrorBanner, Panel, Fields } from './components'
import { ConditionFields } from './TaskReview'
import { proposalFromText, runProposal, trialInputError, trialInputs, trialState } from './functionDraft'
import { preparationSummary, readReplayFile } from './replayFile'

function TrialResult({trial, current}:{trial?:FunctionTrial;current:boolean}) {
  if (!trial) return null
  const result = trial.result
  const summary=typeof result?.summary==='string' ? result.summary : preparationSummary({function:{}, summary:result?.summary})?.facts
  const facts = result?.facts ?? result ?? {}
  const details = Object.entries(facts).filter(([key,value])=>!['compare','summary','instructions','mapping','snapshot_key','review_instructions','validate_review'].includes(key)
    && value!=null && typeof value!=='object' && !(typeof result?.summary==='object' && result.summary && Object.hasOwn(result.summary,key)))
  return <section aria-live="polite" className="fn-result">
    <div className="fn-caption">
      <Tag color={trial.passed ? 'green' : 'red'}>{trial.passed ? '通过' : '未通过'}</Tag>
      <small>{current ? '当前试算' : '最近一次试算'} · {new Date(trial.checked_at).toLocaleString('zh-CN')}</small>
    </div>
    {trial.violation && <ErrorBanner>{trial.violation}</ErrorBanner>}
    {summary && <p>{summary}</p>}
    {!!details.length && <Fields values={Object.fromEntries(details.slice(-4))}/>}
    {result && <details><summary>完整结果</summary><pre className="fn-readout">{JSON.stringify(result,null,2)}</pre></details>}
    <details><summary>本次调用参数</summary><pre className="fn-readout">{JSON.stringify(trial.arguments,null,2)}</pre></details>
  </section>
}

function SceneSamples({snapshot}:{snapshot:SceneSnapshot}) {
  return <details className="fn-guide">
    <summary>查看当前场景的对象与关系</summary>
    <p>{snapshot.objects.length} 个对象 · {snapshot.links.length} 条关系。以下各显示前 100 条。</p>
    <pre className="fn-readout">{JSON.stringify({
      objects:snapshot.objects.slice(0,100).map(({id,name,type,properties})=>({id,name,type,properties})),
      links:snapshot.links.slice(0,100).map(({source,type,target})=>({source,type,target})),
    },null,2)}</pre>
  </details>
}

interface Props {
  fn:OntologyFunction
  snapshot?:SceneSnapshot
  runs:Run[]
  onReplace:(fn:OntologyFunction)=>void
  onEdit:()=>void
}

export function FunctionTrialPanel({fn,snapshot,runs,onReplace,onEdit}:Props) {
  const fields = (fn.input_fields ?? []).filter(field=>!field.hidden)
  const [inputs,setInputs]=useState<FunctionInputs>(()=>trialInputs(fn.trials?.prepare?.arguments,fields))
  const [proposal,setProposal]=useState(()=>JSON.stringify(fn.trials?.validate?.arguments.proposal ?? {},null,2))
  const [busy,setBusy]=useState('')
  const [error,setError]=useState('')
  const [confirm,setConfirm]=useState(false)
  const [source,setSource]=useState('')
  const file=useRef<HTMLInputElement>(null)
  const active=useRef(true)
  useEffect(()=>{ active.current=true;return ()=>{active.current=false} },[])
  const revision=snapshot?.scene.revision ?? ''
  const applicable=runs.filter(r=>r.status==='completed' && r.scene_id===fn.scene_id && r.scene_revision===revision)
  const {prepared,validated}=trialState(fn,revision,inputs,proposal)
  const stale = fn.trials?.prepare && fn.trials.prepare.scene_revision!==revision
  const missing = trialInputError(fields,inputs)
  const inspect = async (operation:'prepare'|'validate')=>{
    if (!revision || busy) return
    setBusy(operation)
    setError('')
    try {
      const result=await api.trialFunction(fn.code,{version:fn.version!,scene_revision:revision,
        arguments:{...inputs,operation,...(operation==='validate'?{proposal:proposalFromText(proposal)}:{})}})
      if (!active.current) return
      onReplace(result.draft)
      if (operation==='prepare' && result.result?.mapping && proposal.trim()==='{}') setProposal('{\n  "assignments": {}\n}')
    } catch(err) { if (active.current) setError(errorText(err)) }
    finally { if (active.current) setBusy('') }
  }
  const publish = async ()=>{
    if (!validated || !revision || busy) return
    setError('')
    setBusy('publish')
    try {
      const result=await api.publishFunction(fn.code,fn.version!)
      if (active.current) onReplace(result)
    } catch(err) { if (active.current) setError(errorText(err)) }
    finally { if (active.current) {setBusy('');setConfirm(false)} }
  }
  const useSample = async (sample:Run|File) => {
    setBusy('sample')
    setError('')
    try {
      const file = sample instanceof File ? readReplayFile(await sample.text()) : undefined
      const run = sample instanceof File ? file?.run && {...file.run,artifacts:file.artifacts ?? file.run.artifacts,
        conflicts:file.conflicts ?? file.run.conflicts} : await api.run(sample.id)
      if (!active.current) return
      if (!run || run.scene_id!==fn.scene_id || run.scene_revision!==revision || run.status!=='completed') throw new Error('请选择本场景同一版本的已完成任务。')
      const plan=runProposal(run)
      if (!plan) throw new Error('该任务没有可复用的方案，请手动填写。')
      setInputs(trialInputs(run.function_inputs,fields))
      setProposal(JSON.stringify(plan,null,2))
      setSource(run.id)
      Message.success('已填入样例。请核对条件与方案后再运行调试。')
    } catch(err) { if (active.current) setError(errorText(err)) }
    finally { if (active.current) setBusy('') }
  }
  if (!snapshot) return null
  return <>
    <div className="fn-test-header">
      <div><h3>场景调试 · {snapshot.scene.name}</h3>
        <p>使用已发布快照 <code>{revision.slice(0,12)}</code>，先核算条件，再用相同条件核验方案。调试不会创建任务。</p></div>
      <Button type="primary" loading={busy==='publish'} disabled={!validated || !!busy} onClick={()=>setConfirm(true)}>发布函数</Button>
    </div>
    {stale && <p className="fn-note">场景已更新，请重新调试。</p>}
    <div className="fn-samples">
      {!!applicable.length && <Select aria-label="使用历史任务样例" value={applicable.some(r=>r.id===source)?source:undefined}
        placeholder="从已完成任务填入样例" disabled={!!busy} options={applicable.map(r=>({value:r.id,label:r.id+' · '+r.requirement}))}
        onChange={id=>{const sample=applicable.find(r=>r.id===id);if(sample) void useSample(sample)}}/>}
      <input type="file" ref={file} hidden accept=".json,application/json" onChange={event=>{
        const sample=event.target.files?.[0]
        event.target.value=''
        if (sample) void useSample(sample)
      }}/>
      <Button size="small" disabled={!!busy} onClick={()=>file.current?.click()}>从回放填入样例</Button>
      {source && <small>样例来源 · {source}</small>}
    </div>
    {error && <ErrorBanner>{error}</ErrorBanner>}
    <div className="fn-test-columns">
      <Panel title="1　核算条件" extra={<code>prepare</code>}>
        {!fields.length && <p>没有需要填写的现场参数，直接使用场景快照。</p>}
        <ConditionFields fields={fields} snapshot={snapshot} inputs={inputs} disabled={!!busy}
          onChange={next=>{setInputs(next);setError('')}}/>
        {missing && <p>{missing}</p>}
        <Button type={prepared?'secondary':'primary'} loading={busy==='prepare'} disabled={!!busy || !!missing}
          onClick={()=>void inspect('prepare')}>{prepared ? '重新核算条件' : '运行调试'}</Button>
        <TrialResult trial={fn.trials?.prepare} current={prepared}/>
      </Panel>
      <Panel title="2　核验方案" extra={<code>validate</code>}>
        <label htmlFor="fn-proposal">待核验方案 · JSON 对象</label>
        <textarea id="fn-proposal" className="fn-code" value={proposal} disabled={!!busy} rows={7} spellCheck={false}
          onChange={event=>{setProposal(event.target.value);setError('')}}/>
        {fn.trials?.prepare?.result?.mapping===true && <p className="fn-hint">在 assignments 中填写源对象编码和目标对象编码的对应关系。</p>}
        <Button type={validated?'secondary':'primary'} loading={busy==='validate'} disabled={!!busy || !prepared}
          onClick={()=>void inspect('validate')}>核验方案</Button>
        {!prepared && <p className="fn-hint">请先使用当前条件运行调试。</p>}
        <TrialResult trial={fn.trials?.validate} current={validated}/>
      </Panel>
    </div>
    <SceneSamples snapshot={snapshot}/>
    <div className="fn-footer">
      <span>{validated ? '两阶段调试均已通过，可以发布函数。' : '修改源码后，需重新保存并调试。'}</span>
      <Button disabled={!!busy} onClick={onEdit}>返回编辑</Button>
    </div>
    <Modal visible={confirm} title="发布业务函数" onCancel={()=>{if(!busy)setConfirm(false)}}
      okText="确认发布" confirmLoading={busy==='publish'} onOk={()=>void publish()}>
      <p>{fn.name} · v{fn.version} 已通过「{snapshot.scene.name}」的条件核算与方案核验。</p>
      <p>发布后可在场景中绑定此版本。已有任务和当前发布的场景保持原样。</p>
    </Modal>
  </>
}
