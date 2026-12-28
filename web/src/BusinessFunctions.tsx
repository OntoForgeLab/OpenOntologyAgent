import { useEffect, useState } from 'react'
import { Button, Input, Message, Select, Spin, Tag } from '@arco-design/web-react'
import { IconArrowLeft, IconPlus, IconSearch } from '@arco-design/web-react/icon'
import { api, errorText, type OntologyFunction, type Run, type Scene } from './api'
import { Empty, ErrorBanner, Panel, StatusTag } from './components'
import { checkRef } from './configuration'
import { FunctionSource, functionOrigin } from './SceneExecution'
import { functionHref, functionKey, groupFunctions, publishedForScene } from './functionDraft'
import { createUsageResolver } from './functionUsage'
import { FunctionEditor } from './FunctionEditor'
import './sceneCatalog.css'
import './businessFunctions.css'

interface Props {
  scenes:Scene[]
  runs:Run[]
  code?:string
  create?:boolean
  sceneId?:string
  revision?:string
  onChange:()=>Promise<void>
}

const sceneLink = (id:string) => '#ontology/scenes/' + encodeURIComponent(id)
const version = (fn:OntologyFunction) => fn.status==='draft' ? '草稿 ' + fn.version
  : fn.version ? 'v' + fn.version : fn.revision?.slice(0,10)

function useReferences(fn:OntologyFunction|undefined,scenes:Scene[],runs:Run[]) {
  const [resolver]=useState(()=>createUsageResolver(api.snapshot))
  const [attempt,setAttempt]=useState(0)
  type Usage=Awaited<ReturnType<typeof resolver.resolve>>
  const [result,setResult]=useState<{fn:OntologyFunction;usage:Usage}>()
  useEffect(() => {
    if (!fn || fn.status!=='published') return
    let current=true
    void resolver.resolve(fn,scenes,runs).then(usage=>{if (current) setResult({fn,usage})})
    return ()=>{current=false}
  },[fn,scenes,runs,resolver,attempt])
  const refresh=()=>{
    resolver.retry()
    setResult(undefined)
    setAttempt(count=>count+1)
  }
  return {usage:result && result.fn===fn ? result.usage : undefined, refresh}
}

function FunctionUsage({fn, scenes, all, usage, refresh}: {
  fn:OntologyFunction; scenes:Scene[]; all:OntologyFunction[]
} & ReturnType<typeof useReferences>) {
  const matches = (s:Scene) => functionKey(checkRef(s))===functionKey(fn)
  const draft = scenes.filter(s=>(!s.revision || s.has_changes) && matches(s))
  const uses = all.filter(item=>functionKey(item.base_function)===functionKey(fn))
  const historical=usage?.related ?? []
  return <Panel title="版本引用" className="fn-usage">
    {!usage ? <Spin/> : <>
      {!!usage.failures.length && <ErrorBanner action={<Button size="mini" onClick={refresh}>重试</Button>}>
        {usage.failures.length} 个场景版本暂时无法核对。{usage.unavailable ? '涉及 '+usage.unavailable+' 条任务。' : ''}
        {usage.failures.map(f=><div key={f.id+f.revision}>{f.id} · {f.revision.slice(0,10)}</div>)}
      </ErrorBanner>}
      <dl>
        {([['已发布场景',usage.active],['场景草稿',draft]] as const).map(([label,items])=><div key={label}>
          <dt>{label}</dt><dd>{items.length ? items.map(s=><a key={s.id} href={sceneLink(s.id)}>{s.name}</a>) : label==='已发布场景' && usage.unresolved.length ? '待核对' : '暂无'}</dd>
        </div>)}
        {!!uses.length && <div><dt>扩展函数</dt><dd>{uses.map(item=>
          <a key={functionKey(item)} href={functionHref(item,item.status!=='draft')}>{item.name} · {version(item)}</a>)}</dd></div>}
        <div><dt>关联任务</dt><dd>{historical.length ? historical.slice(0,5).map(r=>
          <a key={r.id} href={'#tasks/runs/'+encodeURIComponent(r.id)+'/replay'}>{r.id}</a>) : usage.missing || usage.unavailable ? '暂无已核实的关联' : '暂无关联任务'}</dd></div>
      </dl>
      {!!usage.missing && <small>{usage.missing} 条任务未记录场景版本，无法判断关联。</small>}
      {historical.length>5 && <small>共 {historical.length} 条，仅列出最近 5 条。</small>}
    </>}
  </Panel>
}

function VersionList({versions,current}:{versions:OntologyFunction[];current?:OntologyFunction}) {
  return <Panel title="版本历史" className="fn-history">
    {versions.map(fn=><a key={fn.status+'-'+fn.revision} aria-current={fn===current?'page':undefined}
      href={functionHref(fn,fn.status!=='draft')}>
      <span>{version(fn)}</span>
      <span>{fn.status==='draft' ? '编辑中' : fn.origin==='archive' ? '已归档' : '已发布'}</span>
      <code title={fn.revision}>{fn.revision?.slice(0,12)}</code>
    </a>)}
  </Panel>
}

export default function BusinessFunctions({scenes,runs,code,create,sceneId,revision,onChange}:Props) {
  const [rows,setRows] = useState<OntologyFunction[]>()
  const [error,setError] = useState('')
  const [attempt,retry] = useState(0)
  const [query,setQuery] = useState('')
  const [filter,setFilter] = useState('all')
  const [editing,setEditing] = useState<OntologyFunction>()
  const [justSaved,setSaved] = useState<string>()
  useEffect(()=>{
    const controller = new AbortController()
    setError('')
    Promise.all([api.functions(controller.signal),api.functionDrafts(controller.signal)]).then(([history,drafts])=>{
      if (!controller.signal.aborted) setRows([...(drafts??[]),...(history??[])])
    }).catch(err=>{ if (!controller.signal.aborted) setError(errorText(err)) })
    return ()=>controller.abort()
  },[attempt])
  useEffect(()=>{ setEditing(undefined) },[code,revision,create])
  const groups=groupFunctions(rows ?? [])
  const versions=code ? groups.get(code) ?? [] : []
  const current = revision ? versions.find(fn=>fn.status==='published' && fn.revision===revision) : versions[0]
  const references=useReferences(current,scenes,runs)
  if (error) return <div className="page"><ErrorBanner action={<Button onClick={()=>retry(attempt+1)}>重试</Button>}>{error}</ErrorBanner></div>
  if (!rows) return <div className="loading"><Spin/> 读取业务函数</div>
  const nameOf = (id:string) => scenes.find(s=>s.id===id)?.name || id
  const choices = [...groups.values()].filter(([fn])=>{
    if (filter==='draft' && fn.status!=='draft') return false
    if (filter==='user' && fn.origin!=='user') return false
    if (filter==='builtin' && fn.origin==='user') return false
    const scope = fn.scene_id ? nameOf(fn.scene_id) : scenes.filter(s=>s.kind===fn.capability).map(s=>s.name).join(' ')
    return [fn.name,fn.code,fn.description,scope].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  })
  const replace = (fn:OntologyFunction) => {
    setRows(previous => [fn,...(previous ?? []).filter(item=>item.code!==fn.code || item.status!=='draft' && (fn.status==='draft' || item.revision!==fn.revision))])
    if (fn.status==='published') {
      setSaved(undefined)
      Message.success('函数已发布。请在场景中绑定版本并发布场景。')
      void onChange()
      window.location.hash = functionHref(fn)
    } else {
      setSaved(fn.code)
      window.location.hash = functionHref(fn,false)
    }
  }
  const back = <a className="fn-back" href="#ontology/functions"><IconArrowLeft/>业务函数</a>
  if (code && !current) return <div className="page fn-page">{back}<Empty>没有找到指定的函数版本，请从列表重新选择。</Empty></div>
  if (create || current && (current.status==='draft' || current===editing)) {
    return <div className="page fn-page">
      <FunctionEditor key={create ? 'create' : 'function-'+code} initial={current} rows={rows} runs={runs} scenes={scenes}
        sceneId={sceneId} onReplace={replace} showTrial={justSaved===code && !!code}
        onCancel={()=>{ if (editing) setEditing(undefined); else window.location.hash='ontology/functions' }}/>
      {!!versions.length && <VersionList versions={versions} current={current}/>}
    </div>
  }
  if (current) {
    const editable = current.origin==='user' && current===versions[0]
    const compatible = scenes.filter(s=>s.revision && publishedForScene([current],s).length)
    const target = current.scene_id && compatible.find(s=>s.id===current.scene_id)
    const bound=references.usage?.active.some(scene=>scene.id===current.scene_id)
    return <div className="page fn-page">{back}
      <div className="page-actions">
        <div><h2>{current.name}</h2><p>{current.code} · {functionOrigin(current)} · {version(current)}</p></div>
        <div className="toolbar">
          {editable && <Button onClick={()=>setEditing(current)}>编辑草稿</Button>}
          {current.origin==='user' && !editable && <Button href={functionHref(versions[0],false)}>查看最新版本</Button>}
          {bound && target && <Button type="primary" href={sceneLink(target.id)}>查看已绑定场景</Button>}
          {!bound && target && <Button type="primary" href={sceneLink(target.id)+'/bind/'+encodeURIComponent(current.code)+'/'+current.revision}>在场景绑定</Button>}
          {current.origin!=='user' && <Button type="primary" href={'#ontology/create-function'+(compatible.length===1 ? '/'+encodeURIComponent(compatible[0].id) : '')}>新建函数</Button>}
        </div>
      </div>
      <div className="fn-layout">
        <Panel title="已发布版本" extra={<StatusTag status={current.status}/>}>
          <p>{current.description || '暂无说明'}</p>
          {current.scene_id && <p>适用场景 · <a href={sceneLink(current.scene_id)}>{nameOf(current.scene_id)}</a></p>}
          {current.base_function && <p>内置核验 · <a href={functionHref(current.base_function)}>{current.base_function.code}</a>，先执行内置核验，再执行本函数。</p>}
          {current.origin==='user' ? <p className="fn-note">{bound ? '此版本已绑定当前发布的场景。新任务即使关闭协商，仍须通过核验。' : '发布函数不会改变场景。绑定并发布场景后，新任务才会使用此版本。'}</p>
            : <p className="fn-note">项目内置函数为只读。可新建业务函数，为指定场景补充核验条件。</p>}
          <FunctionSource fn={current} expanded/>
        </Panel>
        <aside>
          <FunctionUsage fn={current} scenes={scenes} all={rows} {...references}/>
          <VersionList versions={versions} current={current}/>
        </aside>
      </div>
    </div>
  }
  return <div className="page fn-page scene-catalog">
    <div className="page-actions">
      <div><h2>业务函数</h2><span className="scene-count">{groups.size} 个</span>
        <p>定义场景如何核算条件、核验方案。函数按版本发布，场景按需绑定。</p>
      </div>
      <Button type="primary" icon={<IconPlus/>} href="#ontology/create-function">新建函数</Button>
    </div>
    <div className="fn-filter">
      <Input aria-label="搜索函数" allowClear prefix={<IconSearch/>} value={query} onChange={setQuery} placeholder="搜索名称、编码或场景"/>
      <Select aria-label="筛选函数" value={filter} onChange={setFilter} options={[
        {value:'all',label:'全部函数'},{value:'draft',label:'有草稿'},{value:'user',label:'自定义'},{value:'builtin',label:'项目内置'},
      ]}/>
    </div>
    {choices.length ? <div className="scene-table-shell"><table className="scene-table fn-table" aria-label="业务函数列表">
      <thead><tr><th>名称与编码</th><th>适用范围</th><th>来源</th><th>版本</th></tr></thead>
      <tbody>{choices.map(versions=>{
        const fn=versions[0], href=functionHref(fn,false)
        const compatible = scenes.filter(s=>s.revision && publishedForScene(versions,s).length)
        const published = versions.find(f=>f.status==='published')
        return <tr key={fn.code} onClick={event=>{if (!(event.target instanceof Element && event.target.closest('a'))) window.location.hash=href}}>
          <td><a className="scene-choice" href={href}>{fn.name}</a><small className="scene-summary"><code>{fn.code}</code></small></td>
          <td>{fn.scene_id ? nameOf(fn.scene_id) : compatible.map(s=>s.name).join('、') || fn.capability}</td>
          <td>{fn.origin==='user' ? '自定义' : '项目内置'}{fn.mandatory && <small className="scene-summary">强制核验</small>}</td>
          <td>{fn.status==='draft' && <Tag color="orange">有草稿</Tag>}
            {published && <a href={functionHref(published)}>已发布 · {version(published)}</a>}
            <small className="scene-summary">{versions.length} 个版本</small>
          </td>
        </tr>
      })}</tbody>
    </table></div> : <Panel><Empty>{groups.size ? '没有匹配的业务函数。' : '暂无业务函数。新建函数后，可在已发布的场景中调试。'}</Empty></Panel>}
  </div>
}
