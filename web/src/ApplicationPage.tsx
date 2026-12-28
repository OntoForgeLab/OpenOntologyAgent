import {lazy, useEffect, useRef, useState} from 'react'
import {IconArrowLeft, IconClose, IconDownload, IconHistory, IconPlus, IconRefresh, IconSend} from '@arco-design/web-react/icon'
import {errorText, LoginRequired, request} from './api'
import {LoginForm} from './Login'
import {clearCredential, getAuthorizationHeader, isAuthenticated} from './auth'
import {contentPolicy, decode, readFile, readRelease, Reader, type Release} from './ReleaseCases'
import {layerName, readLayer, type ApplicationContext, type Answer, type Reference, type Layer, type RecordedPrompt} from './applicationBridge'
import './applicationPage.css'
import {LazySection} from './LazySection'

const TaskFromCaseDrawer=lazy(()=>import('./TaskFromCaseDrawer'))

type Package = Awaited<ReturnType<typeof readRelease>> & {entry:Release; html:string}
type Turn = {question:string;role:string;scope:string;answer?:Answer;failure?:string}
type Section = '应用'|'回放'|'验收报告'

function Spark() {
  return <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
    <path d="M10 4c.8 5.8 2.2 7.2 8 8-5.8.8-7.2 2.2-8 8-.8-5.8-2.2-7.2-8-8 5.8-.8 7.2-2.2 8-8Z"/>
    <path d="m19 1 1.1 2.9L23 5l-2.9 1.1L19 9l-1.1-2.9L15 5l2.9-1.1Z"/>
  </svg>
}

function AnswerBody({answer}:{answer:Answer}) {
  return <>{answer.interpretation_unavailable
  ?<p role="status">模型解读未通过引用核对，以下仅展示本体复算的清单。</p>
  :<p className="answer-reply">{answer.reply}</p>}
  {answer.table&&<section className="answer-table" aria-label="本体核对清单">
    <header><span>本体核对 · {answer.table.title}</span><b>{answer.table.summary}</b></header>
    {!!answer.table.rows.length&&<ol tabIndex={0} aria-label="完整清单">
      {answer.table.rows.map((row,j)=><li key={j}>
        <b>{row.label}</b><span>{row.value}</span>
        {!!row.note&&<small>{row.note}</small>}
      </li>)}
    </ol>}
  </section>}
  <details>
    <summary>查看 {answer.evidence.length} 条依据</summary>
    {answer.evidence.map(f=><div className="answer-fact" key={f.id}><b>{f.id}　{f.title}</b><p>{f.detail}</p></div>)}
  </details>
  </>
}

function Recording({rows,copy}:{rows:RecordedPrompt[];copy?:(question:string)=>void}) {
  const [index,select]=useState(0)
  const row=rows[index]??rows[0]
  if(!row)return null
  const answer=row.answer
  return <div className="answer-feed answer-recorded">
    <div className="answer-start">
      <p>以下回答来自交付后对原方案的独立提问。切换问题可查看实录和依据，不会调用模型。</p>
      {rows.map((item,i)=><button key={i} aria-pressed={i===index} onClick={()=>select(i)}>{item.question}</button>)}
    </div>
    <article key={index}>
      <small>{row.results.join(' → ')}{answer&&' · '+answer.model_name+' · v'+answer.model_version}</small>
      {answer?<AnswerBody answer={answer}/>:<p>这次采集未取得回答。</p>}
      {copy&&<button className="answer-copy" onClick={()=>copy(row.question)}>带入此问题，按当前条件提问</button>}
    </article>
  </div>
}

function Assistant({base,ctx,view,close,open,recordings}:{base:string;ctx:ApplicationContext;view:Layer;close:()=>void;open:boolean;recordings?:RecordedPrompt[]}) {
  const [active,setActive]=useState(ctx.roles[0].id)
  const [recorded,setRecorded]=useState(false)
  const [question,setQuestion]=useState('')
  const [turns,setTurns]=useState<Turn[]>([])
  const [busy,setBusy]=useState(false)
  const inflight=useRef<{ctrl:AbortController;entry:Turn}|null>(null)
  const list=useRef<HTMLDivElement>(null)
  const input=useRef<HTMLTextAreaElement>(null)
  const role=ctx.roles.find(r=>r.id===active) || ctx.roles[0]
  const thread=turns.filter(t=>t.role===role.id)
  const scope=layerName(view,ctx)
  const samples=recordings?.filter(s=>s.roleId===role.id && role.questions.includes(s.question))??[]
  const reading=recorded&&samples.length>0
  const questions=view.comparison?['两份提案的取舍有什么不同？','为什么最终采纳这份方案？',...role.questions.slice(0,1)]
    :view.chart?['当前选中的分组是怎么统计的？','这张图里哪些结果值得复核？',...role.questions.slice(0,1)]:role.questions
  useEffect(()=>()=>inflight.current?.ctrl.abort(),[])
  useEffect(()=>{
    if(open&&!reading)input.current?.focus({preventScroll:true})
  },[open,active,reading])
  useEffect(()=>{
    if (!open||!list.current) return
    const last=list.current.querySelector<HTMLElement>('article:last-child')
    if(last) list.current.scrollTop=last.offsetTop-8
    else list.current.scrollTop=0
  },[open,turns,active,reading])
  function stopWaiting() {
    const pending=inflight.current
    if (!pending) return
    inflight.current=null
    pending.ctrl.abort()
    setTurns(rows=>rows.map(t=>t===pending.entry
      ? {...t,failure:'已停止等待。后台请求可能仍在处理，重试会发起新请求。'}:t))
    setBusy(false)
    input.current?.focus()
  }
  async function submit(raw:string) {
    const text=raw.trim()
    if(!text||busy||inflight.current||!ctx.model)return
    const ctrl=new AbortController()
    const entry:Turn={question:text,role:role.id,scope}
    inflight.current={ctrl,entry}
    const previous=thread.filter(item=>item.answer).slice(-3).map(item=>item.question)
    setTurns(rows=>[...rows.slice(-39),entry])
    setQuestion('')
    setBusy(true)
    function finish(change:Partial<Turn>) {
      if(!ctrl.signal.aborted) setTurns(rows=>rows.map(row=>row===entry?{...row,...change}:row))
    }
    try {
      const answer=await request<Answer>(base+'/questions','POST',{question:text,view,role:role.id,
        html_sha256:ctx.html_sha256,previous},ctrl.signal)
      finish({answer})
    } catch(error) {
      finish({failure:errorText(error)})
    } finally {
      if(inflight.current?.ctrl===ctrl) {
        inflight.current=null
        if(!ctrl.signal.aborted)setBusy(false)
      }
    }
  }
  const profile=ctx.model && (ctx.model.model_name==='model'?'系统默认模型':ctx.model.model_name)
  return <aside className="answer-panel" hidden={!open} aria-label="应用问答">
    <div className="answer-header">
      <h2><Spark/> AI 问答</h2>
      {!!samples.length&&<button className="answer-view" aria-pressed={reading} disabled={busy}
        onClick={()=>setRecorded(!reading)}><IconHistory/>{reading?'返回提问':'问答实录'}</button>}
      {!reading&&<button onClick={()=>setTurns(rows=>rows.filter(t=>t.role!==role.id))} disabled={!thread.length||busy} title="清空当前角色的对话" aria-label="清空对话"><IconRefresh/></button>}
      <button onClick={close} aria-label="收起问答"><IconClose/></button>
    </div>
    <div className="answer-role">
      <div role="group" aria-label="问答角色">
        {ctx.roles.map(r=><button key={r.id} aria-pressed={role.id===r.id} disabled={busy} onClick={()=>{setActive(r.id);setQuestion('')}}>{r.name}</button>)}
      </div>
      <div className="answer-focus">{role.focus}</div>
      {reading?<div className="answer-recording-label">问答实录 · 原始交付方案，不随试算更新</div>
        :<div className="answer-state"><span/>{scope}</div>}
    </div>
    {reading?<Recording key={role.id} rows={samples}
      copy={ctx.model&&!question.trim()?q=>{setQuestion(q);setRecorded(false)}:undefined}/>:<>
    <div className="answer-feed" ref={list} aria-live="polite">
      {!thread.length&&<div className="answer-start">
        <h3>从当前数据提问</h3>
        <p>可先在左侧调整条件、选择对象，再向{role.name}提问。提问时会复核当前数据。</p>
        {[...new Set(questions)].map(q=><button key={q} disabled={busy||!ctx.model} onClick={()=>submit(q)}>{q}<IconSend/></button>)}
      </div>}
      {thread.map((t,i)=><article key={i}>
        <p className="answer-user">{t.question}</p>
        <small>{role.name} · {t.scope}</small>
        {t.failure?<><p role="alert">{t.failure}</p><div className="answer-actions">
          <button className="answer-retry" disabled={busy||!ctx.model} onClick={()=>submit(t.question)}>按当前条件重试</button>
          <button className="answer-retry" disabled={busy} onClick={()=>{setQuestion(t.question);input.current?.focus()}}>修改问题</button>
        </div></>
          :t.answer?<><AnswerBody answer={t.answer}/>
            {t.answer.interpretation_unavailable&&<div className="answer-actions">
              <button className="answer-retry" disabled={busy||!ctx.model}
                onClick={()=>submit(t.question)}>按当前条件重新解读</button>
            </div>}
          </>:<div className="answer-actions">
            <p role="status" className="answer-pending">正在核对快照与引用…</p>
            <button type="button" onClick={stopWaiting}>停止等待</button>
          </div>}
      </article>)}
    </div>
    <form className="answer-form" onSubmit={e=>{e.preventDefault();void submit(question)}}>
      {thread.length>0&&<div className="answer-more">
        {[...new Set(questions)].filter(q=>q!==thread.at(-1)?.question).map(q=><button type="button" key={q} disabled={busy} onClick={()=>{setQuestion(q);input.current?.focus()}}>{q}</button>)}
      </div>}
      <div className="answer-compose">
        <textarea ref={input} value={question} maxLength={500} rows={3} aria-label="向当前角色提问" disabled={!ctx.model}
          onKeyDown={event=>{
            if(event.key==='Enter'&&!event.shiftKey&&!event.nativeEvent.isComposing&&event.keyCode!==229) {
              event.preventDefault()
              void submit(question)
            }
          }} onChange={event=>setQuestion(event.currentTarget.value)} placeholder={'问'+role.name+'…'}/>
        <button type="submit" aria-label="发送问题" disabled={!ctx.model||!question.trim()||busy}><IconSend/></button>
      </div>
      <small>{ctx.model?profile+' · v'+ctx.model.version+' · 只读，回答请结合依据核对':'需先在大模型管理中配置默认模型'}</small>
    </form>
    </>}
  </aside>
}

export default function ApplicationPage({reference}:{reference:Reference}) {
  const {source,scene,id}=reference
  const base=`/api/agent/applications/${source}/${scene}/${id}`
  const release=source==='release'
  const [pkg,setPkg]=useState<Package>()
  const [failed,fail]=useState('')
  const [ctx,setContext]=useState<ApplicationContext>()
  const [questionError,setQuestionError]=useState('')
  const [signedIn,setSignedIn]=useState(isAuthenticated)
  function requireLogin() {
    clearCredential()
    setContext(undefined)
    setSignedIn(false)
  }
  const [contextAttempt,reload]=useState(0)
  const [open,setOpen]=useState(false)
  const [tab,setTab]=useState<Section>('应用')
  const [layer,setLayer]=useState<Layer>({})
  const [draftView,setDraftView]=useState<Layer>()
  const frame=useRef<HTMLIFrameElement>(null)
  const trigger=useRef<HTMLButtonElement>(null)
  useEffect(()=>{
    if(!release)return
    const control=new AbortController()
    async function load() {
      const catalog=await readFile<{cases:Release[]}>('catalog.json',control.signal)
      const entry=catalog.cases.find(row=>row.sceneId===scene&&row.runId===id)
      if(!entry)throw new Error('当前交付包中没有这次运行。')
      const {evidence,replay}=await readRelease(entry,control.signal)
      const html=contentPolicy+new TextDecoder().decode(decode(evidence.application))
      if(!control.signal.aborted)setPkg({entry,evidence,html,replay})
    }
    load().catch(error=>{if(!control.signal.aborted)fail(errorText(error))})
    return ()=>control.abort()
  },[release,id,scene])
  useEffect(()=>{
    if(!signedIn || (release&&!pkg))return
    const control=new AbortController()
    setQuestionError('')
    request<ApplicationContext>(base+'/context','GET',undefined,control.signal).then(data=>{
      if(!data.roles?.length||!data.scene_revision)throw new Error('缺少问答角色')
      if(pkg&&(pkg.entry.revision!==data.scene_revision||pkg.evidence.manifest.files['index.html']!==data.html_sha256))
        throw new Error('当前应用与问答服务的快照版本不同。')
      if(!control.signal.aborted)setContext(data)
    }).catch(err=>{
      if(control.signal.aborted)return
      if(err instanceof LoginRequired)requireLogin()
      else setQuestionError(errorText(err))
    })
    return ()=>control.abort()
  },[base,release,pkg,contextAttempt,signedIn])
  const name=ctx?.title || pkg?.entry.name || '交付应用'
  useEffect(()=>{
    const original=document.title
    document.title=name+' · OpenOntologyAgent'
    return ()=>{document.title=original}
  },[name])
  const askFrame=()=>frame.current?.contentWindow?.postMessage({type:'workbench-ready-v1'},'*')
  useEffect(()=>{
    const revision=ctx?.scene_revision ?? pkg?.entry.revision
    if(!revision)return
    function hear(event:MessageEvent) {
      if (!revision || !frame.current?.contentWindow || event.source!==frame.current.contentWindow || event.origin!=='null')return
      const next=readLayer(event.data,revision)
      if(next)setLayer(next)
    }
    window.addEventListener('message',hear)
    askFrame()
    return ()=>window.removeEventListener('message',hear)
  },[ctx,pkg])
  function close() {setOpen(false);trigger.current?.focus()}
  const [html,setHtml]=useState('')
  useEffect(()=>{
    if(release)return
    const controller=new AbortController()
    const authorization=getAuthorizationHeader()
    fetch('/api/agent/runs/'+encodeURIComponent(id)+'/demo',{
      signal:controller.signal, headers:authorization?{Authorization:authorization}:{}
    }).then(async response=>{
      if(!response.ok || !response.headers.get('content-type')?.includes('text/html')) throw new Error('交付应用加载失败，请返回任务确认验收状态。')
      const text=await response.text()
      if(!controller.signal.aborted)setHtml(contentPolicy+text)
    }).catch(error=>{if(!controller.signal.aborted)fail(errorText(error))})
    return ()=>controller.abort()
  },[id,release])
  return <main className="product-shell" onKeyDown={e=>{if(e.key==='Escape'&&open)close()}}>
    <header className="product-header">
      <a href={release?'#overview':'#tasks/runs/'+id} className="product-back"><IconArrowLeft/>{release?'工作台':'任务详情'}</a>
      <span className="product-ref" title={id}>{release?'发布应用':'本次交付'}<b>{id.slice(-8)}</b></span>
      <nav aria-label="交付内容">
        {release?(['应用','回放','验收报告'] as Section[]).map(name=><button key={name} aria-pressed={name===tab}
          onClick={()=>setTab(name)}>{name}</button>):<a href={'#tasks/runs/'+id+'/replay'}><IconHistory/> 运行回放</a>}
      </nav>
      {!!pkg&&<a className="product-download" href={'data:text/html;base64,'+pkg.evidence.application} download={scene+'-'+id+'.html'} aria-label="下载离线应用"><IconDownload/><span>离线应用</span></a>}
      {(!release||!!pkg)&&<button className="product-new" aria-label="从应用发起任务" title="从应用发起任务"
        onClick={()=>{setOpen(false);setDraftView(tab==='应用'?layer:{})}}><IconPlus/><span>发起新任务</span></button>}
      <button ref={trigger} className="product-ask" aria-expanded={open&&tab==='应用'}
        onClick={()=>{setOpen(tab!=='应用'||!open);setTab('应用')}}><Spark/> AI 问答</button>
    </header>
    {draftView&&<LazySection><TaskFromCaseDrawer reference={reference} view={draftView}
      signedIn={signedIn} onLogin={()=>setSignedIn(true)} onExpired={requireLogin}
      replay={pkg?.evidence.replay} close={()=>setDraftView(undefined)}/></LazySection>}
    {failed?<p className="product-error" role="alert">{failed}</p>:<>
      <div className="product-grid" hidden={tab!=='应用'}>
        {(release?pkg:html)?<iframe srcDoc={pkg?.html ?? html} title={'交付应用 · '+name} sandbox="allow-scripts"
          ref={frame} referrerPolicy="no-referrer" onLoad={askFrame}/>:<p role="status">加载离线应用…</p>}
        {ctx?<Assistant base={base} ctx={ctx} view={layer} recordings={pkg?.evidence.recordings} close={close} open={open&&tab==='应用'}/>
        :open&&<aside className="answer-panel">
          <div className="answer-header"><h2>AI 问答</h2><button aria-label="收起问答" onClick={close}><IconClose/></button></div>
          {!signedIn?<div className="case-login"><h3>登录后使用 AI 问答</h3>
            <LoginForm label="登录并继续" onSuccess={()=>setSignedIn(true)}/></div>
          :<div className="product-error" role="status">
            {questionError?<><p>当前应用可继续使用，在线问答暂不可用。</p><p>{questionError}</p><button onClick={()=>reload(x=>x+1)}>重新连接</button></>:'正在读取本次运行的角色与数据版本…'}
          </div>}</aside>}
      </div>
      {pkg&&tab!=='应用'&&<div className="product-report"><Reader entry={pkg.entry} view={tab} loaded={pkg}/></div>}
    </>}
  </main>
}
