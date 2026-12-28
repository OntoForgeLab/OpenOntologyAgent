import { lazy, useEffect, useRef, useState } from 'react'
import { Button, Modal, Spin } from '@arco-design/web-react'
import {IconArrowRight, IconHistory, IconCheckCircle} from '@arco-design/web-react/icon'
import {applicationLink, type RecordedPrompt} from './applicationBridge'
import { useLanguage } from './Language'
import type { Message } from './locale'
import './caseGallery.css'
import { ErrorBanner, Fields } from './components'
import { errorText, type ReplayData } from './api'
import { LazySection } from './LazySection'
import { ValidationSummary } from './CustomVerification'
import { validationSummary } from './validationSummary'
import { readReplayFile } from './replayFile'
import { DeliveryProof } from './DeliveryProof'

const Replay = lazy(async () => ({default: (await import('./Runs')).Replay}))

export interface Release {
  filename:string
  sceneId:string
  runId:string
  name:string
  requirement:string
  revision:string
  discuss?:boolean
  decisionMode?:string
  conditions?:string
  outcome?:string
  method?:string
  modelCalls?:number
  events?:number
  preview?:{
    title:string; theme:string; roles:number; charts:number; number:string; metric:string; detail:string; story?:string
    nodes?:{x:number;y:number;hub:boolean}[];edges?:number[][];water?:number[][];bars?:number[]
  }
}
export interface Evidence {
  manifest:{run_id:string; scene_id:string; scene_revision:string;files:Record<string,string>}
  report:Record<string,unknown>[]
  replay:string
  source:string
  application:string
  recordings?:RecordedPrompt[]
  proof?:{hash:string;bytes:number;response:number;patch:number;charts:string[]}
}
type View = '回放'|'验收报告'|'应用'
type Loaded = {evidence:Evidence; replay:ReplayData}

function decisionLabel(entry:Release) {
  return ({delegated:'受托裁决','agent-vote':'专家表决','model-review':'评审推荐',consensus:'专家共识',
    'automated-test':'测试裁决','local-user':'人工裁决',single:'独立运行'} as Record<string,Message>)[entry.method??'']||
    (entry.discuss?'专家协商':'独立运行')
}
const cdnHosts = 'https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com'
export const contentPolicy = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' ${cdnHosts}; font-src ${cdnHosts} data:; img-src data:; base-uri 'none'; connect-src 'none'; form-action 'none'">`

export function decode(encoded:string) {
  return Uint8Array.from(atob(encoded), c => c.charCodeAt(0))
}

export async function readFile<T>(name:string,signal:AbortSignal):Promise<T> {
  if (!/^(catalog|[a-f0-9]{64})\.json$/.test(name)) throw new Error('无法识别案例文件。')
  const response = await fetch('/release-evidence/'+name,{signal})
  if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('未找到发布包中的案例，请检查交付文件。')
  return response.json()
}

export async function readRelease(entry:Release, signal:AbortSignal) {
  const evidence=await readFile<Evidence>(entry.filename,signal)
  const replay=readReplayFile(evidence.replay)
  if (entry.runId!==evidence.manifest.run_id || entry.sceneId!==evidence.manifest.scene_id ||
      entry.revision!==evidence.manifest.scene_revision || replay.run?.id!==entry.runId ||
      replay.run.scene_id!==entry.sceneId || replay.run.scene_revision!==entry.revision) {
    throw new Error('案例版本不一致，请重新核对发布包。')
  }
  return {evidence,replay}
}

export function Reader({entry, view, loaded}: {entry:Release; view:View; loaded?:Loaded}) {
  const [download,setData] = useState<Loaded>()
  const [error,setError] = useState('')
  useEffect(() => {
    if (loaded) return
    const ctrl = new AbortController()
    setError('')
    setData(undefined)
    readRelease(entry,ctrl.signal).then(result => {
      if (!ctrl.signal.aborted) setData(result)
    }).catch(err => { if (!ctrl.signal.aborted) setError(errorText(err)) })
    return () => ctrl.abort()
  },[entry,loaded])
  const data=loaded??download
  if (!loaded&&error) return <ErrorBanner>{error}</ErrorBanner>
  if (!data||data.evidence.manifest.run_id!==entry.runId) return <Spin/>
  const {evidence,replay}=data
  if (view === '回放') return <LazySection><Replay file={replay} runId={entry.runId}/></LazySection>
  const summary = replay.run ? validationSummary(replay.run,replay.artifacts ?? [],replay.events) : undefined
  const verification = <ValidationSummary summary={summary} completed/>
  if (view === '验收报告') return <div className="case-report">
    <div className="proof-actions">
      <b>{entry.name}</b>
      <a download={entry.runId+'-source.zip'} href={'data:application/zip;base64,'+evidence.source}>下载应用源码</a>
      <a download={entry.runId+'-replay.json'} href={'data:application/json;charset=utf-8,'+encodeURIComponent(evidence.replay)}>下载回放</a>
    </div>
    {evidence.proof&&<DeliveryProof proof={evidence.proof} replay={replay} entry={entry} method={decisionLabel(entry)}/>}
    {verification}
    <details className="proof-record" open={!evidence.proof}>
      <summary>版本清单</summary><Fields values={evidence.manifest}/>
    </details>
    {evidence.report.map((r,i) => <details key={i} className="proof-record" open={!evidence.proof}>
      <summary>{r.artifact_id === 'TestReport' ? '测试报告' : '构建记录'} · v{String(r.version)}</summary>
      <Fields values={r.content as Record<string,unknown>}/>
    </details>)}
  </div>
  // An opaque sandbox isolates generated scripts from the workbench and
  // grants no storage, navigation, forms, downloads, popups or same-origin access.
  return <>{verification}<iframe title={'离线应用 · '+entry.name} className="release-app" referrerPolicy="no-referrer"
    sandbox="allow-scripts" srcDoc={contentPolicy + new TextDecoder().decode(decode(evidence.application))}/></>
}

function Illustration({preview:p}:{preview:NonNullable<Release['preview']>}) {
  const nodes=p.nodes ?? []
  const bars=p.bars ?? []
  const max=Math.max(1,...bars)
  return <svg viewBox="0 0 296 164" className="gallery-art" aria-hidden="true">
    <g fill="none" stroke="currentColor" opacity=".13">
      {[0,1,2,3,4].map(i=><circle cx="250" cy="54" r={30+i*14} key={i}/>)}
    </g>
    {p.water && <polyline fill="none" points={p.water.map(([x,y])=>[x*.265+20,y*.238+8].join(',')).join(' ')}
      stroke="#4288c9" strokeWidth="10" opacity=".35" strokeLinejoin="round"/>}
    {p.edges?.map(([a,b,count],i)=>{
      const from=nodes[a],to=nodes[b]
      if(!from||!to)return null
      const x=from.x*.265+20,y=from.y*.238+8,dx=to.x*.265+20,dy=to.y*.238+8
      return <path key={i} d={`M${x} ${y}Q${(x+dx)/2+(dy-y)*.2} ${(y+dy)/2-(dx-x)*.2} ${dx} ${dy}`}
        stroke="currentColor" opacity=".8" strokeWidth={Math.min(4,Math.sqrt(count))} fill="none"/>
    })}
    {nodes.map(({x,y,hub},i)=><g key={i} transform={`translate(${x*.265+20} ${y*.238+8})`} fill={hub?'currentColor':'#93caff'}>
      <circle r="10" opacity=".18"/>{hub?<rect x="-5" y="-5" width="10" height="10" rx="2"/>:<circle r="4"/>}
    </g>)}
    {bars.map((count,i)=>{
      const y=15+i*132/Math.max(1,bars.length-1)
      const size=Math.max(3,count/max*17)
      return <g key={i}>
        <path d={`M58 ${72+i*3} C110 ${72+i*3} 108 ${y} 160 ${y}`} stroke="currentColor" strokeWidth={size} opacity=".62" fill="none"/>
        <rect x="159" y={y-5} width={24+count/max*82} height="10" rx="5" fill="currentColor"/>
      </g>
    })}
    {!!bars.length && <g fill="#b9d6ff"><circle cx="56" cy="80" r="24" opacity=".24"/><circle cx="56" cy="80" r="15"/></g>}
  </svg>
}

export function ReleaseCases({hasLiveCases,onCatalog}:{hasLiveCases:boolean;onCatalog?:(entries:Release[])=>void}) {
  const {t, en} = useLanguage()
  const launcher = useRef<HTMLButtonElement | null>(null)
  const [catalog,setCatalog] = useState<{cases:Release[];rejected:number}>()
  const [active,setActive] = useState<{entry:Release;view:View}>()
  const [failure,setFailure] = useState('')
  const [attempt,retry] = useState(0)
  useEffect(() => {
    const ctrl = new AbortController()
    setFailure('')
    readFile<{cases:Release[];rejected:number}>('catalog.json',ctrl.signal).then(data => {
      if (!ctrl.signal.aborted) {
        setCatalog(data)
        onCatalog?.(data.cases)
      }
    }).catch(err => {if (!ctrl.signal.aborted) setFailure(errorText(err))})
    return () => ctrl.abort()
  },[attempt,onCatalog])
  useEffect(() => {
    if (!active && launcher.current) {
      launcher.current.focus()
      launcher.current = null
    }
  },[active])
  if (failure) return <ErrorBanner action={<Button onClick={()=>retry(attempt+1)}>{t('重试')}</Button>}>{failure}</ErrorBanner>
  if (!catalog) return null
  if (!catalog.cases.length && !catalog.rejected) return hasLiveCases ? null :
    <p className="case-empty">{en ? 'No examples yet. Open ' : '暂无可查看的案例。可到'}<a href="#tasks/runs">{t('任务列表')}</a>{en ? ' to import a replay or start a new task.' : '导入回放，或发起新任务。'}</p>
  return <section className="release-library" aria-label={t('交付案例')}>
    <div className="gallery-title"><h3>{t('交付应用')}</h3><span>{t('打开应用可操作图表、切换角色提问。浏览与回放不调用模型。')}</span></div>
    {!!catalog.rejected && <ErrorBanner>{catalog.rejected} 份案例的文件、版本或摘要不符，未加载。</ErrorBanner>}
    <div className="case-gallery" onClickCapture={event => {
      launcher.current = (event.target as Element).closest('button')
    }}>
      {catalog.cases.map(entry => {
        const p=entry.preview
        const href=applicationLink('release',entry.sceneId,entry.runId)
        const method=t(decisionLabel(entry))
        return <article key={entry.filename} data-theme={p?.theme}>
          <a className="gallery-cover" href={href} aria-label={(en ? 'Explore ' : '体验')+entry.name}>
            {p&&<Illustration preview={p}/>}
            <span>{p?.metric??t('交付版本')}</span><b>{p?.number || entry.revision.slice(0,8)}</b>
            <small>{p?.detail || method}</small>
          </a>
          <div className="gallery-body">
            <header><h4>{entry.name}</h4><span>{method}</span></header>
            {entry.conditions && <strong className="case-conditions">{entry.conditions}</strong>}
            <p title={entry.requirement}>{p?.story || entry.outcome || entry.requirement}</p>
            <div className="gallery-meta">
              {!!p?.roles&&<span>{p.roles}{en ? ' roles' : ' 个问答角色'}</span>}
              {!!p?.charts&&<span>{p.charts}{en ? ' charts' : ' 张专题图'}</span>}
              {!!entry.events&&<span>{entry.events}{en ? ' events' : ' 条事件'}</span>}
            </div>
            <footer>
              <a href={href} className="gallery-launch">{t('打开应用')} <IconArrowRight/></a>
              <button onClick={() => setActive({entry,view:'回放'})}><IconHistory/> {t('运行回放')}</button>
              <button onClick={() => setActive({entry,view:'验收报告'})}><IconCheckCircle/> {t('验收报告')}</button>
            </footer>
          </div>
        </article>
      })}
    </div>
    {active && <Modal visible title={active.entry.name+' · 离线'+active.view} footer={null} onCancel={() => setActive(undefined)}
      style={{width:'min(1180px,96vw)'}} className="case-modal" autoFocus focusLock>
      <Reader entry={active.entry} view={active.view}/>
    </Modal>}
  </section>
}
