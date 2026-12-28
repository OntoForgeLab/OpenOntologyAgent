import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Button } from '@arco-design/web-react'
import {
  IconArrowDown, IconBranch, IconCheck, IconClockCircle, IconDown, IconDownload, IconExclamationCircle,
  IconHistory, IconLaunch, IconMenuUnfold, IconPause, IconPlayArrow, IconRefresh, IconShareAlt,
} from '@arco-design/web-react/icon'
import { api, downloadRun, errorText, type Run, type RunEvent, type Scene, type SceneSnapshot } from './api'
import { ErrorBanner, publicUrl, statusNames, StatusTag } from './components'
import { PromptBody } from './PromptBody'
import { ConflictPanel } from './TaskReview'
import { safeAppLink } from './Runs'
import { applicationLink } from './applicationBridge'
import { TaskDependencyPanel } from './TaskDependencyPanel'
import { avatarTone, buildMessages, clock, taskLabel } from './threadMessages'
import { canContinue, versionsFor } from './threadHistory'
import { FollowUp, useConversation } from './FollowUp'
import './collaborationThread.css'

const narrow = '(max-width: 1050px)'

const AssistantAnswer = memo(function AssistantAnswer({ text }: { text: string }) {
  return <div className="collab-answer collab-markdown">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
      a({ href, children }) {
        const url = href && publicUrl(href)
        return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <>{children}</>
      },
      img: ({ alt }) => <>{alt}</>,
      table: ({ children }) => <div className="collab-table"><table>{children}</table></div>,
    }}>{text}</Markdown>
  </div>
})

/** 智能体生成回答时的等待态：三点脉冲 + 文字流光 + 边框呼吸，超时后补一个计时。 */
function ThinkingBubble({ mode }: { mode: 'ask' | 'iterate' }) {
  const [elapsed, setElapsed] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const slow = elapsed >= 8
  const label = mode === 'ask'
    ? (slow ? '仍在生成，请稍等片刻' : '正在结合本轮记录回答')
    : (slow ? '仍在装配新一轮协作' : '正在创建新一轮协作')
  return (
    <div className="collab-thinking" role="status" aria-live="polite" aria-label={label}>
      <span className="thinking-text">{label}</span>
      <span className="thinking-wave" aria-hidden="true"><i /><i /><i /></span>
      {elapsed >= 3 && <small className="thinking-elapsed">{elapsed}s</small>}
    </div>
  )
}

function useExecution(id: string, summary?: Run) {
  const [run, setRun] = useState<Run>()
  const [events, setEvents] = useState<RunEvent[]>([])
  const [loadError, setLoadError] = useState('')
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer: number
    async function load() {
      try {
        const [next, log] = await Promise.all([api.run(id, signal), api.events(id, signal)])
        if (signal.aborted) return
        setRun(next)
        setEvents(log)
        setLoadError('')
        if (canContinue(next.status)) return
      } catch (e) {
        if (signal.aborted) return
        setLoadError(errorText(e))
      }
      timer = window.setTimeout(load, document.hidden ? 12000 : 2500)
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [id, refresh, summary?.status])
  return {run, events, loadError, reload: () => setRefresh(n => n + 1)}
}

export function CollaborationThread({ runId, runs, scenes, onChange }: {
  runId: string; runs: Run[]; scenes: Scene[]; onChange: () => Promise<void>
}) {
  const { run, events, loadError, reload } = useExecution(runId, runs.find(r => r.id === runId))
  const chat = useConversation(runId, onChange, runs.find(r => r.id === runId)?.last_message_at)
  const [actionError, setActionError] = useState('')
  const [acting, setActing] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [onlyKey, setOnlyKey] = useState(true)
  const [mobile, setMobile] = useState(() => matchMedia(narrow).matches)
  const [panel, setPanel] = useState(!mobile)
  const [focus, setFocus] = useState<{id?: string; tick: number}>({tick: 0})
  const [autoFollow, setAutoFollow] = useState(true)
  const thread = useRef<HTMLDivElement>(null)
  const [snapshotAttempt, retrySnapshot] = useState(0)
  const [snapshot, setSnapshot] = useState<SceneSnapshot>()

  useEffect(() => {
    const media = matchMedia(narrow)
    const resize = () => { setMobile(media.matches); setPanel(!media.matches) }
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  useEffect(() => {
    setSnapshot(undefined)
    if (run?.status !== 'waiting_decision' || !run.scene_revision) return
    const controller = new AbortController()
    api.snapshot(run.scene_id, run.scene_revision, controller.signal).then(value => {
      if (!controller.signal.aborted && value.scene.revision === run.scene_revision) setSnapshot(value)
    }).catch(error => { if (!controller.signal.aborted) setActionError(errorText(error)) })
    return () => controller.abort()
  }, [run?.status, run?.scene_id, run?.scene_revision, snapshotAttempt])

  const tasks = run?.plan?.tasks ?? []
  const names = useMemo(() => new Map(run?.team_snapshot?.agents.map(agent => [agent.id, agent.name])), [run])
  const messages = useMemo(() => run ? buildMessages(run, events, names,
    new Map(run.team_snapshot?.agents.map(agent => [agent.id, agent]))) : [], [run, events, names])
  const versions = useMemo(() => run ? versionsFor(runs, run) : [], [runs, run])
  const filtered = onlyKey ? messages.filter(m => m.keyPhase) : messages

  function latest() {
    const node = thread.current
    if (node) node.scrollTop = node.scrollHeight
    setAutoFollow(true)
  }
  useLayoutEffect(() => {
    if (autoFollow) latest()
  }, [run?.status, events.length, chat.turns.length, chat.pending, chat.failure, autoFollow])

  async function act(operation?: () => Promise<unknown>) {
    setActing(true)
    setActionError('')
    try {
      await operation?.()
      reload()
      await onChange()
    } catch (cause) { setActionError(errorText(cause)) }
    finally { setActing(false) }
  }

  if (!run) return <div className="page">{loadError
    ? <ErrorBanner action={<Button onClick={reload}>重试</Button>}>{loadError}</ErrorBanner>
    : <div className="loading" role="status"><IconClockCircle/> 正在读取协作记录</div>}</div>

  const action = ['queued', 'running', 'testing'].includes(run.status) ? 'pause'
    : run.status === 'paused' ? 'resume' : run.status === 'failed' ? 'retry' : undefined
  const actionLabel = action === 'pause' ? '暂停' : action === 'resume' ? '恢复执行' : '重试本轮'
  const activeNode = action === 'pause' ? run.task_states?.find(t => ['running','working','testing'].includes(t.status))?.task_id : undefined
  const previews = events.filter(e => e.type === 'model_request_preview' && run.pending_model_requests?.includes(String(e.payload.request_id)))
  const conflicts = run.status === 'waiting_decision' ? (run.conflicts ?? []).filter(c => c.status === 'open') : []
  const demoUrl = run.status === 'completed' && safeAppLink(run.demo_url) && applicationLink('run', run.scene_id, run.id)
  const detailUrl = '#tasks/runs/' + runId
  const sceneName = scenes.find(scene => scene.id === run.scene_id)?.name || run.scene_id
  const number = versions.findIndex(v => v.id === runId) + 1
  const parent = versions.findIndex(v => v.id === run.parent_run_id) + 1
  const done = run.task_states?.filter(t => t.status === 'completed').length ?? 0
  const failed = run.task_states?.find(t => t.status === 'failed')
  const stopped = canContinue(run.status)
  const headline = run.status === 'completed' ? '本轮协作已完成'
    : run.status === 'failed' ? '本轮执行失败' : run.status === 'paused' ? '本轮已暂停'
    : previews.length ? '等待确认模型请求' : activeNode ? '正在执行' + taskLabel(tasks.find(t => t.task_id === activeNode), activeNode)
    : statusNames[run.status] ?? run.status

  return <div className="collab">
    <header className="collab-head">
      <div className="collab-title"><h1 title={sceneName}>{sceneName}</h1><StatusTag status={run.status}/></div>
      <div className="collab-actions">
        {versions.length > 1 && <label className="collab-versions">
          <IconBranch/>第 {number} 轮<IconDown/>
          <select aria-label="切换协作轮次" value={runId} onChange={e => { location.hash = '#workspace/' + e.target.value }}>
            {versions.map((v, i) => <option key={v.id} value={v.id}>第 {i + 1} 轮 · {statusNames[v.status] ?? v.status} · {(v.iteration || v.requirement).slice(0, 32)}</option>)}
          </select>
        </label>}
        {action && <Button size="small" disabled={!!chat.pending} loading={acting} icon={action === 'pause' ? <IconPause/> : action === 'resume' ? <IconPlayArrow/> : <IconRefresh/>}
          onClick={() => void act(() => api.action(run.id, action))}>{actionLabel}</Button>}
        <a href={detailUrl + '/replay'} title="链路回放" aria-label="链路回放"><IconHistory/><span>回放</span></a>
        {(!panel || mobile) && <button type="button" onClick={() => setPanel(true)} aria-label="打开协作面板" title="查看进度、依赖图与产物"><IconMenuUnfold/>协作面板</button>}
      </div>
    </header>
    <div className="collab-layout">
      <section className="collab-chat" aria-label="协作对话">
        <div className="collab-thread" ref={thread} tabIndex={0} aria-label="对话记录" onScroll={event => {
          const node = event.currentTarget
          setAutoFollow(node.scrollHeight - node.scrollTop - node.clientHeight < 60)
        }}>
          <div className="collab-flow">
            <div className="collab-date">{new Date(run.created_at).toLocaleDateString('zh-CN')}　{clock(run.created_at)}</div>
            {run.parent_run_id && <a className="collab-parent" href={'#workspace/' + run.parent_run_id}>
              <IconBranch/>基于{parent ? '第 ' + parent + ' 轮' : '原任务'}迭代，查看原对话
            </a>}
            <div className="collab-user">{run.iteration || run.requirement}</div>
            <div className="collab-response">
              <span className="collab-mark"><IconShareAlt/></span>
              <div><div className="collab-name">协作团队 <small>{names.size ? names.size + ' 名成员' : '任务编排'}</small></div>
              {!!messages.length && <div className="collab-log">
                <button type="button" aria-expanded={expanded} onClick={() => {setExpanded(!expanded); setAutoFollow(false)}}>
                  <IconDown/>{expanded ? '收起执行记录' : '查看执行记录'}<span>{messages.length} 条</span>
                </button>
                {expanded && <>
                  <label><input type="checkbox" checked={onlyKey} onChange={e => setOnlyKey(e.target.checked)}/>仅关键阶段</label>
                  {!filtered.length && <p>暂无关键阶段，取消筛选可查看全部记录。</p>}
                  {filtered.map(m => <article key={m.key} className="collab-event" data-status={m.status}>
                    <i data-tone={avatarTone(m.actor)}>{m.name.slice(0, 1)}</i>
                    <div><strong>{m.name}</strong> <small>{m.phase}　{m.time}</small>
                      <p>{m.text}</p>
                      {!!m.details.length && <ul>{m.details.map((detail, index) => <li key={index}>{detail}</li>)}</ul>}
                      {m.taskId && <button type="button" onClick={() => {
                        setFocus(v => ({id:m.taskId, tick:v.tick+1})); setPanel(true)
                      }}>在依赖图中定位</button>}
                    </div>
                  </article>)}
                </>}
              </div>}
              <div className="collab-result" data-state={run.status}>
                <strong>{run.status === 'completed' ? <IconCheck/> : failed || run.status === 'failed' ? <IconExclamationCircle/> : <IconClockCircle/>}{headline}</strong>
                <p>{tasks.length ? '已完成 ' + done + ' / ' + tasks.length + ' 个任务。' : ''}
                  {failed && run.status === 'failed' && '中断于「' + taskLabel(tasks.find(t => t.task_id === failed.task_id),failed.task_id) + '」。'}
                  {run.status === 'failed' ? '可追问原因、重试本轮或修改需求后迭代。' : run.status === 'paused' ? '恢复执行可接着当前进度继续。'
                    : run.status === 'completed' ? '可以继续提问，或提出下一轮修改要求。' : ''}</p>
                {run.error && <pre>{run.error}</pre>}
                {stopped && <div className="collab-delivery">
                  {demoUrl && <a href={demoUrl}><IconLaunch/>打开应用</a>}
                  {run.status === 'completed' && run.source_revision && <Button icon={<IconDownload/>} onClick={() => void downloadRun(run.id, 'source').catch(e => setActionError(errorText(e)))}>下载源码</Button>}
                  <a href={detailUrl}>查看任务详情</a>
                </div>}
              </div></div>
            </div>
            {(loadError || actionError) && <ErrorBanner action={<Button size="small" onClick={() => {setActionError(''); retrySnapshot(n => n + 1); reload()}}>刷新</Button>}>{actionError || loadError}</ErrorBanner>}
            {conflicts.map(conflict => <ConflictPanel key={conflict.id} conflict={conflict} run={run}
              reviewData={run.artifacts?.filter(a => run.plan?.tasks?.some(t => t.task_id === a.artifact_id && t.output_schema === 'OfferAssessment')).at(-1)?.content}
              prepared={events.find(event => event.type === 'function_prepared')}
              onEvidence={() => { location.hash = detailUrl }} snapshot={snapshot} onSubmitted={() => act()}/>)}
            {previews.map(event => <article key={event.seq} className="collab-request">
              <div><h2>待确认的模型请求</h2><Button type="primary" size="small" loading={acting}
                onClick={() => void act(() => api.sendModelRequest(run.id, String(event.payload.request_id)))}>确认发送</Button></div>
              <p>{names.get(event.actor) ?? event.actor}</p><PromptBody event={event}/>
            </article>)}
            {chat.readError && <ErrorBanner action={<Button size="small" onClick={chat.reload}>重试</Button>}>未能读取对话记录。{chat.readError}</ErrorBanner>}
            {chat.turns.map(turn => <div key={turn.request_id} className="collab-turn">
              <div className="collab-user">{turn.message}</div>
              <div className="collab-response">
                <span className="collab-mark">{turn.child_run_id ? <IconBranch/> : <IconShareAlt/>}</span>
                <div><div className="collab-name">{turn.source === 'record' ? '任务记录摘要' : turn.child_run_id ? '迭代已启动' : '协作助手'}<small>{clock(turn.created_at)}</small></div>
                  {turn.source === 'model' ? <AssistantAnswer text={turn.answer}/>
                    : <div className="collab-answer">{turn.answer}</div>}
                  {turn.child_run_id && <a className="collab-next" href={'#workspace/' + turn.child_run_id}>查看迭代任务</a>}
                </div>
              </div>
            </div>)}
            {chat.pending && <>
              <div className="collab-user">{chat.pending.message}</div>
              <ThinkingBubble key={chat.pending.request_id} mode={chat.pending.mode}/>
            </>}
          </div>
        </div>
        <div className="collab-dock">
          {!autoFollow && <button className="collab-latest" type="button" onClick={latest}><IconArrowDown/>回到最新</button>}
          <FollowUp run={run} chat={chat} onSend={latest}/>
        </div>
      </section>
      {panel && <TaskDependencyPanel run={run} activeNode={activeNode} focusTask={focus.id} focusTick={focus.tick}
        mobile={mobile} close={() => setPanel(false)} demoUrl={demoUrl || undefined}/>}
    </div>
  </div>
}
