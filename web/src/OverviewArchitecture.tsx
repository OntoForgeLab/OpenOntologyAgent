import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Button, Dropdown, Menu, Modal, Select } from '@arco-design/web-react'
import { IconArrowRight, IconDown, IconHistory, IconPause, IconPlayArrow, IconPlus, IconRefresh } from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type ReplayData, type Run, type Scene } from './api'
import { ArchitectureTrace, type TraceProtocol } from './ArchitectureTrace'
import { Reader, ReleaseCases, readRelease, type Release } from './ReleaseCases'
import {applicationLink} from './applicationBridge'
import { needsAction } from './TaskList'
import { StatusTag } from './components'
import { FlowDiagram } from './FlowDiagram'
import { readArchitectureEvidence, type ArchitectureEvidence } from './architectureEvidence'
import { useLanguage } from './Language'
import './overviewArchitecture.css'

type Step = 0 | 1 | 2 | 3 | 4
type Example = { scene: Scene; run: Run }
type PlaybackSource = {
  runId:string;sceneId:string;revision?:string;title:string
  scene?:Scene;release?:Release
}
type Actions = { onTeam: () => void; onData: (id: string) => void; onReplay: (id: string) => void }

export function OverviewArchitecture({ scenes, runs, agents, onStart, ...actions }: Actions & {
  scenes: Scene[]; runs: Run[]; agents: Agent[]; onStart: () => void
}) {
  const {t} = useLanguage()
  const examples = useMemo(() => {
    const result: Example[] = []
    for (const scene of scenes) {
      if (!scene.revision) continue
      const completed = runs.filter(item => item.status === 'completed' && item.scene_id === scene.id)
      const run = completed.find(item => item.scene_revision === scene.revision) ?? completed[0]
      if (run) result.push({ scene, run })
    }
    return result
  }, [scenes, runs])
  const waiting = runs.filter(needsAction)
  const [section, setSection] = useState<'waiting'|'cases'|'recent'>('cases')
  const [releases,setReleases]=useState<Release[]>([])
  const hasRelease=releases.length>0
  const [selected, setSelected] = useState<string>()
  const sources:PlaybackSource[] = section==='cases' && hasRelease
    ? releases.map(release=>({...release, title:release.name, release, scene:scenes.find(s=>s.id===release.sceneId)}))
    : examples.map(({run,scene})=>({runId:run.id,sceneId:scene.id,revision:run.scene_revision,title:scene.name,scene}))
  const example = sources.find(item => item.runId===selected) ?? sources[0]
  return <section className="architecture" aria-labelledby="architecture-heading">
    <div className="architecture-header">
      <div><h2 id="architecture-heading">{t('多 Agent 研发工作台')}</h2>
        <p>{t('从业务本体出发，看专家如何协商、团队如何交付，再用真实应用检验结果。')}</p>
      </div>
      <div className="overview-actions">
        <Button type="primary" icon={<IconPlus/>} onClick={onStart}>{t('发起任务')}</Button>
        <Button type={section === 'waiting' ? 'outline' : 'secondary'} aria-pressed={section === 'waiting'} onClick={() => setSection('waiting')}>{t('待办')} · {waiting.length}</Button>
        {section==='cases'&&hasRelease&&!!examples.length&&<Button type="secondary" onClick={()=>setSection('recent')}>{t('最近交付')}</Button>}
        {section!=='cases'&&<Button type="secondary" onClick={()=>setSection('cases')}>{t('查看案例')}</Button>}
      </div>
    </div>
    {section === 'cases' && <ReleaseCases hasLiveCases={!!examples.length} onCatalog={setReleases}/>}
    {section === 'waiting' ? <section className="overview-queue" aria-label={t('待处理任务')}>
      {!waiting.length && <p>{t('当前没有等待裁决或恢复的任务。')}</p>}
      {waiting.map(r => <a key={r.id} href={'#tasks/runs/'+encodeURIComponent(r.id)}>
        <StatusTag status={r.status}/><span>{r.requirement}</span><small>{r.id} · {t('查看任务')}</small>
      </a>)}
    </section> : (section==='recent'||!hasRelease) && <section className="overview-cases" aria-label={t('工作台已完成任务')}>
      {examples.map(({run:r, scene:s}) => <article key={r.id}>
        <header><b>{s.name}</b><small>{r.scene_revision === s.revision ? t('当前发布版') : t('历史版本')} · {r.scene_revision?.slice(0,8) || t('未记录')}</small></header>
        <p title={r.requirement}>{r.requirement}</p>
        <small>{t('工作台已完成')} · {r.discuss == null ? t('历史任务，见回放') : !r.discuss
          ? r.validation?.function || (r.scene_revision === s.revision && !s.has_changes && (s.delivery?.validation || s.delivery?.discussion?.function)) ? t('独立方案') : t('未启用协商')
          : t('方案协商，分歧时') + (({human:t('人工裁决'),rule:t('采用推荐'),vote:t('专家表决')})[r.decision_mode] || t('按任务配置'))}</small>
        <div><a href={'#tasks/runs/'+encodeURIComponent(r.id)+'/replay'}>{t('运行回放')}</a>
          <a href={'#tasks/runs/'+encodeURIComponent(r.id)+'/report'}>{t('验收报告')}</a>
          {r.demo_url && <a href={applicationLink('run',r.scene_id,r.id)}>{t('打开应用')}</a>}
        </div>
      </article>)}
    </section>}
    {section === 'cases'&& <h3 className="flow-section-title">{t('研发协作架构')}</h3>}
    {section !== 'waiting' && (example ? <CasePlayback key={(example.release?'release-':'live-')+example.runId} example={example} agents={agents} {...actions}
      selector={<Select className="flow-case-select" aria-label={t('运行案例')} value={example.runId} onChange={setSelected}
        options={sources.map(item => ({ value:item.runId, label:item.title }))}/>}/>
      : <div className="architecture-board flow-case-board">
        <FlowDiagram step={0} expertName={t('业务专家')}/>
        <div className="flow-case-footer"><span className="flow-case-status">{t('当前工作台尚无可展示的已完成任务。上图仅展示协作流程。')}</span></div>
      </div>)}
  </section>
}

function describeStep(step: Step, evidence: ArchitectureEvidence, expert: string, en: boolean) {
  const count = evidence.related.length
  switch (step) {
    case 1: return en ? 'The coordinator assigns a task to ' + expert : `编排器向${expert}分派任务`
    case 2: return en ? expert + ' looks up ' + evidence.anchor.name : `${expert}查询「${evidence.anchor.name}」`
    case 3: return en ? 'Read ' + count + ' records linked to ' + evidence.anchor.name : `读取「${evidence.anchor.name}」关联的 ${count} 条明细`
    case 4: return en ? expert + ' sends results back to the team' : `${expert}将结果交回研发团队`
    default: return ''
  }
}

function CasePlayback({ example, agents, selector, onTeam, onData, onReplay }: Actions & {
  example: PlaybackSource; agents: Agent[]; selector: ReactNode
}) {
  const {t, en} = useLanguage()
  const {runId,scene,revision,release}=example
  const [showReplay,setShowReplay]=useState(false)
  const openReplay = () => {
    setProtocol(undefined)
    if(release) setShowReplay(true)
    else onReplay(runId)
  }
  const [replay, setReplay] = useState<ReplayData>()
  const events = replay?.events
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [protocol, setProtocol] = useState<TraceProtocol>()
  const [step, setStep] = useState<Step>(0)
  const [playback, setPlayback] = useState<'idle' | 'playing' | 'paused' | 'finished'>('idle')
  const playing = playback === 'playing'
  const remaining = useRef(2300)
  useEffect(() => {
    const controller = new AbortController()
    const load = release ? readRelease(release,controller.signal).then(data=>data.replay) : api.replay(runId,controller.signal)
    load.then(result => { if (!controller.signal.aborted) setReplay(result) })
      .catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)) })
    return () => controller.abort()
  }, [runId, release, attempt])
  const evidence = useMemo(() => readArchitectureEvidence(events ?? []), [events])
  const expert = (replay?.run?.team_snapshot?.agents ?? agents)
    .find(agent => agent.id === evidence?.actor)?.name ?? evidence?.actor ?? t('业务专家')
  useEffect(() => {
    if (!playing) return
    const started = performance.now()
    let advanced = false
    const timer = window.setTimeout(() => {
      advanced = true
      remaining.current = 2300
      if (step === 4) setPlayback('finished')
      else setStep((step + 1) as Step)
    }, remaining.current)
    return () => {
      window.clearTimeout(timer)
      if (!advanced) remaining.current = Math.max(0, remaining.current - (performance.now() - started))
    }
  }, [playing, step])
  function togglePlay() {
    if (playing) { setPlayback('paused'); return }
    if (playback !== 'paused') {
      remaining.current = 2300
      setStep(1)
    }
    setPlayback('playing')
  }
  const playLabel = playing ? t('暂停') : playback === 'finished' ? t('重新播放') : playback === 'paused' ? t('继续播放') : t('播放案例')
  const status = error ? t('读取事件失败') + ' · ' + error : !events ? t('正在读取运行事件…') : !evidence ? t('此运行缺少完整的本体查询链路，可查看已有事件。')
    : step ? describeStep(step, evidence, expert, en) : release ? t('交付回放') + ' · ' + runId : revision===scene?.revision ? t('已完成运行') : t('历史版本') + ' · ' + t('已完成运行')
  const hasA2A = events?.some(item => item.type === 'a2a_message' && item.payload.direction === 'request')
  const hasMcp = events?.some(item => item.type === 'mcp_result' && String(item.payload.tool).startsWith('ontology_'))
  return <div className="architecture-board flow-case-board">
    <div className="flow-case-toolbar">
      <div className="flow-case-choice"><span className="flow-case-label">{t('运行案例')}</span>{selector}</div>
      <Button type="primary" icon={playing ? <IconPause/> : playback === 'finished' ? <IconRefresh/> : <IconPlayArrow/>}
        onClick={togglePlay} disabled={!evidence}>{playLabel}</Button>
    </div>
    <FlowDiagram evidence={evidence} step={step} playing={playing} expertName={expert}/>
    <div className="flow-case-footer">
      <div className="flow-case-status" role="status" aria-live="polite">
        {step > 0 ? <span className="flow-case-position">{step} / 4</span> : <IconHistory aria-hidden="true"/>}
        <span>{playback === 'paused' && t('已暂停') + ' · '}{status}</span>
        {error && <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1) }}>{t('重试')}</button>}
      </div>
      <div className="flow-case-links">
        <Dropdown trigger="click" position="br" droplist={<Menu onClickMenuItem={key => {
          if (key === 'team') onTeam()
          if (key === 'ontology' && scene) onData(scene.id)
          if (key === 'A2A' || key === 'MCP') setProtocol(key)
        }}>
          <Menu.Item key="team">{t('团队配置')}</Menu.Item>
          {scene && <Menu.Item key="ontology">{revision===scene.revision ? t('查看本体') : t('查看当前发布版本体')}</Menu.Item>}
          {hasA2A && <Menu.Item key="A2A">{t('A2A 分派记录')}</Menu.Item>}
          {hasMcp && <Menu.Item key="MCP">{t('MCP 查询记录')}</Menu.Item>}
        </Menu>}><Button size="small" type="text" aria-haspopup="menu">{t('相关入口')} <IconDown/></Button></Dropdown>
        <Button size="small" type="text" onClick={openReplay}>{t('查看运行回放')} <IconArrowRight/></Button>
      </div>
    </div>
    {protocol && <ArchitectureTrace runId={runId} protocol={protocol} loadedReplay={replay}
      onClose={() => setProtocol(undefined)} onRun={openReplay}/>}
    {release && showReplay && <Modal visible title={release.name+' · 离线回放'} footer={null} onCancel={()=>setShowReplay(false)}
      style={{width:'min(1180px,96vw)'}} className="case-modal" autoFocus focusLock>
      <Reader entry={release} view="回放"/>
    </Modal>}
  </div>
}
