import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import {
  IconArrowRise, IconArrowUp, IconAttachment, IconBook, IconBranch, IconCheckCircle, IconClose, IconCompass,
  IconDown, IconEdit, IconExperiment, IconFile, IconHeart, IconLoading, IconPlayArrow, IconRefresh, IconSafe,
  IconSettings, IconStorage, IconThunderbolt, IconUserGroup,
} from '@arco-design/web-react/icon'
import {
  api, errorText, type Agent, type DecisionMode, type FunctionInputs, type Recommendation,
  type Scene, type SceneSnapshot, type Team, type TeamSource,
} from './api'
import { RoleModelSelector, useModelStrategy } from './RoleModelSelector'
import { blockingCapabilities, isSpecialist, missingOutputs, outputNames, withBaselineRoles } from './teamConfig'
import { ConditionFields, useValidation } from './TaskReview'
import { functionHref, trialInputError } from './functionDraft'
import { useLanguage } from './Language'
import type { Message } from './locale'
import './conversation.css'

interface ConversationProps {
  scenes: Scene[]
  teams: Team[]
  agents: Agent[]
  initialSceneId?: string
  onCreated: (id: string) => void
}

interface RequirementEntry {
  text: string
  attachment?: string
}

const minimumLength = 8
const maximumLength = 12000
const examples: Record<string, { title: Message; detail: Message; tone: string; icon: ReactNode }> = {
  'bay-coldchain': { title: '冷链分仓调度', detail: '模拟线路中断，调整运单分配', tone: 'blue', icon: <IconStorage/> },
  'flood-shelter': { title: '洪灾安置与调配', detail: '按可用容量生成家庭安置名单', tone: 'teal', icon: <IconSafe/> },
  'supply-rubber': { title: '原材料涨价分析', detail: '追踪橡胶涨价对下游企业的影响', tone: 'amber', icon: <IconExperiment/> },
  'ukraine-hospital': { title: '儿童医院诊疗恢复', detail: '对照患者转诊和院区修复记录', tone: 'violet', icon: <IconHeart/> },
  'iran-schools': { title: '学校修复与复课', detail: '按日期比较校舍修复与复课进度', tone: 'blue', icon: <IconBook/> },
  'river-relief': { title: '洪灾跨区转移', detail: '模拟道路关闭，重新规划转移路线', tone: 'teal', icon: <IconCompass/> },
}
const modes: Record<DecisionMode, Message> = { human: '由我裁决', rule: '采用架构师推荐', vote: '三位智能体投票' }

function SwarmMark() {
  return <svg className="conversation-relay" viewBox="0 0 240 76" aria-hidden="true" fill="none">
    {[-1, 1].map(direction => <g key={direction} transform={`translate(120 38) scale(${direction} 1)`}>
      <g stroke="#c4bbef" strokeWidth="1.4">
        <path d="M17 0H85M23 -8C52 -8 42 -24 69 -24H82M23 8C52 8 42 24 69 24H82"/>
        <path strokeDasharray="2 4" d="M85 -24H105M85 24H105M90 0H118"/>
      </g>
      <circle cx="74" cy="-24" r="4.5" stroke="#a599ec" strokeWidth="1.6" fill="white"/>
      <circle cx="96" cy="0" r="4" fill="#9174e7"/>
      <circle cx="74" cy="24" r="4.5" stroke="#77c5b6" strokeWidth="1.6" fill="white"/>
      <circle className="conversation-signal" cx="51" cy="0" r="2.6" fill="#674add"/>
    </g>)}
    <path fill="#f1eeff" d="M120 1 152 19.5V56.5L120 75 88 56.5V19.5Z"/>
    <path fill="#7254e3" d="M120 7 147 22.5 120 38 93 22.5Z"/>
    <path fill="#4d36b5" d="M93 22.5 120 38V69L93 53.5Z"/>
    <path fill="#8f74fa" d="M147 22.5 120 38V69L147 53.5Z"/>
    <g stroke="white" strokeWidth="3.25" strokeLinecap="round">
      <path d="M107 30.5 120 38 133 30.5M120 38V53"/>
      {[[107,30.5],[133,30.5],[120,53],[120,38]].map(([x,y]) => <circle key={y + '-' + x} cx={x} cy={y} r="2.5" fill="white"/>)}
    </g>
  </svg>
}

// A scene list can include unpublished edits. Only use settings and agents from the published snapshot.
function usePublishedScene(scene?: Scene) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{ key: string; snapshot?: SceneSnapshot; error?: string }>()
  const { id, revision } = scene ?? {}
  const key = JSON.stringify([id, revision, attempt])
  useEffect(() => {
    if (!id || !revision) return
    const controller = new AbortController()
    api.snapshot(id, revision, controller.signal).then(snapshot => {
      if (controller.signal.aborted) return
      if (snapshot.scene.id !== id || snapshot.scene.revision !== revision) throw new Error('返回的场景版本不一致，请重新加载。')
      setResult({ key, snapshot })
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ key, error: errorText(error) })
    })
    return () => controller.abort()
  }, [id, revision, key])
  return { ...(result?.key === key ? result : undefined), retry: () => setAttempt(value => value + 1) }
}

export function Conversation({ scenes, teams, agents, initialSceneId, onCreated }: ConversationProps) {
  const {t, en} = useLanguage()
  const published = scenes.filter(item => item.revision)
  const [sceneId, setSceneId] = useState(initialSceneId ?? published[0]?.id)
  const scene = published.find(item => item.id === sceneId)
  const { snapshot, error: sceneError, retry: retryScene } = usePublishedScene(scene)
  const pinned = snapshot?.scene
  const discussion = pinned?.delivery?.discussion
  const validation = pinned?.delivery?.validation?.function ?? discussion?.function
  const { fields, loading: checking, error: functionError, retry: retryValidation } = useValidation(validation, pinned?.kind, pinned?.id)
  const [inputs, setInputs] = useState<FunctionInputs>({})
  const [sourceChoice, setSourceChoice] = useState<TeamSource>()
  const [teamId, setTeamId] = useState('')
  const [agentIds, setAgentIds] = useState<string[]>([])
  const [mode, setMode] = useState<DecisionMode>('human')
  const [discuss, setDiscuss] = useState(false)
  const [previewPrompts, setPreviewPrompts] = useState(false)
  const strategy = useModelStrategy()
  const [entries, setEntries] = useState<RequirementEntry[]>([])
  // Undefined requests the selected example. A user edit, including clearing the text, always wins over a late response.
  const [editedDraft, setDraft] = useState<string | undefined>(initialSceneId ? undefined : '')
  const draft = editedDraft ?? (pinned ? pinned.delivery?.requirement || `基于「${pinned.name}」开发一个可核对业务结论的应用。${pinned.summary ?? ''}` : '')
  const [attachment, setAttachment] = useState<{ name: string; value: string }>()
  const [recommendation, setRecommendation] = useState<Recommendation>()
  const [pending, setPending] = useState<'reading' | 'advising' | 'creating'>()
  const [error, setError] = useState('')
  const [reviewExpanded, setReviewExpanded] = useState(false)
  const [exampleStart, setExampleStart] = useState(0)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const review = useRef<HTMLDivElement>(null)
  const settings = useRef<HTMLDialogElement>(null)
  const formId = useId()

  const savedTeams = teams.filter(item => item.kind !== 'base')
  const embedded = pinned?.delivery?.team
  const defaultId = pinned?.team_id || scene?.published_team_id || embedded?.id
  const source = sourceChoice ?? (defaultId ? 'scene' : 'recommended')
  const selectedTeam = source === 'saved' ? savedTeams.find(item => item.id === teamId)
    : source === 'scene' ? (embedded?.id === defaultId ? embedded : savedTeams.find(item => item.id === defaultId)) : undefined
  const sceneAgents = source === 'saved' || (source === 'scene' && embedded?.id !== defaultId)
    ? agents : [...new Map([...agents, ...(pinned?.delivery?.agents ?? [])].map(agent => [agent.id, agent])).values()]
  const selectedIds = source === 'custom' ? agentIds : source === 'recommended'
    ? recommendation?.members.map(member => member.agent_id)
    : source === 'scene' && selectedTeam === embedded && selectedTeam?.agent_ids
      ? withBaselineRoles(selectedTeam.agent_ids, sceneAgents)
      : selectedTeam?.agent_ids
  const missing = selectedIds?.length ? missingOutputs(selectedIds, sceneAgents) : []
  const recommendedMissing = blockingCapabilities(recommendation?.missing_capabilities)
  const unavailable = selectedIds?.filter(id => !sceneAgents.some(agent => agent.id === id)) ?? []
  const teamIssue = !pinned ? '' : source === 'scene' && !selectedTeam ? t('找不到场景绑定的团队，请选择其他团队。')
    : source === 'recommended' && !recommendation ? t('先获取推荐名单，确认成员后即可开始。')
    : !selectedIds?.length ? t('请选择团队或成员。')
    : unavailable.length ? `以下成员不可用，请调整团队。\n${unavailable.join('、')}`
    : missing.length ? `请补充能交付${missing.join('、')}的成员。` : ''
  const selection = { team_source: source, ...(source === 'custom' ? { agent_ids: agentIds }
    : source === 'saved' && selectedTeam ? { team_id: selectedTeam.id, team_version: selectedTeam.version } : {}) }
  const requirement = entries.map(entry => entry.text).join('\n\n')
  const remaining = maximumLength - requirement.length - (entries.length ? 2 : 0)
  const ready = Boolean(pinned && requirement.length >= minimumLength && !draft.trim())
  const busy = Boolean(pending)
  const inputError = trialInputError(fields, inputs)
  const canCreate = ready && !!strategy.settings && !busy && !teamIssue && !checking && !functionError && !inputError && !recommendedMissing.length
  const canAdvise = ready && !busy && (source === 'recommended' || !!selectedIds?.length)
  const visibleExamples = published.slice(exampleStart).concat(published.slice(0, exampleStart)).slice(0, 4)


  useEffect(() => {
    if (entries.length) review.current?.scrollIntoView({ block: 'nearest' })
  }, [entries.length])

  useEffect(() => {
    const field = textarea.current
    if (field) {
      field.style.height = 'auto'
      field.style.height = field.scrollHeight + 'px'
    }
  }, [draft])

  const chooseScene = (id: string) => {
    setSceneId(id)
    setInputs({})
    setDiscuss(false)
    setMode('human')
    setTeamId('')
    setAgentIds([])
    setSourceChoice(undefined)
    setRecommendation(undefined)
    setReviewExpanded(false)
    setError('')
  }

  const useExample = (item: Scene) => {
    chooseScene(item.id)
    setDraft(undefined)
    setAttachment(undefined)
    textarea.current?.focus()
  }

  const submitDraft = (event?: FormEvent) => {
    event?.preventDefault()
    const text = draft.trim()
    if (busy || !scene || !text) return
    if (!entries.length && text.length < minimumLength) {
      setError(t('请补充目标或验收条件，需求至少需要 8 个字符。'))
      return
    }
    if (text.length > remaining) {
      setError(t('需求及补充合计不能超过 12,000 个字符。'))
      return
    }
    setEntries(previous => [...previous, { text, attachment: attachment?.name }])
    setDraft('')
    setAttachment(undefined)
    setRecommendation(undefined)
    setError('')
  }

  const handleKeys = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229) {
      event.preventDefault()
      submitDraft()
    }
  }

  const editRequirement = () => {
    const content = [requirement, draft.trim()].filter(Boolean).join('\n\n')
    const previousFile = entries.length === 1 && !draft.trim() ? entries[0].attachment : undefined
    setDraft(content)
    setEntries([])
    setAttachment(previousFile ? { name: previousFile, value: content } : undefined)
    setRecommendation(undefined)
    setError('')
    requestAnimationFrame(() => textarea.current?.focus())
  }

  const loadFile = async (file: File) => {
    if (file.size > 1024 * 1024) { setError(t('文档超过 1 MB。')); return }
    if (!/\.(txt|md|markdown)$/i.test(file.name)) { setError(t('请选择 TXT 或 Markdown 文档。')); return }
    setPending('reading')
    setError('')
    try {
      const text = (await file.text()).trim()
      if (!text) { setError(t('文档没有内容。')); return }
      if (text.length > remaining) { setError(t('文档内容与已发送需求合计不能超过 12,000 个字符。')); return }
      setDraft(text)
      setAttachment({ name: file.name, value: text })
    } catch (cause) { setError(errorText(cause)) }
    finally {
      setPending(undefined)
      requestAnimationFrame(() => textarea.current?.focus())
    }
  }

  const advise = async () => {
    if (!pinned || !canAdvise) return
    setPending('advising')
    setError('')
    try { setRecommendation(await api.recommend(pinned.id, requirement, pinned.revision, selection)) }
    catch (cause) { setError(errorText(cause)) }
    finally { setPending(undefined) }
  }

  const create = async () => {
    if (!pinned || !canCreate) return
    setPending('creating')
    setError('')
    try {
      const run = await api.create(pinned.id, {
        requirement, decision_mode: mode, scene_revision: pinned.revision, preview_prompts: previewPrompts,
        discuss: Boolean(discuss && discussion), ...(validation ? { function_inputs: inputs } : {}),
        ...strategy.input(selectedIds), ...selection,
      })
      onCreated(run.id)
    } catch (cause) { setError(errorText(cause)) }
    finally { setPending(undefined) }
  }

  const sceneOptions = published.map(item => <option key={item.id} value={item.id}>
    {pinned?.id === item.id ? pinned.name : item.name}
  </option>)
  const composer = <form className="conversation-composer" aria-label={t('需求输入')} onSubmit={submitDraft}>
    <textarea ref={textarea} value={draft} maxLength={Math.max(0, remaining)} rows={2} disabled={!scene || busy || remaining < 1}
      aria-label={entries.length ? t('补充需求') : t('描述需求或粘贴 PRD')} onKeyDown={handleKeys}
      onChange={event => { setDraft(event.target.value); setError('') }}
      placeholder={entries.length ? t('补充业务边界、预期交付物或验收条件…') : t('描述想解决的业务问题，或导入需求文档…')}/>
    {attachment && <div className="conversation-file" title={attachment.name}>
      <IconFile/><span>{attachment.name}</span>
      <button type="button" aria-label={t('移除附件')} disabled={busy} onClick={() => {
        if (draft === attachment.value) setDraft('')
        setAttachment(undefined)
      }}><IconClose/></button>
    </div>}
    <div className="conversation-composer-tools">
      <div className="conversation-toolset">
        <input ref={fileInput} type="file" hidden aria-label={t('选择需求文档')} accept=".txt,.md,.markdown,text/plain,text/markdown"
          disabled={!scene || busy} onChange={event => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (file) void loadFile(file)
          }}/>
        <button className="conversation-tool conversation-attach" type="button" disabled={!scene || busy} onClick={() => fileInput.current?.click()} aria-label={t('导入需求文档')} title={t('导入 TXT 或 Markdown，最大 1 MB')}>
          {pending === 'reading' ? <IconLoading className="conversation-spin"/> : <IconAttachment/>}
        </button>
        <label className="conversation-tool conversation-scene-button" title={pinned?.name ?? scene?.name}>
          <IconBranch/><span>{pinned?.name ?? scene?.name ?? (published.length ? t('选择已发布场景') : t('无已发布场景'))}</span><IconDown/>
          <select aria-label={t('切换业务场景')} value={scene?.id ?? ''} disabled={!published.length || busy} onChange={event => chooseScene(event.target.value)}>
            {!scene && <option value="" disabled>{t('选择已发布场景')}</option>}
            {sceneOptions}
          </select>
        </label>
        <button className="conversation-tool" type="button" disabled={!pinned || busy} aria-label={t('编排设置')} title={t('编排设置')}
          aria-haspopup="dialog" onClick={() => settings.current?.showModal()}>
          <IconSettings/><span className="conversation-setting-text">{t('编排设置')}</span>
        </button>
      </div>
      <button className="conversation-send" type="submit" aria-label={entries.length ? t('添加补充') : t('发送需求')}
        disabled={!scene || busy || !draft.trim()} title={entries.length ? t('添加补充') : t('发送需求')}><IconArrowUp/></button>
    </div>
  </form>

  return <section className={`conversation${entries.length ? ' conversation-has-messages' : ''}`} aria-label={t('研发对话')}>
    <div className="conversation-column">
      {!entries.length ? <div className="conversation-intro">
        <SwarmMark/>
        <h1>{t('今天想开发什么应用？')}</h1>
        <p>{t('选好业务场景，描述你的目标。确认分工后，智能体将协作开发并验证应用。')}</p>
      </div> : <div className="conversation-thread" aria-label={t('任务创建记录')}>
        {entries.map((entry, index) => <article className="conversation-user" key={index}>
          {entry.attachment && <div className="conversation-thread-attachment"><IconFile/>{entry.attachment}</div>}
          <p>{entry.text}</p>
        </article>)}
        <article className="conversation-response" ref={review}>
          <div className="conversation-speaker"><IconBranch/><h1>{t('确认协作方案')}</h1>
            <button className="conversation-inline" type="button" disabled={busy} onClick={editRequirement}><IconEdit/>{t('编辑需求')}</button>
          </div>
          {pinned && <>
            <div className="conversation-review">
              <dl>
                <div><dt><IconBranch/>{t('业务场景')}</dt><dd>{pinned.name}<code title={pinned.revision}>{pinned.revision?.slice(0, 8)}</code></dd></div>
                <div><dt><IconUserGroup/>{t('协作团队')}</dt><dd>
                  {source === 'custom' ? t('本次自选') : source === 'recommended' ? t('系统推荐') : selectedTeam?.name ?? t('待选择')}
                  {!!selectedIds?.length && <button className="conversation-inline" type="button" onClick={() => setReviewExpanded(!reviewExpanded)} aria-expanded={reviewExpanded}>
                    {selectedIds.length}{en ? ' members' : ' 位成员'}<IconDown/>
                  </button>}
                </dd></div>
                {reviewExpanded && !!selectedIds?.length && <div className="conversation-roster">
                  <dt>{t('成员名单')}</dt>
                  <dd>{selectedIds.map(id => <span key={id}>{sceneAgents.find(agent => agent.id === id)?.name ?? id}</span>)}</dd>
                </div>}
                <div><dt><IconSafe/>{t('执行方式')}</dt><dd>
                  {discuss && discussion ? t('专家独立提案，分歧时') + t(modes[mode]) : t('按团队分工执行')}
                  {previewPrompts && <span>{t('每次模型调用前确认')}</span>}
                </dd></div>
              </dl>
              {validation && <div className="conversation-conditions">
                <p>{t('本体核验')}<a target="_blank" rel="noopener" href={functionHref(validation)}>{validation.code}<IconArrowRise/></a></p>
                {checking && <p role="status">{t('正在读取核验条件…')}</p>}
                {functionError && <div className="conversation-error" role="alert">{functionError}
                  <button className="conversation-inline" type="button" onClick={retryValidation}><IconRefresh/>{t('重试')}</button>
                </div>}
                {snapshot && <ConditionFields fields={fields} inputs={inputs} snapshot={snapshot} onChange={setInputs} disabled={busy}/>}
                {inputError && <p className="conversation-warning" role="status">{inputError}</p>}
              </div>}
            </div>
            {scene?.has_changes && <p className="conversation-warning">{t('场景有未发布的修改。本次使用已发布版本。')}</p>}
            {teamIssue && <p className="conversation-warning" role="status">{teamIssue}</p>}
            {recommendation && <div className="conversation-recommendation" aria-live="polite">
              <h2><IconThunderbolt/>{t('架构师推荐分工')}</h2>
              <ul>{recommendation.members.map(member => <li key={member.agent_id}>
                <strong>{member.name}</strong><span>{member.reason}</span>
                <small>交付 {member.deliverable.split('、').map(output => outputNames[output] ?? output).join('、')}</small>
              </li>)}</ul>
              {!!recommendedMissing.length && <p className="conversation-warning">还缺少能交付{recommendedMissing.map(output => outputNames[output] ?? output).join('、')}的成员。</p>}
              <button className="conversation-secondary" type="button" disabled={busy || !recommendation.members.length || recommendedMissing.length > 0}
                onClick={() => {
                  setSourceChoice('custom')
                  setAgentIds(recommendation.members.map(member => member.agent_id))
                  setReviewExpanded(true)
                  setRecommendation(undefined)
                }}><IconCheckCircle/>{t('采用推荐名单')}</button>
            </div>}
            <div className="conversation-review-actions">
              <button type="button" className="conversation-secondary" disabled={busy} onClick={() => settings.current?.showModal()}><IconSettings/>{t('调整方案')}</button>
              <button type="button" className="conversation-secondary" disabled={!canAdvise} onClick={() => void advise()}>
                {pending === 'advising' ? <IconLoading className="conversation-spin"/> : <IconThunderbolt/>}{source === 'recommended' ? t('推荐团队') : t('推荐分工')}
              </button>
              <button type="button" className="conversation-primary" disabled={!canCreate} onClick={() => void create()}>
                {pending === 'creating' ? <IconLoading className="conversation-spin"/> : <IconPlayArrow/>}{t('开始协作')}
              </button>
            </div>
            {draft.trim() && <p className="conversation-supplement-note">{t('请先发送补充内容，或清空输入框后开始协作。')}</p>}
          </>}
        </article>
      </div>}
      <div className="conversation-input-area">
        {composer}
        {error && <p className="conversation-error" role="alert">{error}</p>}
        {!published.length ? <p className="conversation-note">{t('发布一个业务场景后即可创建任务。')}<a href="#ontology/scenes">{t('打开业务场景')}</a></p>
          : !scene ? <p className="conversation-warning">{t('当前场景不可用，请切换到其他已发布场景。')}</p>
          : sceneError ? <div className="conversation-error" role="alert">{sceneError}
            <button type="button" className="conversation-inline" onClick={retryScene}><IconRefresh/>{t('重试')}</button>
          </div> : <div className="conversation-note">
            {!pinned ? <span role="status">{t('正在读取已发布的场景和团队…')}</span>
              : <span>{t('Enter 发送，Shift + Enter 换行')}</span>}
            <span>{(requirement.length + draft.length + (entries.length && draft.trim() ? 2 : 0)).toLocaleString('zh-CN')} / 12,000</span>
          </div>}
      </div>
      {!entries.length && !!published.length && <section className="conversation-starters" aria-label={t('场景示例')}>
        <div className="conversation-starters-title">
          <h2>{t('从场景示例开始')}</h2>
          {published.length > 4 && <button className="conversation-inline" type="button" disabled={busy} onClick={() => setExampleStart((exampleStart + 4) % published.length)}>
            <IconRefresh/>{t('换一组')}
          </button>}
        </div>
        <div className="conversation-starter-grid">{visibleExamples.map(item => {
          const example = examples[item.id]
          return <button type="button" className="conversation-starter" key={item.id} disabled={busy} onClick={() => useExample(item)}>
            <span className={`conversation-starter-icon ${example?.tone ?? ''}`} aria-hidden="true">{example?.icon ?? <IconBranch/>}</span>
            <span><strong>{example ? t(example.title) : item.name}</strong><small>{example ? t(example.detail) : item.summary}</small></span><IconArrowRise/>
          </button>
        })}</div>
      </section>}
    </div>
    <dialog ref={settings} className="conversation-options" aria-labelledby={formId + '-title'}>
      <div className="conversation-options-heading">
        <h2 id={formId + '-title'}>{t('编排设置')}</h2>
        <button type="button" className="conversation-tool" aria-label={t('关闭设置')} onClick={() => settings.current?.close()}><IconClose/></button>
      </div>
      <div className="conversation-options-fields">
        <OptionField label={t('已发布场景')}><select value={scene?.id ?? ''} disabled={busy} onChange={event => chooseScene(event.target.value)}>
          {sceneOptions}
        </select></OptionField>
        {pinned ? <>
          <OptionField label={t('团队来源')}><select value={source} onChange={event => {
            const next = event.target.value as TeamSource
            if (next === 'custom') setAgentIds(selectedIds ?? [])
            setSourceChoice(next)
            setRecommendation(undefined)
            setError('')
          }}>
            <option value="scene" disabled={!defaultId}>{defaultId ? t('场景绑定团队') : t('场景未绑定团队')}</option>
            <option value="saved" disabled={!savedTeams.length}>{t('团队库')}</option>
            <option value="custom">{t('自选成员')}</option>
            <option value="recommended">{t('系统推荐')}</option>
          </select></OptionField>
          {source === 'saved' && <OptionField label={t('团队库')}><select value={teamId} onChange={event => { setTeamId(event.target.value); setRecommendation(undefined) }}>
            <option value="" disabled>{t('选择团队')}</option>
            {savedTeams.map(team => <option key={team.id} value={team.id}>{team.name}{team.version && ' · v' + team.version}</option>)}
          </select></OptionField>}
          {source === 'scene' && selectedTeam && <p className="conversation-team-name"><IconUserGroup/>{selectedTeam.name} · {selectedIds?.length}{en ? ' members' : ' 位成员'}</p>}
          {source === 'custom' && <fieldset className="conversation-members"><legend>{en ? agentIds.length + ' selected' : '已选 ' + agentIds.length + ' 位成员'}</legend>
            {sceneAgents.map(agent => <label className="conversation-checkbox" key={agent.id}>
              <input type="checkbox" checked={agentIds.includes(agent.id)} onChange={event => {
                setAgentIds(event.target.checked ? [...agentIds, agent.id] : agentIds.filter(id => id !== agent.id))
                setRecommendation(undefined)
              }}/><span>{agent.name}<small>{isSpecialist(agent) ? t('业务专家') : t('研发成员')}</small></span>
            </label>)}
          </fieldset>}
          {teamIssue && <p className="conversation-warning">{source === 'recommended' ? t('发送需求后，点击「推荐团队」获取成员名单。') : teamIssue}</p>}
          {!!selectedIds?.length && <RoleModelSelector roles={selectedIds} agents={sceneAgents}
            state={strategy} disabled={busy}/>}
          {discussion && <>
            <label className="conversation-checkbox"><input type="checkbox" checked={discuss} onChange={event => {
              setDiscuss(event.target.checked)
              if (!event.target.checked) setMode('human')
            }}/>{t('由两位专家独立提案，架构师评估分歧')}</label>
            {discuss && <>
              {discussion.topic && <p className="conversation-discussion">{discussion.topic}</p>}
              <OptionField label={t('出现分歧时')}><select value={mode} onChange={event => setMode(event.target.value as DecisionMode)}>
                {Object.entries(modes).map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
              </select></OptionField>
            </>}
          </>}
          <label className="conversation-checkbox"><input type="checkbox" checked={previewPrompts}
            onChange={event => setPreviewPrompts(event.target.checked)}/>{t('每次模型调用前预览并确认')}</label>
        </> : sceneError ? <div className="conversation-error" role="alert">{sceneError}
          <button type="button" className="conversation-inline" onClick={retryScene}><IconRefresh/>{t('重试')}</button>
        </div> : <span role="status">{t('正在读取已发布的场景和团队…')}</span>}
      </div>
      <div className="conversation-options-footer"><button className="conversation-primary" type="button" onClick={() => settings.current?.close()}>{t('完成')}</button></div>
    </dialog>
  </section>
}

function OptionField({ label, children }: { label: string; children: ReactNode }) {
  return <label className="conversation-field"><span>{label}</span>{children}</label>
}
