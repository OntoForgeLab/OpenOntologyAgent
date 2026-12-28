import { useEffect, useMemo, useRef, useState, type ElementRef } from 'react'
import { canContinue } from './threadHistory'
import {applicationLink} from './applicationBridge'
import { Button, Checkbox, Form, Input, Message, Radio, Select, Spin, Tabs } from '@arco-design/web-react'
import {
  IconArrowLeft, IconClockCircle, IconDownload, IconFile, IconHistory, IconLaunch,
  IconClose, IconPause, IconPlayArrow, IconPlus, IconRefresh, IconUserGroup,
} from '@arco-design/web-react/icon'
import {
  api, downloadRun, errorText, type Agent, type Conflict, type DecisionMode, type Recommendation,
  type ReplayData, type Run, type RunEvent, type Scene, type Team, type SceneSnapshot, type TeamSource, type FunctionInputs,
} from './api'
import { RoleModelSelector, useModelStrategy } from './RoleModelSelector'
import { roleModel, policyName } from './roleModels'
import { DependencyGraph, Empty, ErrorBanner, EventCard, Fields, Metrics, Panel, Raw, StatusTag, Value } from './components'
import { blockingCapabilities, missingOutputs, outputNames, TeamRoster, withBaselineRoles } from './teamConfig'
import { decisionContext, confirmationEvents } from './decisionContext'
import type {TaskSeed} from './taskFromCase'
import { functionHref, trialInputError } from './functionDraft'
import { ValidationSummary } from './CustomVerification'
import { validationSummary } from './validationSummary'
import { ruleSource } from './configuration'
import { RunOntologyTrace } from './RunOntologyTrace'
import { PromptBody } from './PromptBody'
import { defaultTaskFilter, TaskList } from './TaskList'
import { ConflictPanel, PlacementChanges, Recalculate, ConditionFields, useValidation } from './TaskReview'
import { assessedOffers, replayAtCursor, decisionsAtCursor, preparationSummary, proposalCorrection, readReplayFile } from './replayFile'
import './taskPages.css'
import './taskDetail.css'

export function safeAppLink(value?: string) {
  if (!value) return undefined
  if (value.startsWith('/') && !value.startsWith('//') && !value.includes('\\')) return value
  try {
    if (/^https?:$/.test(new URL(value).protocol)) return value
  } catch {
    return undefined
  }
  return undefined
}

const teamSources: Record<TeamSource,string> = {scene:'场景绑定',saved:'团队库',custom:'临时选人',recommended:'系统推荐'}
interface RunProps {
  scenes: Scene[]
  teams: Team[]
  agents: Agent[]
  runs: Run[]
  selected?: Run
  selectedId: string
  tab: 'detail' | 'replay'
  onTab: (tab: 'detail' | 'replay') => void
  onBack: () => void
  detailError: string
  creating: boolean
  onCreating: (open: boolean) => void
  onCreate: (id: string) => void
  refresh: () => Promise<void>
}

export function Runs({ scenes, teams, agents, runs, selected, selectedId, tab, onTab, onBack, detailError,
  creating, onCreating, onCreate, refresh }: RunProps) {
  const sceneNames = new Map(scenes.map(scene => [scene.id, scene.name]))
  const [taskFilter, setTaskFilter] = useState(defaultTaskFilter)
  const replayFile = useRef<HTMLInputElement>(null)
  const [importedReplay, setImportedReplay] = useState<ReplayData>()
  const [jump, setJump] = useState<{id:string; position:number}>()
  if (importedReplay) return <div className="page task-page">
    <Button onClick={() => setImportedReplay(undefined)} icon={<IconArrowLeft/>}>返回任务列表</Button>
    <h2>文件回放</h2><p>{String(importedReplay.run?.requirement ?? importedReplay.run?.id)}</p>
    <Replay runId={importedReplay.run!.id} file={importedReplay}/>
  </div>
  if (selectedId) {
    const detail = selected?.id === selectedId ? selected : undefined
    const summary = detail ?? runs.find(item => item.id === selectedId)
    const appLink = summary && safeAppLink(summary.demo_url) ? applicationLink('run',summary.scene_id,summary.id) : undefined
    const assessment = detail?.artifacts?.filter(a => a.artifact_id === 'mediation').at(-1)?.content
    const confirming = summary?.status === 'waiting_decision' && assessment?.requires_confirmation && !assessment?.conflict
    return <div className="page task-page">
      <button type="button" className="task-back" onClick={onBack}><IconArrowLeft/>返回任务列表</button>
      <header className="run-page-heading">
        <div className="run-page-identity">
          <div className="run-page-title"><h2>{summary ? sceneNames.get(summary.scene_id) ?? summary.scene_id : '任务'}</h2>
            {summary && tab === "detail" && <StatusTag status={confirming ? 'waiting_confirmation' : summary.status}/>}</div>
          <div className="run-page-meta">
            <code>{selectedId}</code>
            {summary?.created_at && <time dateTime={summary.created_at}><IconClockCircle/>{new Date(summary.created_at).toLocaleString('zh-CN')}</time>}
            {summary?.team_snapshot && <span><IconUserGroup/>{summary.team_snapshot.name}</span>}
          </div>
        </div>
        <div className="run-page-actions">
          <Button href={'#workspace/' + encodeURIComponent(selectedId)}>{summary && canContinue(summary.status) ? '继续对话' : '进入协作'}</Button>
          {tab === 'detail' && summary?.status === 'completed' && summary.source_revision && <Button onClick={() => void downloadRun(selectedId, 'source').catch(e => Message.error(errorText(e)))} icon={<IconDownload/>}>下载源码</Button>}
          {tab === 'detail' && summary?.status === 'completed' && appLink && <Button href={appLink} type="primary" icon={<IconLaunch/>}>打开应用</Button>}
        </div>
      </header>
      <Tabs className="run-page-tabs" activeTab={tab} onChange={key => onTab(key === 'replay' ? 'replay' : 'detail')} destroyOnHide={false}>
        <Tabs.TabPane key="detail" title={<span><IconFile/>任务详情</span>}>
          <div hidden={tab !== "detail"}>
          {detailError && <ErrorBanner action={<Button size="mini" onClick={() => void refresh()}>重试</Button>}>{detailError}</ErrorBanner>}
          {detail ? <RunDetail key={selectedId} run={detail} refresh={refresh} onEvidence={position => {setJump({id:selectedId, position}); onTab("replay")}}/> :
            !detailError && <div className="loading"><Spin/> 正在读取任务详情</div>}
          </div>
        </Tabs.TabPane>
        <Tabs.TabPane key="replay" title={<span><IconHistory/>运行回放</span>}>
          <div hidden={tab !== "replay"}>
          <Replay activeTab={tab === "replay"} key={selectedId} jump={jump?.id === selectedId ? jump : undefined} runId={selectedId} latestEventCount={detail?.metrics?.event_count}/>
          </div>
        </Tabs.TabPane>
      </Tabs>
    </div>
  }
  return <div className="page task-list-page">
    <div className="task-list-heading">
      <h2>任务列表</h2>
      <div className="toolbar">
      <input hidden ref={replayFile} type="file" accept=".json,application/json" aria-label="选择回放文件" onChange={async event => {
        const file = event.target.files?.[0]
        event.target.value = ''
        if (!file) return
        try { setImportedReplay(readReplayFile(await file.text())) }
        catch (error) { Message.error(error instanceof SyntaxError ? '回放文件不是有效 JSON' : errorText(error)) }
      }}/>
      <Button icon={<IconHistory/>} onClick={() => replayFile.current?.click()}>导入回放</Button>
      {!creating && <Button type="primary" onClick={() => onCreating(true)} icon={<IconPlus/>}>新建任务</Button>}</div>
    </div>
    {creating && <RunForm scenes={scenes} agents={agents} teams={teams}
      onCancel={() => onCreating(false)} onCreated={id => { onCreating(false); onCreate(id) }}/>}
    <TaskList runs={runs} scenes={scenes} filter={taskFilter} onFilter={setTaskFilter}/>
  </div>
}

export function RunForm({ scenes, teams, agents, onCancel, onCreated, seed, onSending }: {
  seed?:TaskSeed; onSending?:(sending:boolean)=>void
  scenes: Scene[]; teams: Team[]; agents: Agent[]; onCancel: () => void; onCreated: (id: string) => void
}) {
  const published = scenes.filter(scene => scene.revision)
  const first = published[0]
  const chooseScene = useRef<ElementRef<typeof Select>>(null)
  const publishScene = useRef<HTMLAnchorElement>(null)
  useEffect(() => {
    (chooseScene.current ?? publishScene.current)?.focus()
  }, [])
  const [sceneId, setSceneId] = useState(first?.id || '')
  const scene = published.find(scene => scene.id === sceneId)
  const [customRequirement, setRequirement] = useState<string|undefined>(seed?.requirement)
  const [mode, setMode] = useState<DecisionMode>(seed?.mode ?? 'human')
  const [previewPrompts, setPreviewPrompts] = useState(false)
  const strategy = useModelStrategy()
  const [discuss, setDiscuss] = useState(seed?.discuss ?? false)
  const [version, setVersion] = useState<SceneSnapshot>()
  const [loadError, setLoadError] = useState('')
  const [sceneAttempt, reloadScene] = useState(0)
  useEffect(() => {
    if (!scene?.revision) return
    const controller = new AbortController()
    setLoadError('')
    api.snapshot(scene.id, scene.revision, controller.signal).then(snapshot => {
      if (controller.signal.aborted) return
      if (snapshot.scene.id !== scene.id || snapshot.scene.revision !== scene.revision) throw new Error('返回的场景版本不一致，请重新加载。')
      setVersion(snapshot)
    }).catch(err => { if (!controller.signal.aborted) setLoadError(errorText(err)) })
    return () => controller.abort()
  }, [scene?.id, scene?.revision,sceneAttempt])
  const pinned = version && version.scene.id === scene?.id && version.scene.revision === scene.revision ? version.scene : undefined
  const requirement = customRequirement ?? pinned?.delivery?.requirement ?? ''
  const discussion = pinned?.delivery?.discussion
  const validation = pinned?.delivery?.validation?.function ?? discussion?.function
  const {fields, loading:checking, error:functionError, retry:retryValidation} = useValidation(validation,pinned?.kind,pinned?.id)
  const [inputs,setInputs] = useState<FunctionInputs>(seed?.inputs ?? {})
  const [failure,setFailure] = useState('')
  const [selectedSource,setSource] = useState<TeamSource>()
  const [teamId, setTeamId] = useState('')
  const [agentIds, setAgentIds] = useState<string[]>([])
  const [recommendation, setRecommendation] = useState<Recommendation>()
  const [recommending, setRecommending] = useState(false)
  const [creating, setCreating] = useState(false)
  const requirementLength = requirement.trim().length
  const ready = Boolean(pinned) && (!discuss || !!discussion) && requirementLength >= 8 && requirementLength <= 12000
  const savedTeams = teams.filter(team => team.kind !== 'base')
  const embedded = pinned?.delivery?.team
  const defaultId = pinned?.team_id ?? scene?.published_team_id ?? embedded?.id
  const defaultTeam = embedded?.id === defaultId ? embedded : savedTeams.find(t => t.id === defaultId)
  const source = selectedSource ?? (defaultId ? 'scene' : 'recommended')
  const selectedTeam = source === 'saved' ? savedTeams.find(t => t.id === teamId) : source === 'scene' ? defaultTeam : undefined
  const sceneAgents = source === 'saved' || source === 'scene' && embedded?.id !== defaultId ? agents
    : [...new Map([...agents, ...(pinned?.delivery?.agents ?? [])].map(agent => [agent.id, agent])).values()]
  const selectedIds = source === 'custom' ? agentIds : source === 'recommended' ? recommendation?.members.map(m => m.agent_id)
    : source === 'scene' && selectedTeam === embedded && selectedTeam?.agent_ids
      ? withBaselineRoles(selectedTeam.agent_ids, sceneAgents)
      : selectedTeam?.agent_ids
  const missing = selectedIds ? missingOutputs(selectedIds, sceneAgents) : []
  const recommendedMissing = blockingCapabilities(recommendation?.missing_capabilities)
  const missingMembers = selectedIds?.filter(id => !sceneAgents.some(a => a.id === id)) ?? []
  const selection = {team_source:source, ...(source === 'custom' ? {agent_ids:agentIds}
    : source === 'saved' && selectedTeam ? {team_id:selectedTeam.id, team_version:selectedTeam.version} : {})}
  const inputError = trialInputError(fields,inputs)
  const enabled = ready && !!strategy.settings && !functionError && !checking && !inputError && !!selectedIds?.length
    && !missing.length && !missingMembers.length && !recommendedMissing.length
  const changeSource = (value:TeamSource) => {
    if (value === 'custom') setAgentIds(selectedIds ?? [])
    setSource(value)
    setRecommendation(undefined)
    setFailure('')
  }
  const selectScene = (id: string) => {
    setSceneId(id)
    setInputs({})
    setFailure('')
    setSource(undefined)
    setDiscuss(false)
    setMode('human')
    setRequirement(undefined)
    setTeamId('')
    setAgentIds([])
    setRecommendation(undefined)
  }

  const advise = async () => {
    if (!scene || !ready) return
    setRecommending(true)
    try {
      const result = await api.recommend(scene.id, requirement.trim(), scene.revision, selection)
      setRecommendation(result)
    } catch (error) {
      Message.error(errorText(error))
    } finally {
      setRecommending(false)
    }
  }

  const create = async () => {
    if (!scene || !enabled || creating) return
    setFailure('')
    setCreating(true)
    onSending?.(true)
    try {
      const run = await api.create(scene.id, {
        requirement: requirement.trim(), decision_mode: mode, scene_revision: scene.revision, preview_prompts: previewPrompts,
        discuss: Boolean(discuss && discussion),
        ...(validation ? {function_inputs:inputs} : {}),
        ...strategy.input(selectedIds),
        ...selection,
      })
      onCreated(run.id)
    } catch (error) {
      setFailure(errorText(error))
    } finally {
      setCreating(false)
      onSending?.(false)
    }
  }

  return <Panel title="新建研发任务" className="create-panel">
    {!published.length ? <Empty>请先到<a ref={publishScene} href="#ontology/scenes">本体 → 业务场景</a>发布一个场景。</Empty> :
      <Form layout="vertical">
        <div className="form-grid">
          <Form.Item label="场景" required>
            <Select ref={chooseScene} aria-label="场景" value={sceneId || undefined} onChange={selectScene} disabled={!!seed || recommending || creating}
              options={published.map(item => ({ value: item.id, label: `${pinned?.id === item.id ? pinned.name : item.name} · ${item.revision?.slice(0, 12)}` }))}/>
          </Form.Item>
        </div>
        {loadError && <ErrorBanner action={<Button size="small" onClick={()=>reloadScene(sceneAttempt+1)}>重试</Button>}>{loadError}</ErrorBanner>}
        {!pinned && !loadError && <p className="muted" role="status"><Spin size={14}/> 正在读取已发布的场景规则和团队…</p>}
        {scene?.has_changes && <p>有未发布的修改。本次使用场景已发布的配置。</p>}
        <Form.Item label="需求描述或 PRD 内容" required extra="8 至 12,000 个字符">
          <Input.TextArea rows={4} aria-label="需求描述或 PRD 内容" value={requirement} maxLength={12000}
            disabled={!pinned || recommending || creating} onChange={value => { setRequirement(value); setRecommendation(undefined) }}/>
        </Form.Item>
        {validation && <div className="decision-summary">
          <strong>本体必检 · <a target="_blank" rel="noopener" href={functionHref(validation)}>{validation.code} · {validation.revision.slice(0,12)}</a></strong>
          <p>无论是否协商，均按已发布的版本核验。现场条件仅对本次任务生效。</p>
          {checking && <p role="status">检查函数版本…</p>}
          {functionError && <ErrorBanner action={<Button onClick={retryValidation}>重试</Button>}>{functionError}</ErrorBanner>}
          {version && <ConditionFields fields={fields} inputs={inputs} snapshot={version} onChange={setInputs} disabled={creating}/>}
          {inputError && <p>{inputError}</p>}
        </div>}
        {discussion && <Form.Item label="方案协商（可选）">
          <Checkbox checked={discuss} disabled={creating} onChange={value => {setDiscuss(value); if (!value) setMode('human')}}>
            由两位专家独立提案，架构师判断分歧
          </Checkbox>
        </Form.Item>}
        {discussion && discuss && <>
          <div className="decision-summary"><strong>{discussion.topic || '专家根据任务需求和本体数据独立确定目标'}</strong>
            {discussion.criteria && <p>分歧标准 · {discussion.criteria}</p>}
          </div>
          <Form.Item label="出现分歧时" extra="方案一致时直接继续。议题和判断标准可在业务场景中编辑并发布。">
            <Radio.Group type="button" value={mode} onChange={setMode}><Radio value="human">等我裁决</Radio><Radio value="rule">采用架构师推荐</Radio><Radio value="vote">三位 Agent 投票</Radio></Radio.Group>
          </Form.Item>
        </>}
        {pinned && <div className="run-team-field">
          <Form.Item label="团队来源">
            <Select aria-label="团队来源" value={source} disabled={creating || recommending} onChange={changeSource}
              options={Object.entries(teamSources).map(([value,label]) => ({value,label,disabled:value === 'scene' && !defaultId}))}/>
          </Form.Item>
          {source === 'saved' && <Form.Item label="团队库">
            <Select aria-label="团队库" value={teamId || undefined} placeholder="选择已保存团队" disabled={creating || recommending}
              onChange={value => {setTeamId(value); setRecommendation(undefined)}}
              options={savedTeams.map(t => ({value:t.id,label:t.name + ' · ' + t.id + ' · v' + t.version}))}/>
          </Form.Item>}
          {source === 'custom' && <Form.Item label="本次自选成员">
            <Select aria-label="本次自选成员" mode="multiple" value={agentIds} disabled={creating || recommending}
              onChange={ids => {setAgentIds(ids); setRecommendation(undefined)}}
              options={sceneAgents.map(a => ({ value:a.id, label:a.name + ' · ' + a.id + ' · v' + (a.version ?? 1) }))}/>
          </Form.Item>}
          {source === 'scene' && !defaultTeam && <ErrorBanner>找不到场景绑定的团队，请选择其他来源。</ErrorBanner>}
          {source === 'recommended' && !recommendation && <p>请先获取系统推荐名单，确认成员后发起任务。</p>}
          {!!missing.length && <p className="team-gap">还缺少能交付{missing.join('、')}的成员。</p>}
          {!!missingMembers.length && <ErrorBanner>角色不可用 · {missingMembers.join('、')}</ErrorBanner>}
        </div>}
        {pinned && !!selectedIds?.length && <RoleModelSelector roles={selectedIds} agents={sceneAgents}
          state={strategy} disabled={creating || recommending}/>}
        {pinned && <div className="toolbar form-actions">
          <Checkbox checked={previewPrompts} onChange={setPreviewPrompts}>每次模型调用前预览并确认</Checkbox>
          <label className="upload-button">
            读取文本或 Markdown
            <input type="file" accept=".txt,.md,.markdown,text/plain,text/markdown" disabled={recommending || creating} onChange={async event => {
              const file = event.currentTarget.files?.[0]
              if (!file) return
              if (file.size > 1024 * 1024) { Message.error('文档超过 1 MB'); return }
              try {
                const text = await file.text()
                if (text.length > 12000) { Message.error('文档超过 12,000 个字符'); return }
                setRequirement(text)
                setRecommendation(undefined)
              }
              catch (error) { Message.error(errorText(error)) }
            }}/>
          </label>
          <Button disabled={!ready || creating || (source !== 'recommended' && !selectedIds?.length)} loading={recommending} onClick={() => void advise()}>
            {source === 'recommended' ? '请 SA 推荐团队' : '请 SA 推荐分工'}</Button>
        </div>}
        {pinned && recommendation && <div className="recommendation">
          <h4>SA 推荐分工</h4>
          <ul>{recommendation.members.map(member => <li key={member.agent_id}>
            <b>{member.name}</b><span>{member.reason}</span><small>交付物 {member.deliverable.split('、').map(output => outputNames[output] ?? output).join('、')}</small>
          </li>)}</ul>
          {!!recommendedMissing.length && <ErrorBanner>
            缺少能力 {recommendedMissing.map(output => outputNames[output] ?? output).join('、')}
          </ErrorBanner>}
          <Button onClick={() => {setSource('custom'); setAgentIds(recommendation.members.map(member => member.agent_id)); setRecommendation(undefined)}}
            disabled={!recommendation.members.length || recommendedMissing.length > 0}>转为临时名单调整</Button>
        </div>}
        {pinned && <div className="decision-summary">
          <strong>提交前核对 · {pinned.name} · {pinned.revision?.slice(0,12)}</strong>
          <p>{validation ? '本体函数必检' : '数据与页面验收'} · {discuss ? '专家协商，分歧时' + ({human:'由我裁决',vote:'三人投票',rule:'采用推荐'})[mode] : '不启用专家协商'}</p>
          <p>{teamSources[source]} · {selectedTeam ? selectedTeam.name + (selectedTeam.version ? ' · v' + selectedTeam.version : '') : selectedIds?.length ? selectedIds.length + ' 位成员' : '待选择'}</p>
          {!!selectedIds?.length && <TeamRoster ids={selectedIds} agents={sceneAgents} detailed/>}
        </div>}
        {failure && <ErrorBanner>{failure}</ErrorBanner>}
      </Form>}
    <div className="drawer-actions">
      <Button disabled={creating} onClick={onCancel}>取消</Button>
      {!!published.length && <Button type="primary" loading={creating} disabled={!enabled || recommending} onClick={() => void create()}>开始研发</Button>}
    </div>
  </Panel>
}

function RunDetail({ run, refresh, onEvidence }: { run: Run; refresh: () => Promise<void>; onEvidence:(seq:number)=>void }) {
  const [snapshot,setSnapshot] = useState<SceneSnapshot>()
  const [snapshotError,setSnapshotError] = useState('')
  const [reload,setReload] = useState(0)
  const canRecalculate = ['waiting_decision','completed'].includes(run.status) && Boolean(run.scene_revision)
  useEffect(() => {
    if (!canRecalculate) return
    const controller = new AbortController()
    setSnapshotError('')
    api.snapshot(run.scene_id, run.scene_revision, controller.signal).then(value => {
      if (!controller.signal.aborted && value.scene.revision === run.scene_revision) setSnapshot(value)
    }).catch(err => { if (!controller.signal.aborted) setSnapshotError(errorText(err)) })
    return () => controller.abort()
  }, [canRecalculate,run.scene_id,run.scene_revision,reload])
  const [selectedTaskId, setSelectedTaskId] = useState('')
  useEffect(() => {
    if (window.location.hash.endsWith('/report')) {
      const report = document.querySelector<HTMLDetailsElement>('#acceptance')
      if (report) { report.open = true; report.scrollIntoView({block:'center'}) }
    }
  }, [run.id,run.status])
  const [artifactKey, setArtifactKey] = useState('')
  const [events, setEvents] = useState<RunEvent[]>([])
  const [eventError, setEventError] = useState('')
  const [acting, setActing] = useState(false)
  const prepared = events.find(e => e.type === 'function_prepared')
  const verified = [...events].reverse().find(e => e.type === 'delivery_verified')
  const agentNames = new Map(run.team_snapshot?.agents.map(agent => [agent.id, agent.name]))
  const states = new Map(run.task_states?.map(state => [state.task_id, state]))
  const tasks = run.plan?.tasks ?? []
  const selectedTask = tasks.find(task => task.task_id === selectedTaskId)
  const taskState = selectedTask ? states.get(selectedTask.task_id) : undefined
  const artifacts = run.artifacts ?? []
  const manifest = artifacts.find(a => a.artifact_id === 'AgentManifest')?.content
  const customCheck = validationSummary(run,artifacts,events)
  const completed = new Set(tasks.filter(t => states.get(t.task_id)?.status === 'completed').map(t => t.task_id))
  const latest = new Map(artifacts.filter(a => completed.has(a.artifact_id)).map(a => [a.artifact_id, a]))
  const outputs = (schema: string) => tasks.filter(t => t.output_schema === schema)
    .flatMap(t => latest.get(t.task_id) ?? [])
  const review = outputs('OfferAssessment')[0]?.content
  const offers = outputs('ExpertOffer')
  const votes = outputs('OfferVote').filter(vote => !vote.content.skipped)
  const domainTask = tasks.find(task => task.output_schema === 'DomainContract')
  const models = artifacts.filter(item => item.artifact_id === domainTask?.task_id).at(-1)?.content.models
  const artifact = artifacts.find(item => `${item.artifact_id}@${item.version}` === artifactKey) ?? artifacts.at(-1)

  useEffect(() => {
    const controller = new AbortController()
    api.events(run.id, controller.signal).then(data => { setEvents(data); setEventError('') })
      .catch(error => { if (!controller.signal.aborted) setEventError(errorText(error)) })
    return () => controller.abort()
  }, [run.id, run.metrics?.event_count, run.updated_at])

  const act = async (operation: () => Promise<unknown>) => {
    setActing(true)
    try {
      await operation()
      await refresh()
    } catch (error) {
      Message.error(errorText(error))
    } finally {
      setActing(false)
    }
  }

  return <>
    {run.conflicts?.filter(c => c.status === 'open' && run.status === 'waiting_decision').map(conflict =>
      <ConflictPanel key={conflict.id} conflict={conflict} reviewData={review} run={run} snapshot={snapshot} prepared={prepared} onSubmitted={refresh} onEvidence={onEvidence}/>)}
    <DecisionSummary conflicts={run.conflicts} review={review}/>
    {snapshotError && <ErrorBanner action={<Button size="mini" onClick={() => setReload(reload + 1)}>重试</Button>}>无法加载原场景，手动调整名单与复算暂不可用。{snapshotError}</ErrorBanner>}
    <Panel title="任务需求" className="run-brief" extra={<div className="run-inline-actions">
      {['queued', 'running', 'testing'].includes(run.status) &&
        <Button size="small" loading={acting} icon={<IconPause/>} onClick={() => void act(() => api.action(run.id, 'pause'))}>暂停</Button>}
      {run.status === 'paused' &&
        <Button size="small" loading={acting} icon={<IconPlayArrow/>} onClick={() => void act(() => api.action(run.id, 'resume'))}>恢复</Button>}
      {run.status === 'failed' &&
        <Button size="small" loading={acting} icon={<IconRefresh/>} onClick={() => void act(() => api.action(run.id, 'retry'))}>重试</Button>}
      {['queued', 'running', 'testing', 'paused', 'waiting_decision', 'rework_required'].includes(run.status) &&
        <Button size="small" status="danger" loading={acting} icon={<IconClose/>} onClick={() => {
          if (window.confirm('取消后任务不可恢复，确定取消本次任务吗？')) void act(() => api.action(run.id, 'cancel'))
        }}>取消</Button>}
      <Button type="text" size="small" icon={<IconDownload/>} onClick={() => void downloadRun(run.id, 'replay').catch(e => Message.error(errorText(e)))}>导出回放</Button>
    </div>}>
      <p className="requirement">{run.requirement}</p>
      {run.discuss != null && <p>{run.discuss ? '已启用专家协商' : '未启用专家协商'} · {run.validation ? '必须通过本体函数核验' : '数据与交付验收'}</p>}
      <ValidationSummary summary={customCheck} completed={run.status==='completed'} onEvidence={onEvidence}/>
      {(run.scene_revision || run.team_snapshot || run.model_profile || run.source_revision) &&
        <details className="run-config"><summary>运行配置</summary><dl>
          {run.team_snapshot && <div><dt>团队</dt><dd>{run.team_snapshot.name}{run.team_snapshot.version ? ` · v${run.team_snapshot.version}` : ''}</dd></div>}
          {run.role_model_policy && <div><dt>模型策略</dt><dd>{policyName(run.role_model_policy)}</dd></div>}
          {run.model_profile && <div><dt>默认模型</dt><dd>{run.model_profile.name} · v{run.model_profile.version}（{run.model_profile.model_name}）</dd></div>}
          {!!Object.keys(run.role_model_profiles ?? {}).length && <div><dt>角色模型</dt><dd><ul className="role-model-summary">
            {Object.entries(run.role_model_profiles ?? {}).map(([role, profile]) => <li key={role}>
              {agentNames.get(role) ?? role}：{profile.name} · v{profile.version}（{profile.model_name}）
              {!!run.role_model_fallbacks?.[role]?.length && <small>；备用：{run.role_model_fallbacks[role].map(item => item.name).join(' → ')}</small>}
            </li>)}
          </ul></dd></div>}
          {run.scene_revision && <div><dt>场景版本</dt><dd><code>{run.scene_revision}</code></dd></div>}
          {run.business_rules_source && <div><dt>规则来源</dt><dd>{ruleSource(run)}</dd></div>}
          {run.source_revision && <div><dt>源码版本</dt><dd><code>{run.source_revision}</code></dd></div>}
        </dl></details>}
      {run.team_snapshot && <details className="run-config"><summary>{run.team_source ? teamSources[run.team_source] : '运行时团队'} · 查看实际成员与指令</summary>
        <TeamRoster ids={run.team_snapshot.agents.map(a => a.id)} agents={run.team_snapshot.agents} detailed/>
      </details>}
      {manifest && <details className="run-config">
        <summary>本次场景规则与条件 · {ruleSource(run)}</summary>
        <p className="execution-rules">{String(manifest.scenario_prompt || '未传递文字规则')}</p>
        <dl>
          <div><dt>数据快照</dt><dd>{String(manifest.data_snapshot ?? '未记录')}</dd></div>
          <div><dt>模型版本</dt><dd>{String(manifest.template_revision ?? '未记录')}</dd></div>
          <div><dt>核验版本</dt><dd>{run.validation?.function.revision || '未记录独立核验版本'}</dd></div>
          <div><dt>现场条件</dt><dd>{prepared && preparationSummary(prepared.payload)?.facts || '无额外条件'}</dd></div>
        </dl>
        {!!run.function_inputs && Object.keys(run.function_inputs).length > 0 && <Fields values={run.function_inputs} labels={customCheck?.labels}/>}
      </details>}
      {run.parent_run_id && <a href={'#tasks/runs/' + encodeURIComponent(run.parent_run_id)}>原任务 · {run.parent_run_id}</a>}
      {customCheck && prepared && <Button size="mini" type="text" onClick={() => onEvidence(prepared.seq)}>核算条件 #{prepared.seq}</Button>}
      {run.validation && !customCheck && <p>必检函数 · <a href={functionHref(run.validation.function)}>{run.validation.function.code} · {run.validation.function.revision.slice(0,12)}</a>
        {prepared && <Button size="mini" type="text" onClick={() => onEvidence(prepared.seq)}>核算记录 #{prepared.seq}</Button>}</p>}
      {canRecalculate && snapshot && <Recalculate run={run} snapshot={snapshot} prepared={prepared}/>}
      {run.status === 'completed' && <details className="decision-summary" id="acceptance">
        <summary>交付验收 · 查看版本和报告</summary>
        {verified && <Button size="mini" type="text" onClick={() => onEvidence(verified.seq)}>交付复核通过 · 回放 #{verified.seq}</Button>}
        {latest.has('quality') ? <Fields values={latest.get('quality')!.content}/> : <p>该版本没有可查看的验收报告</p>}
        <p>源码版本 · {run.source_revision || '未记录'}</p>
      </details>}
      {run.error && <ErrorBanner>{run.error}</ErrorBanner>}
    </Panel>
    {!review && offers.length === 1 && run.discuss === false && <div className="decision-summary">
      <strong>独立方案 · {String(offers[0].content.title)}</strong>
      <p>{String(offers[0].content.summary ?? offers[0].content.rationale)}</p>
      {!!offers[0].content.verified && <details><summary>查看本体核算</summary><Value value={offers[0].content.verified}/></details>}
    </div>}
    {review && !run.conflicts?.some(c => c.status === 'open') && <details className="decision-summary">
      <summary>{review.requires_confirmation ? '重算涉及先前裁决 · 查看确认依据' : review.conflict ? '查看专家提案和裁决依据' : '协商一致 · 查看两份提案和架构师判断'}</summary>
      <PlacementChanges conflict={run.conflicts?.find(c => c.status === 'decided')}/>
      {offers.map(({ artifact_id, producer, content }) => <section key={artifact_id}>
        <h4>{agentNames.get(producer) ?? producer} · {String(content.title)}</h4>
        {!!content.objective && <p><b>自主目标</b> · {String(content.objective)}</p>}
        <p>{String(content.summary ?? '')} {String(content.rationale)}</p>
        <span>风险 · {String(content.risk)}</span>
      </section>)}
      <h4>架构师判断</h4>
      <p>{proposalNames(String(review.reason))}</p>
      {!!review.confirmation_reason && <p>{String(review.confirmation_reason)}</p>}
      {votes.map(({ artifact_id, producer, content }) => <section key={artifact_id}>
        <h4>{agentNames.get(producer) ?? producer} · 支持「{String(latest.get(String(content.preferred))?.content.title ?? content.preferred)}」</h4>
        <p>{proposalNames(String(content.reason))}</p>
      </section>)}
    </details>}
    {eventError && <ErrorBanner>{eventError}</ErrorBanner>}
    {events.filter(event => event.type === 'model_request_preview' && run.pending_model_requests?.includes(String(event.payload.request_id)))
      .map(event => <Panel key={event.seq} title={`发送前预览 · ${agentNames.get(event.actor) ?? event.actor}`}
        extra={<Button type="primary" loading={acting} onClick={() => void act(() => api.sendModelRequest(run.id, String(event.payload.request_id)))}>确认发送</Button>}>
        <PromptBody event={event}/>
      </Panel>)}
    <Panel title="协作过程" className="run-brief">
      <div className="run-inline-actions">
        <span>待裁决 {run.conflicts?.filter(c => c.status === 'open').length || 0}</span>
        <span>人工已提交 {events.filter(e => e.actor === 'local-user' && e.type === 'conflict_decided').length}</span>
        <span>授权代选 {events.filter(e => e.actor === 'delegated' && e.type === 'conflict_decided').length}</span>
        <span>退回重提 {events.filter(e => e.type === 'offers_rejected').length}</span>
        <span>Agent 投票裁决 {events.filter(e => e.actor === 'agent-vote' && e.type === 'conflict_decided').length}</span>
        <span>架构师推荐 {events.filter(e => e.actor === 'model-review' && e.type === 'conflict_decided').length}</span>
      </div>
      <Metrics run={run}/>
    </Panel>
    <RunOntologyTrace events={events} agents={agentNames} models={models} onEvidence={onEvidence}/>
    <Panel title="任务依赖图">
      {!!tasks.length ? <DependencyGraph label="任务依赖关系图" selected={selectedTaskId} onNode={setSelectedTaskId}
        nodes={tasks.map(task => ({
          id: task.task_id, title: task.name ?? task.title ?? task.task_id,
          subtitle: agentNames.get(task.agent_id) ?? task.agent_id, status: states.get(task.task_id)?.status,
        }))}
        edges={tasks.flatMap(task => task.depends_on.map(source => ({ id: `${source}:${task.task_id}`, source, target: task.task_id })))}/>
        : <Empty>计划生成后会在这里显示任务依赖。</Empty>}
      {selectedTask && <div className="task-details">
        <h4>{selectedTask.name || selectedTask.title || selectedTask.task_id}</h4>
        <Fields values={{
          task_id: selectedTask.task_id, Agent: agentNames.get(selectedTask.agent_id) ?? selectedTask.agent_id,
          模型: roleModel(run, selectedTask.agent_id, selectedTask.task_id)?.name ?? '未指定',
          依赖: selectedTask.depends_on.length ? selectedTask.depends_on : '无',
          尝试次数: taskState?.attempt, 输入: selectedTask.input_refs, 交付物: selectedTask.output_schema,
        }}/>
        {taskState && ['completed', 'failed', 'paused', 'rework_required'].includes(run.status) &&
          <Button loading={acting} icon={<IconRefresh/>} onClick={() => void act(() => api.redo(run.id, selectedTask.task_id))}>重做任务</Button>}
      </div>}
    </Panel>
    <Panel title="任务产物">
      {artifact ? <>
        <Select aria-label="选择产物" value={`${artifact.artifact_id}@${artifact.version}`} onChange={setArtifactKey}
          options={artifacts.map(item => ({
            value: `${item.artifact_id}@${item.version}`,
            label: `${item.artifact_id} · v${item.version} · ${agentNames.get(item.producer) ?? item.producer}`,
          }))}/>
        <Fields values={artifact.content ?? {}}/>
        {!!artifact.source_refs?.length && <section className="detail-section"><h4>来源引用</h4><Value value={artifact.source_refs}/></section>}
        <Raw value={artifact}/>
      </> : <Empty>尚无产物</Empty>}
    </Panel>
  </>
}

function proposalNames(text: string) {
  return text.replace(/\bdomain_plan\b/g, '领域专家方案').replace(/\bmetric_plan\b/g, '指标专家方案')
}

function DecisionSummary({ conflicts, review }: { conflicts?: Conflict[]; review?:Record<string,unknown> }) {
  const conflict = conflicts?.find(c => c.status === 'decided' && c.decision)
  const choice = conflict?.decision
  if (!conflict || !choice) return null
  const selected = conflict.options.find(o => o.id === choice.option_id)
  return <div className="decision-summary">
    <strong>{decisionContext(conflict,review).confirmation ? '重算结果已确认' : proposalNames(conflict.title)}</strong>
    <p>采用「{selected?.title ?? choice.option_id}」 · {selected?.summary ?? selected?.rationale}</p>
    {selected?.id === 'manual_plan' && selected.assignments && <details><summary>人工调整后的名单与核算</summary><Fields values={{调整后名单:selected.assignments, 核算:selected.verified}}/></details>}
    <span>{({ 'model-review':'架构师推荐','agent-vote':'Agent 投票','rule-arbiter':'规则裁决','local-user':'人工裁决',delegated:'授权代选','automated-test':'自动测试' } as Record<string,string>)[choice.operator] ?? choice.operator} · {choice.rationale}</span>
  </div>
}

const milestones: Record<string, string> = {
  function_prepared: '本体核算', plan_refined: '需求拆解', offers_assessed: '协商判断', vote_routing: '表决安排',
  run_paused: '暂停', run_resumed: '恢复',
  conflict_detected: '方案分歧', conflict_decided: '裁决', conflict_superseded: '原裁决失效',
  delivery_verified:'交付复核', recalculation_requested:'正式复算', offers_rejected: '退回重提', task_redo_requested:'任务重做', task_failed:'任务失败', automatic_repair: '返工', run_completed: '交付',
}

export function Replay({ runId, latestEventCount, file, jump, activeTab = true }: { activeTab?:boolean; jump?:{position:number}; runId: string; latestEventCount?: number; file?: ReplayData }) {
  const [data, setData] = useState<ReplayData | undefined>(file)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [position, setPosition] = useState<number>()
  const [playing, setPlaying] = useState(false)
  const [onlyPrompts, setOnlyPrompts] = useState(false)
  useEffect(() => {
    if (jump) { setOnlyPrompts(false); setPlaying(false); setPosition(jump.position) }
  }, [jump])
  const eventCount = data?.events.length ?? 0
  const cursor = Math.min(position ?? (onlyPrompts ? eventCount : 1), eventCount)
  const confirmations = useMemo(() => confirmationEvents(data?.events ?? []),[data])
  const steps = useMemo(() => data?.events.flatMap((event, index) => {
    if (confirmations.has(event.seq)) return [{index,label:event.type==='conflict_detected'?'重算待确认':'重算确认'}]
    const label = event.type === 'mcp_result' && event.payload.tool === 'ontology_run_function' && event.payload.ok === false
      ? '核验失败' : proposalCorrection(event) ? '提案修正' : Object.hasOwn(milestones, event.type) && milestones[event.type]
    return label ? [{index, label}] : []
  }), [data,confirmations])
  const visible = data?.events.slice(0, cursor) ?? []
  const active = visible.at(-1)
  const preparation = active?.type === 'function_prepared' && preparationSummary(active.payload)
  const correction = proposalCorrection(active)
  const history = replayAtCursor(visible, data?.artifacts, data?.conflicts)
  const latestConflict = history.conflicts.find(c => c.id === active?.payload.conflict_id)
  const decided = decisionsAtCursor(visible, history.conflicts)
  const assessment = [...visible].reverse().find(e=>e.type==='offers_assessed')?.payload
  const confirmation = assessment?.requires_confirmation === true && assessment.conflict === false
  const currentReview = latestConflict && decisionContext(latestConflict,assessment)
  const agentNames = new Map(data?.run?.team_snapshot?.agents.map(agent => [agent.id, agent.name]))
  agentNames.set('delegated','授权代选')
  agentNames.set('automated-test','自动测试')
  agentNames.set('local-user','本机操作人')

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    if (file) return
    api.replay(runId, controller.signal).then(result => { if (!controller.signal.aborted) setData(result) })
      .catch(err => { if (!controller.signal.aborted) setError(errorText(err)) })
    return () => controller.abort()
  }, [runId, attempt, latestEventCount, file])

  useEffect(() => {
    if (!activeTab || !playing) return
    if (cursor >= eventCount) {
      setPlaying(false)
      return
    }
    const timer = window.setTimeout(() => setPosition(cursor + 1), 400)
    return () => window.clearTimeout(timer)
  }, [playing, cursor, eventCount, activeTab])

  return <Panel title="事件时间线" className="run-playback" extra={!file && <Button size="small" type="text" onClick={() => void downloadRun(runId, 'replay').catch(e => Message.error(errorText(e)))} icon={<IconDownload/>}>下载回放</Button>}>
    <div className="run-player">
      <Button type="primary" disabled={!eventCount} icon={playing ? <IconPause/> : <IconPlayArrow/>}
        onClick={() => { if (!playing && cursor === eventCount) setPosition(0); setPlaying(!playing) }}>{playing ? '暂停' : '播放'}</Button>
      <div className="run-player-track">
        <input className="replay-range" type="range" aria-label="回放进度" min={0} max={eventCount} value={cursor} disabled={!eventCount}
          onChange={event => { setPlaying(false); setPosition(Number(event.target.value)) }}/>
        <span>{cursor} / {eventCount}</span>
      </div>
      <Button type="outline" disabled={!eventCount} onClick={() => { setPlaying(false); setPosition(eventCount) }}>查看全部</Button>
      <Checkbox checked={onlyPrompts} onChange={checked => { setOnlyPrompts(checked); if (checked) { setPlaying(false); setPosition(undefined) } }}>只看已发送的模型请求</Checkbox>
    </div>
    {!!steps?.length && <div className="replay-steps">{steps.map(({index, label}) =>
      <Button key={index} size="small" type={cursor === index + 1 ? 'primary' : 'outline'}
        onClick={() => { setOnlyPrompts(false); setPlaying(false); setPosition(index + 1) }}>{label} · #{index + 1}</Button>)}</div>}
    {!onlyPrompts && active && correction && <div className="decision-summary">
      <strong>{agentNames.get(active.actor) ?? active.actor} · 提案未通过校验，已请求修正</strong>
      <p>{correction}</p>
    </div>}
    {!onlyPrompts && active?.type === 'plan_refined' && <div className="decision-summary">
      <strong>产品经理 · {active.payload.source_first ? '先核验来源，再查对象' : '并行核验来源和对象'}{active.payload.review ? ' · 开发前评审' : ''}</strong>
      <p>{String(active.payload.reason ?? '')}</p>
    </div>}
    {!onlyPrompts && active?.type === 'function_prepared' && <div className="decision-summary">
      <strong>本体函数 · {preparation ? preparation.info : '核算本轮条件'}</strong>
      {preparation ? <p>{preparation.facts}</p> : <Fields values={active.payload}/>}
    </div>}
    {!onlyPrompts && active?.type === 'offers_assessed' && <div className="decision-summary">
      {assessedOffers(visible, history.artifacts).map(a => <div key={a.artifact_id}>
        <strong>{agentNames.get(a.producer) ?? a.producer} · {String(a.content.title)}</strong>
        <p>本轮目标 · {String(a.content.objective)}</p>
        <p>{String(a.content.rationale)} {String(a.content.summary ?? '')}</p>
      </div>)}
      <strong>{active.payload.requires_confirmation ? '复算改变了原方案，需要再次确认' : active.payload.conflict ? '架构师判断存在分歧' : '架构师判断无需裁决'}</strong>
      {confirmation ? <details><summary>查看评审原文</summary>{String(active.payload.reason)}</details>
        : <p>{proposalNames(String(active.payload.reason))}</p>}
    </div>}
    {!onlyPrompts && active?.type === 'vote_routing' && <div className="decision-summary">
      <strong>{confirmation ? '本轮结果仍需再次确认' : active.payload.voting ? '存在分歧，追加三位独立评审的投票任务' : '方案可以兼容，直接进入设计，无需投票'}</strong>
    </div>}
    {!onlyPrompts && active?.type === 'conflict_detected' && latestConflict && <div className="decision-summary">
      <strong>{confirmation ? '重算结果待确认' : proposalNames(latestConflict.title)}</strong>
      {confirmation && <p>本轮专家意见一致，重算改变了此前批准的方案，需要再次确认。</p>}
      <PlacementChanges conflict={latestConflict}/>
      {currentReview?.proposals.map(o => <p key={o.id}>{o.proposer ?? o.title} · {o.title} · {o.summary} {o.rationale}</p>)}
    </div>}
    {!onlyPrompts && active?.type === 'delivery_verified' && <div className="decision-summary">
      <strong>正式交付通过本体复核</strong>
      <p>浏览器实测结果已与选定方案核对。</p>
      <Fields values={active.payload}/>
    </div>}
    {!onlyPrompts && active?.type === 'automatic_repair' && <div className="decision-summary">
      <strong>{active.payload.repair_target === 'shell' ? '页面布局返工' : '应用交互返工'}</strong>
      <p>{active.payload.standard_components ? '使用标准组件展示本次原始记录，重新执行完整验收。'
        : active.payload.repair_target === 'shell' ? '前端专家修复布局，开发工程师更新交互后重新验收。'
        : '保留上游需求、核验结果和设计，开发工程师修复交互后重新验收。'}</p>
    </div>}
    {!onlyPrompts && <DecisionSummary conflicts={decided} review={assessment}/>}
    {!onlyPrompts && active?.type === 'offers_rejected' && <p className="decision-summary">已退回全部方案，等待专家重新提案。{String(active.payload.rationale ?? '')}</p>}
    {!onlyPrompts && history.conflicts.some(c => c.status === 'superseded') && <details className="decision-summary">
      <summary>已失效的裁决与提案</summary>
      {history.conflicts.filter(c => c.status === 'superseded').map(c => <p key={c.id}>{c.title} · {c.decision?.rationale ?? '未采纳'} · 已失效</p>)}
    </details>}
    {!onlyPrompts && !!cursor && <details className="decision-summary">
      <summary>此时的交付物与裁决 · {history.artifacts.length} 份产物</summary>
      <Fields values={{交付物:history.artifacts, 裁决:history.conflicts}}/>
    </details>}
    {!onlyPrompts && active?.type === 'mcp_result' && active.payload.tool === 'ontology_run_function' &&
      <RunOntologyTrace events={visible.filter(event => event === active || event.type === 'mcp_call')} agents={agentNames}/>}
    {!onlyPrompts && data && cursor === eventCount && active?.type === 'run_completed' &&
      <div className="decision-summary">交付完成 · 源码版本 {String(active.payload.source_revision ?? '未记录')}</div>}
    {error && <ErrorBanner action={<Button size="mini" onClick={() => setAttempt(value => value + 1)}>重试</Button>}>{error}</ErrorBanner>}
    {!data && !error && <Spin/>}
    {data && !cursor && <Empty>{eventCount ? '播放或拖动进度条查看事件' : '这次运行尚无事件'}</Empty>}
    {onlyPrompts && data && !data.events.slice(0, cursor).some(event => event.type === 'model_request') && <Empty>这段回放没有已记录的模型请求。</Empty>}
    <div className="run-timeline">{visible.filter(event => !onlyPrompts || event.type === 'model_request')
      .map(event => <EventCard key={event.seq} event={event} agents={agentNames}
        label={confirmations.has(event.seq) ? event.type==='conflict_detected'?'重算待确认':'已确认重算结果' : undefined}/>)}</div>
  </Panel>
}
