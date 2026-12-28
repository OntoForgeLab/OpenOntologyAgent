import { Fragment, lazy, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Button, Spin, Tag } from '@arco-design/web-react'
import {
  IconArrowRight, IconDashboard, IconDown, IconHistory, IconMenu, IconMenuFold, IconMenuUnfold, IconMessage, IconPlayArrow, IconPlus, IconPoweroff, IconSearch, IconShareAlt, IconUserGroup,
} from '@arco-design/web-react/icon'
import { api, errorText, type Agent, type FunctionRef, type Run, type Scene, type Team } from './api'
import { isAuthenticated, logout, setReturnTo } from './auth'
import { Empty, ErrorBanner, Panel, statusNames, StatusTag } from './components'
import { OverviewArchitecture } from './OverviewArchitecture'
import { LazySection } from './LazySection'
import type { TemplateSection } from './DomainTemplateDetail'
import { agentSummary, isSpecialist, outputNames } from './teamConfig'
import { Conversation } from './Conversation'
import { Portal } from './Portal'
import { Login } from './Login'
import { CollaborationThread } from './CollaborationThread'
import { recentThreads } from './threadHistory'
import { WorkspaceSearch } from './WorkspaceSearch'
import { LanguageSwitch, useLanguage } from './Language'
import type { Message } from './locale'
import './workbenchShell.css'
import './workspaceNavigation.css'

const Ontology = lazy(async () => ({default: (await import('./Ontology')).Ontology}))
const BusinessFunctions = lazy(() => import('./BusinessFunctions'))
const Runs = lazy(async () => ({default: (await import('./Runs')).Runs}))
const Teams = lazy(async () => ({default: (await import('./Teams')).Teams}))
const Models = lazy(async () => ({default: (await import('./Models')).Models}))

const overviewSections = [
  { id: 'scenes', label: '业务场景' },
  { id: 'agents', label: '角色管理' },
  { id: 'runs', label: '研发任务' },
] as const
type Section = typeof overviewSections[number]['id']
type Availability = Record<Section, boolean>

type Page = 'workspace' | 'overview' | 'ontology/models' | 'ontology/scenes' | 'ontology/functions' | 'agents/directory' | 'agents/teams' | 'agents/models' | 'tasks/runs'
type RunTab = 'detail' | 'replay'
const navigation: { label: Message; icon: ReactNode; pages: { id: Page; label: Message }[] }[] = [
  { label: '协作对话', icon: <IconMessage/>, pages: [{ id: 'workspace', label: '协作对话' }] },
  { label: '总览', icon: <IconDashboard/>, pages: [{ id: 'overview', label: '总览' }] },
  { label: '本体', icon: <IconShareAlt/>, pages: [
    { id: 'ontology/models', label: '领域模型' }, { id: 'ontology/scenes', label: '业务场景' }, { id: 'ontology/functions', label: '业务函数' },
  ] },
  { label: '智能体', icon: <IconUserGroup/>, pages: [
    { id: 'agents/directory', label: '角色管理' }, { id: 'agents/teams', label: '团队管理' }, { id: 'agents/models', label: '大模型管理' },
  ] },
  { label: '任务中心', icon: <IconPlayArrow/>, pages: [
    { id: 'tasks/runs', label: '任务列表' },
  ] },
]

type Route = {
  page: Page; agentId?: string; agentForm?: 'create' | 'edit'; runId?: string; runTab?: RunTab
  templateId?: string; templateSection?: TemplateSection; sceneData?: boolean; sceneId?: string
  functionCode?: string; functionRevision?: string; createFunction?: boolean; bind?: FunctionRef
}

function routeFromLocation(): Route {
  const [path, query] = window.location.hash.slice(1).split('?')
  const session = /^workspace(?:\/([a-zA-Z0-9_-]+))?$/.exec(path)
  if (session) {
    const params = new URLSearchParams(query)
    const legacy = params.get('run') ?? ''
    return { page: 'workspace', runId: session[1] || (/^[a-zA-Z0-9_-]+$/.test(legacy) ? legacy : undefined), sceneId: params.get('scene') ?? undefined }
  }
  if (path === 'tasks/replay') return { page: 'tasks/runs', runTab: 'replay' }
  const run = /^tasks\/runs\/([a-zA-Z0-9_-]+)(\/replay|\/report)?$/.exec(path)
  if (run) return { page: 'tasks/runs', runId: run[1], runTab: run[2] === '/replay' ? 'replay' : 'detail' }
  if (path === 'ontology/data') return { page: 'ontology/scenes', sceneData: true }
  const scene = /^ontology\/scenes\/([a-zA-Z0-9_-]+)(?:\/bind\/([a-zA-Z0-9_.-]+)\/([a-f0-9]+))?$/.exec(path)
  if (scene) return {page:'ontology/scenes',sceneId:scene[1],bind:scene[2] ? {code:scene[2],revision:scene[3]} : undefined}
  const create = /^ontology\/create-function(?:\/([a-zA-Z0-9_-]+))?$/.exec(path)
  if (create) return {page:'ontology/functions', createFunction:true, sceneId:create[1]}
  const fn = /^ontology\/functions\/([a-zA-Z0-9_.-]+)(?:\/([a-f0-9]+))?$/.exec(path)
  if (fn) return {page:'ontology/functions', functionCode:fn[1], functionRevision:fn[2]}
  const template = /^ontology\/(?:models|templates)\/([a-zA-Z0-9][a-zA-Z0-9_-]*)(?:\/(objects|links|metrics|rules))?$/.exec(path)
  if (template) return { page: 'ontology/models', templateId: template[1], templateSection: (template[2] === 'metrics' || template[2] === 'rules' ? template[2] : 'graph') as TemplateSection }
  if (path === 'agents/create') return { page: 'agents/directory', agentForm: 'create' }
  const match = /^agents\/directory\/([a-z][a-z0-9-]{1,63})(\/edit)?$/.exec(path)
  if (match) return { page: 'agents/directory', agentId: match[1], agentForm: match[2] ? 'edit' : undefined }
  return { page: navigation.flatMap(group => group.pages).find(item => item.id === path)?.id ?? 'overview' }
}

function requestErrors(results: PromiseSettledResult<unknown>[]) {
  return results.flatMap(result => result.status === 'rejected' ? [errorText(result.reason)] : [])
}

export default function App() {
  const {t} = useLanguage()
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const update = () => setHash(window.location.hash)
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  const portal = !hash || hash === '#portal' || hash.startsWith('#portal-')
  const login = hash === '#login' || hash.startsWith('#login?')
  // 未登录访问任一工作台路由（含 #workspace、#tasks/*、#ontology/*、#agents/*）时先做门控。
  const needsLogin = !portal && !login && !isAuthenticated()
  useEffect(() => {
    const title = t(portal ? '本体驱动的多 Agent 研发平台' : login || needsLogin ? '登录' : '研发工作台')
    document.title = 'OpenOntologyAgent · ' + title
  }, [portal, login, needsLogin, t])
  useEffect(() => {
    if (portal) {
      const section = hash.startsWith('#portal-') && document.getElementById(hash.slice(1))
      if (section) section.scrollIntoView()
      else if (hash === '#portal' || !hash) window.scrollTo(0, 0)
    }
  }, [hash, portal])
  useEffect(() => {
    if (!needsLogin) return
    setReturnTo(hash)
    window.location.hash = '#login'
  }, [needsLogin, hash])
  if (portal) return <Portal/>
  if (login || needsLogin) return <Login/>
  return <Workbench/>
}

function Workbench() {
  const {t, en} = useLanguage()
  const [route, setRoute] = useState<Route>(routeFromLocation)
  const { page } = route
  const [scenes, setScenes] = useState<Scene[]>([])
  const [runs, setRuns] = useState<Run[]>([])
  const [agents, setAgents] = useState<Agent[]>([])
  const [teams, setTeams] = useState<Team[]>([])
  const [selectedSceneId, setSelectedSceneId] = useState('')
  const [creatingTask, setCreatingTask] = useState(false)
  const selectedId = route.runId ?? ''
  useEffect(() => { setCreatingTask(false) }, [page, selectedId])
  const [detail, setDetail] = useState<{ id: string; run?: Run; error?: string }>()
  const [showNav, setShowNav] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  const sidebar = useRef<HTMLElement>(null)
  const [searchOpen, setSearchOpen] = useState(false)
  const [sidebarHidden, setSidebarHidden] = useState(() => {
    try { return window.localStorage.getItem('openontologyagent.sidebar.hidden') === 'true' }
    catch { return false }
  })
  const [draftSequence, setDraftSequence] = useState(0)
  const [catalogErrors, setCatalogErrors] = useState<string[]>([])
  const [runErrors, setRunErrors] = useState<string[]>([])
  const [initialLoading, setInitialLoading] = useState(true)
  const [availability, setAvailability] = useState<Availability>({ scenes: false, agents: false, runs: false })

  const refreshCatalog = useCallback(async () => {
    const results = await Promise.allSettled([api.scenes(), api.agents(), api.teams()])
    const [sceneResult, agentResult, teamResult] = results
    setAvailability(current => ({
      ...current, scenes: sceneResult.status === 'fulfilled', agents: agentResult.status === 'fulfilled',
    }))
    if (sceneResult.status === 'fulfilled') setScenes(sceneResult.value)
    if (agentResult.status === 'fulfilled') setAgents(agentResult.value)
    if (teamResult.status === 'fulfilled') setTeams(teamResult.value)
    setCatalogErrors(requestErrors(results))
  }, [])

  const loadRuns = useCallback(async (signal?: AbortSignal) => {
    try {
      const list = await api.runs(signal)
      if (!signal?.aborted) {
        setRuns(list)
        setAvailability(current => ({ ...current, runs: true }))
        setRunErrors([])
      }
    } catch (error) {
      if (!signal?.aborted) {
        setAvailability(current => ({ ...current, runs: false }))
        setRunErrors([errorText(error)])
      }
    }
  }, [])

  const refreshRun = useCallback(async (signal?: AbortSignal) => {
    const updateDetail = async () => {
      if (page !== 'tasks/runs' || !selectedId) return
      try {
        const run = await api.run(selectedId, signal)
        if (!signal?.aborted) setDetail({ id: selectedId, run })
      } catch (error) {
        if (!signal?.aborted) setDetail(previous => ({
          id: selectedId, run: previous?.id === selectedId ? previous.run : undefined, error: errorText(error),
        }))
      }
    }
    await Promise.all([loadRuns(signal), updateDetail()])
  }, [loadRuns, selectedId, page])

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([refreshCatalog(), loadRuns(controller.signal)]).finally(() => {
      if (!controller.signal.aborted) setInitialLoading(false)
    })
    return () => controller.abort()
  }, [refreshCatalog, loadRuns])

  useEffect(() => {
    if (initialLoading || (page !== 'tasks/runs' && page !== 'workspace')) return
    const controller = new AbortController()
    let timer: number
    const poll = async () => {
      if (!document.hidden) await refreshRun(controller.signal)
      if (!controller.signal.aborted) timer = window.setTimeout(poll, page === 'workspace' ? 8000 : 3000)
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [page, refreshRun, initialLoading])

  useEffect(() => {
    if (page !== 'tasks/runs' || selectedId || route.runTab !== 'replay' || !availability.runs) return
    const path = runs.length ? 'tasks/runs/' + runs[0].id + '/replay' : 'tasks/runs'
    window.history.replaceState(null, '', '#' + path)
    setRoute(routeFromLocation())
  }, [page, selectedId, route.runTab, availability.runs, runs])

  useEffect(() => {
    const navigate = () => {
      const next = routeFromLocation()
      setRoute(next)
      setShowNav(false)
      setSearchOpen(false)
      if (page !== 'ontology/models' || next.page !== page) window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', navigate)
    return () => window.removeEventListener('hashchange', navigate)
  }, [page])

  useEffect(() => {
    if (!showNav) return
    const links = () => Array.from(sidebar.current?.querySelectorAll<HTMLElement>('a[href],button') ?? [])
    links()[0]?.focus()
    const mobile = window.matchMedia('(max-width: 850px)')
    const onResize = () => { if (!mobile.matches) setShowNav(false) }
    const handleKey = (event: KeyboardEvent) => {
      if (document.querySelector('.swarm-search-dialog[open]')) return
      if (event.key === 'Escape') { event.preventDefault(); setShowNav(false); return }
      if (event.key !== 'Tab') return
      const elements = links()
      const first = elements[0], last = elements[elements.length - 1]
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
    }
    mobile.addEventListener('change', onResize)
    window.addEventListener('keydown', handleKey)
    return () => {
      mobile.removeEventListener('change', onResize)
      window.removeEventListener('keydown', handleKey)
      if (mobile.matches) menuButton.current?.focus({ preventScroll: true })
    }
  }, [showNav])

  useEffect(() => {
    const openSearch = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen(current => !current)
      }
    }
    window.addEventListener('keydown', openSearch)
    return () => window.removeEventListener('keydown', openSearch)
  }, [])

  const toggleSidebar = () => {
    const hidden = !sidebarHidden
    setSidebarHidden(hidden)
    try { window.localStorage.setItem('openontologyagent.sidebar.hidden', String(hidden)) } catch { /* Per-tab preference still works. */ }
  }

  const go = (next: Page | 'ontology/data' | `tasks/runs/${string}` | `workspace/${string}`) => {
    if (window.location.hash !== '#' + next) window.history.pushState(null, '', '#' + next)
    setRoute(routeFromLocation())
    setShowNav(false)
    window.scrollTo(0, 0)
  }
  const newRun = () => {
    setDraftSequence(value => value + 1)
    go('workspace')
  }
  const openRun = (id: string, tab: RunTab = 'detail') => go(`tasks/runs/${id}${tab === 'replay' ? '/replay' : ''}`)
  const openOntology = (next: 'ontology/scenes' | 'ontology/data', id?: string) => {
    if (id) setSelectedSceneId(id)
    go(next)
  }
  const selectScene = (id: string) => {
    setSelectedSceneId(id)
    if (page === 'ontology/scenes' && !route.sceneData && route.sceneId !== id) {
      window.history.pushState(null, '', '#ontology/scenes/' + encodeURIComponent(id))
      setRoute(routeFromLocation())
    }
  }
  const finishBinding = () => {
    if (!route.bind || !route.sceneId) return
    window.history.replaceState(null, '', '#ontology/scenes/' + encodeURIComponent(route.sceneId))
    setRoute(routeFromLocation())
  }
  const recent = recentThreads(runs, page === 'workspace' ? selectedId : '')
  const activeGroup = navigation.find(group => group.pages.some(item => item.id === page))!
  const crumb = activeGroup.pages.find(item => item.id === page)!.label
  const errors = [...new Set([...catalogErrors, ...runErrors])].join('。')

  return <div className={`workbench swarm-shell ${page === 'workspace' ? 'swarm-conversation-shell' : ''}${sidebarHidden ? ' swarm-sidebar-hidden' : ''}`}>
    {showNav && <button type="button" className="swarm-nav-backdrop" aria-label={t('关闭导航')} onClick={() => setShowNav(false)}/>}
    <aside ref={sidebar} className={`sidebar swarm-sidebar ${showNav ? 'swarm-sidebar-open' : ''}`} id="workbench-nav">
      <a className="brand swarm-brand" href="#portal" aria-label={t('OpenOntologyAgent 门户')}>
        <span className="swarm-mark" aria-hidden="true">
          <svg viewBox="0 0 36 36" fill="currentColor">
            <path d="M18 1 32 9 23 14 9 6zM3 10l14 8v16L3 26zM20 18l13-7v15l-13 8z"/>
            <path fill="#fff" d="M9 19l5 3v5l-5-3zM23 22l5-3v5l-5 3z"/>
          </svg></span><div><strong>OpenOntologyAgent</strong><span>{t('研发工作台')}</span></div>
      </a>
      <a className="swarm-new" href="#workspace" onClick={event => { event.preventDefault(); newRun() }}><IconPlus/>{t('新建协作')}</a>
      <button type="button" className="swarm-search-trigger" onClick={() => setSearchOpen(true)} aria-haspopup="dialog">
        <IconSearch aria-hidden="true"/><span>{t('快速跳转')}</span><kbd>{navigator.platform.includes('Mac') ? '⌘ K' : 'Ctrl K'}</kbd>
      </button>
      <div className="swarm-side-scroll">
      <nav aria-label={t('工作台导航')}>{navigation.map(group => {
        const active = activeGroup === group
        const hasChildren = group.pages.length > 1
        return <Fragment key={group.label}>
          <a href={'#' + (active ? page : group.pages[0].id)} className={'nav-primary' + (active ? ' active' : '')}
            aria-current={active && !hasChildren ? 'page' : undefined}>
            {group.icon}<span>{t(group.label)}</span>{hasChildren && <IconDown className={'nav-chevron' + (active ? ' open' : '')}/>}
          </a>
          {active && hasChildren && <div className="nav-secondary" role="group" aria-label={t(group.label) + t('二级导航')}>
            {group.pages.map(item => <a key={item.id} href={'#' + item.id} aria-current={page === item.id ? 'page' : undefined}>
              {t(item.label)}
            </a>)}
          </div>}
        </Fragment>
      })}</nav>
      <section className="swarm-recents" aria-label={t('最近协作')}>
        <div className="swarm-side-label">{t('最近协作')}<a href="#tasks/runs">{t('查看全部')}</a></div>
        {recent.length ? recent.map(({run, title, count, active}) => {
          const scene = scenes.find(scene => scene.id === run.scene_id)?.name || run.scene_id
          return <a key={run.id} href={'#workspace/' + run.id} title={title} aria-current={active ? 'page' : undefined}>
            <strong>{title}</strong>
            <small><i data-status={run.status}/>{statusNames[run.status] ? t(statusNames[run.status]) : run.status}<span>{scene}</span>{count > 1 && <b>{count}{en ? ' rounds' : ' 轮'}</b>}</small>
          </a>
        }) : <p>{availability.runs ? t('暂时没有协作记录') : t('协作记录待载入')}</p>}
      </section>
      </div>
      <a className="swarm-portal-link" href="#portal">{t('返回产品门户')} <IconArrowRight/></a>
    </aside>
    <main className={page === 'tasks/runs' ? 'main task-main' : 'main'}>
      <header className="topbar swarm-topbar">
        <button type="button" ref={menuButton} className="swarm-menu" aria-label={showNav ? t('关闭导航') : t('打开导航')} aria-expanded={showNav} aria-controls="workbench-nav" onClick={() => setShowNav(value => !value)}><IconMenu/></button>
        <button type="button" className="swarm-sidebar-toggle" onClick={toggleSidebar} aria-controls="workbench-nav"
          aria-expanded={!sidebarHidden} aria-label={sidebarHidden ? t('展开侧栏') : t('收起侧栏')} title={sidebarHidden ? t('展开侧栏') : t('收起侧栏')}>
          {sidebarHidden ? <IconMenuUnfold/> : <IconMenuFold/>}
        </button>
        <div className="swarm-crumb"><span>{t('研发工作台')}</span><span aria-hidden="true">/</span><strong>{t(page === 'workspace' && selectedId ? '协作对话详情' : crumb)}</strong></div>
        <button type="button" className="swarm-compact-search" aria-label={t('搜索工作台')} title={t('快速跳转')}
          aria-haspopup="dialog" onClick={() => setSearchOpen(true)}><IconSearch/></button>
        {page === 'workspace' && <a href="#tasks/runs" className="swarm-header-link"><IconHistory/>{t('任务列表')}</a>}
        <LanguageSwitch/>
        <button type="button" className="swarm-logout" aria-label={t('退出登录')} title={t('退出登录')}
          onClick={() => { logout(); window.location.hash = '#login' }}>
          <IconPoweroff/><span>{t('退出登录')}</span>
        </button>
      </header>
      {errors && <div className="page-notice">
        <ErrorBanner action={<Button size="mini" onClick={() => { void refreshCatalog(); void refreshRun() }}>{t('重试')}</Button>}>
          {errors}
        </ErrorBanner>
      </div>}
      {initialLoading ? <div className="loading"><Spin/> {t('正在读取场景和运行记录')}</div> : <LazySection key={activeGroup.label}>
        {page === 'overview' && <Overview scenes={scenes} runs={runs} agents={agents} teams={teams} onOpen={openRun} onStart={newRun}
          availability={availability} onTeam={() => go('agents/teams')} onDirectory={() => go('agents/directory')}
          onData={id => openOntology('ontology/data', id)} onConfigure={id => openOntology('ontology/scenes', id)}/>}
        {(page === 'ontology/models' || page === 'ontology/scenes') &&
          <Ontology view={page === 'ontology/models' ? 'models' : route.sceneData ? 'data' : 'scenes'} scenes={scenes} teams={teams} agents={agents} runs={runs}
            templateId={route.templateId} templateSection={route.templateSection} bind={route.bind} finishBinding={finishBinding}
            selectedId={route.sceneId ?? selectedSceneId} available={availability.scenes} onSelect={selectScene} onSave={refreshCatalog}
            onConfigure={id => openOntology('ontology/scenes', id)}/>}
        {page === 'ontology/functions' && <BusinessFunctions scenes={scenes} runs={runs} onChange={refreshCatalog}
          code={route.functionCode} revision={route.functionRevision} create={route.createFunction} sceneId={route.sceneId}/>}
        {(page === 'agents/directory' || page === 'agents/teams') && <Teams view={page === 'agents/directory' ? 'directory' : 'teams'}
          agentId={route.agentId} agentForm={route.agentForm} catalogAvailable={availability.agents}
          onAgentSaved={saved => setAgents(current => current.some(item => item.id === saved.id)
            ? current.map(item => item.id === saved.id ? saved : item) : [...current, saved])}
          agents={agents} teams={teams} scenes={scenes} onSave={refreshCatalog} onView={view => go(view === 'directory' ? 'agents/directory' : 'agents/teams')}/>}
        {page === 'agents/models' && <Models agents={agents} scenes={scenes}/>}
        {page === 'workspace' && (selectedId
          ? <CollaborationThread key={selectedId} runId={selectedId} runs={runs} scenes={scenes} onChange={loadRuns}/>
          : <Conversation key={`${route.sceneId ?? 'new'}:${draftSequence}`} initialSceneId={route.sceneId} scenes={scenes} teams={teams} agents={agents}
            onCreated={id => {
              void loadRuns()
              go(`workspace/${id}`)
            }}/>)}
        {page === 'tasks/runs' && <Runs scenes={scenes} teams={teams} agents={agents} runs={runs} selectedId={selectedId}
          selected={detail?.id === selectedId ? detail.run : undefined} detailError={detail?.id === selectedId ? detail.error ?? '' : ''}
          tab={route.runTab ?? 'detail'} onTab={tab => openRun(selectedId, tab)} onBack={() => go('tasks/runs')}
          creating={creatingTask} onCreating={setCreatingTask} onCreate={openRun} refresh={() => refreshRun()}/>}
      </LazySection>}
    </main>
    {searchOpen && <WorkspaceSearch pages={navigation.flatMap(group => group.pages.map(item => ({ ...item, label: t(item.label) })))} scenes={scenes} runs={runs}
      onClose={() => setSearchOpen(false)} onSelect={href => {
        setSearchOpen(false)
        setShowNav(false)
        window.location.hash = href
      }}/>}
  </div>
}

function Overview({ scenes, agents, teams, runs, availability, onOpen, onStart, onConfigure, onData, onDirectory, onTeam }: {
  scenes: Scene[]; agents: Agent[]; teams: Team[]; runs: Run[]; onOpen: (id: string, tab?: RunTab) => void; onStart: () => void;
  availability: Availability; onConfigure: (id?: string) => void; onData: (id: string) => void; onDirectory: () => void; onTeam: () => void
}) {
  const [section, setSection] = useState<Section>('scenes')
  const {t, en, locale} = useLanguage()
  const counts = { scenes: scenes.length, agents: agents.length, runs: runs.length }
  return <div className="page overview">
    <OverviewArchitecture scenes={scenes} agents={agents} runs={runs} onStart={onStart}
      onTeam={onTeam} onData={onData} onReplay={id => onOpen(id, 'replay')}/>
    <div className="stat-grid" role="tablist" aria-label={t('工作台资源')}>
      {overviewSections.map(({ id, label }, index) => <button type="button" role="tab" key={id} id={`overview-tab-${id}`}
        aria-selected={section === id} aria-controls="overview-content" tabIndex={section === id ? 0 : -1}
        onClick={() => setSection(id)} onKeyDown={event => {
          const size = overviewSections.length
          const next = { ArrowLeft: (index + size - 1) % size, ArrowRight: (index + 1) % size, Home: 0, End: size - 1 }[event.key]
          if (next === undefined) return
          event.preventDefault()
          const nextId = overviewSections[next].id
          setSection(nextId)
          document.getElementById(`overview-tab-${nextId}`)?.focus()
        }}>
        <span>{t(label)}</span><b aria-label={availability[id] ? undefined : t('数据暂不可用')}>{availability[id] ? counts[id] : '—'}</b>
      </button>)}
    </div>
    <div role="tabpanel" id="overview-content" aria-labelledby={`overview-tab-${section}`} tabIndex={0}>
    {!availability[section] ? <Panel><Empty>{t(overviewSections.find(item => item.id === section)!.label)}{en ? ' unavailable. Try again.' : '暂时无法加载，请重试。'}</Empty></Panel> : <>
    {section === 'scenes' && <Panel title={t('业务场景')} extra={<Button type="text" onClick={() => onConfigure()}>{t('管理场景')} <IconArrowRight/></Button>}>
      {scenes.length ? <div className="scene-grid">
        {scenes.map(scene => {
          const team = teams.find(item => item.id === scene.published_team_id)
          const experts = agents.filter(agent => team?.agent_ids.includes(agent.id) && agent.outputs?.includes('DomainContract'))
          return <article key={scene.id} className="scene-card">
            <div className="scene-type"><StatusTag status={scene.revision ? 'published' : 'draft'}/>
              {experts.map(expert => <Tag key={expert.id} title={team?.name}>{expert.name}</Tag>)}
            </div>
            <h3>{scene.name}</h3>
            <p>{scene.summary || t('暂无场景说明')}</p>
            <Button type="text" onClick={() => onConfigure(scene.id)}>{t('查看场景')} <IconArrowRight/></Button>
          </article>
        })}
      </div> : <Empty>{t('暂无业务场景')}</Empty>}
    </Panel>}
    {section === 'agents' && <Panel title={t('角色管理')} extra={<Button type="text" onClick={onDirectory}>{t('管理角色')} <IconArrowRight/></Button>}>
      {agents.length ? <div className="scene-grid">{agents.map(agent => <article className="scene-card" key={agent.id}>
        <div className="scene-type"><Tag>{agent.preset ? t('内置') : t('自建')} · {isSpecialist(agent) ? t('业务专家') : t('研发成员')}</Tag></div>
        <h3>{agent.name}</h3><p>{agentSummary(agent)}</p>
        <div className="chip-row">{agent.outputs?.map(output => <Tag key={output}>{en ? output : outputNames[output] ?? output}</Tag>)}</div>
      </article>)}</div> : <Empty>{t('暂无 Agent')}</Empty>}
    </Panel>}
    {section === 'runs' && <Panel title={t('研发任务')}>
      {runs.length ? <div className="recent-list">{runs.map(run => <button key={run.id} onClick={() => onOpen(run.id)}>
        <IconPlayArrow/><span><b>{scenes.find(scene => scene.id === run.scene_id)?.name ?? run.scene_id}</b>
          <span className="task-excerpt">{run.requirement}</span>
          <small>{new Date(run.created_at).toLocaleString(locale)}</small></span>
        <StatusTag status={run.status}/>
      </button>)}</div> : <Empty>{t('暂无研发任务')}</Empty>}
    </Panel>}
    </>}
    </div>
  </div>
}
