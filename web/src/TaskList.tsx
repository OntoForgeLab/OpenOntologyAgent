import { Input, Select } from '@arco-design/web-react'
import {
  IconApps, IconBranch, IconCompass, IconExperiment, IconFileImage, IconFilter,
  IconHistory, IconLaunch, IconList, IconMessage, IconSearch, IconSortDescending,
} from '@arco-design/web-react/icon'
import type { Run, Scene } from './api'
import { applicationLink } from './applicationBridge'
import { statusNames } from './components'
import { canContinue, lastActive } from './threadHistory'

const sceneMarks = {
  'service-recovery': { Icon: IconFileImage, tone: 'imagery' },
  'supply-impact': { Icon: IconExperiment, tone: 'samples' },
  'shelter-allocation': { Icon: IconCompass, tone: 'records' },
}
const dayFormat = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
const timeFormat = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

export function needsAction(run: Run) {
  return ['paused', 'waiting_decision', 'waiting_confirmation', 'rework_required'].includes(run.status)
    || Boolean(run.pending_model_requests?.length)
}

const filters = [
  { id: 'all', label: '全部', matches: () => true },
  { id: 'pending', label: '待我处理', matches: needsAction },
  { id: 'active', label: '进行中', matches: (run: Run) => ['queued', 'running', 'testing'].includes(run.status) && !needsAction(run) },
  { id: 'completed', label: '已完成', matches: (run: Run) => run.status === 'completed' },
  { id: 'failed', label: '失败', matches: (run: Run) => run.status === 'failed' },
  { id: 'stopped', label: '已停止', matches: (run: Run) => ['stopped', 'cancelled'].includes(run.status) },
] as const

export type TaskFilter = {
  status: typeof filters[number]['id']
  scene: string
  search: string
  order: 'latest' | 'created'
}
export const defaultTaskFilter: TaskFilter = { status: 'all', scene: '', search: '', order: 'latest' }

function TaskRow({ run, scene, timestamp }: { run: Run; scene?: Scene; timestamp: number }) {
  const kind = scene?.delivery?.capability ?? scene?.kind ?? run.scene_id
  const { Icon, tone } = Object.hasOwn(sceneMarks, kind)
    ? sceneMarks[kind as keyof typeof sceneMarks] : { Icon: IconApps, tone: 'general' }
  const date = new Date(timestamp)
  const id = encodeURIComponent(run.id)
  const title = run.iteration || run.requirement
  const hasApp = run.status === 'completed' && run.demo_url
  const action = canContinue(run.status) ? '继续对话' : '进入协作'
  const status = run.pending_model_requests?.length ? '待确认请求' : statusNames[run.status] ?? run.status
  return <li className="task-row">
    <div className="task-identity">
      <a className="task-entry" href={'#tasks/runs/' + id} title={title}>
        <strong>{title}</strong><code>{run.id}</code>
      </a>
      {run.parent_run_id && <a className="task-parent" href={'#workspace/' + encodeURIComponent(run.parent_run_id)}
        title={'查看上一轮对话 ' + run.parent_run_id}><IconBranch aria-hidden="true"/>上一轮</a>}
    </div>
    <span className="task-scene">
      <span className={'task-mark task-mark-' + tone} aria-hidden="true"><Icon/></span>
      <span>{scene?.name ?? run.scene_id}</span>
    </span>
    <span className="task-state" data-tone={needsAction(run) ? 'pending' : run.status}>{status}</span>
    {!timestamp ? <span>—</span> : <time dateTime={date.toISOString()}>
      {dayFormat.format(date)}<small>{timeFormat.format(date)}</small>
    </time>}
    <div className="task-actions">
      <a className="task-chat" href={'#workspace/' + id} aria-label={action + ' ' + run.id}>
        <IconMessage aria-hidden="true"/>{action}
      </a>
      {hasApp ? <a href={applicationLink('run', run.scene_id, run.id)}
        aria-label={'打开应用 ' + run.id}><IconLaunch aria-hidden="true"/>打开应用</a>
        : <a href={'#tasks/runs/' + id + '/replay'} aria-label={'运行回放 ' + run.id}><IconHistory aria-hidden="true"/>运行回放</a>}
    </div>
  </li>
}

export function TaskList({ runs, scenes, filter, onFilter }: {
  runs: Run[]; scenes: Scene[]; filter: TaskFilter; onFilter: (next: TaskFilter) => void
}) {
  const byId = new Map(scenes.map(scene => [scene.id, scene]))
  const sceneIds = [...new Set(runs.map(run => run.scene_id))]
  const query = filter.search.trim().toLowerCase()
  const matching = runs.filter(run => (!filter.scene || filter.scene === run.scene_id)
    && (!query || [run.id, run.parent_run_id, run.scene_id, byId.get(run.scene_id)?.name, run.requirement, run.iteration]
      .some(text => text?.toLowerCase().includes(query))))
  const groups = filters.map(group => ({ ...group, runs: matching.filter(group.matches) }))
  const visible = groups.find(group => group.id === filter.status)!.runs
    .map(run => ({ run, timestamp: filter.order === 'created' ? Date.parse(run.created_at) : lastActive(run) }))
    .sort((a, b) => b.timestamp - a.timestamp)

  return <section className="task-index" aria-label="任务记录">
    <div className="task-index-toolbar">
      <div className="task-status-filter" role="group" aria-label="筛选任务状态">
        {groups.filter(group => group.id !== 'stopped' || group.id === filter.status || runs.some(group.matches))
          .map(group => <button type="button" key={group.id} aria-pressed={filter.status === group.id}
          onClick={() => onFilter({ ...filter, status: group.id })}>{group.label}<span>{group.runs.length}</span></button>)}
      </div>
      <div className="task-controls">
        <Input aria-label="搜索任务" placeholder="搜索需求、场景或任务编号" prefix={<IconSearch/>}
          value={filter.search} onChange={search => onFilter({ ...filter, search })} allowClear/>
        <Select aria-label="筛选业务场景" prefix={<IconFilter/>} value={filter.scene}
          onChange={scene => onFilter({ ...filter, scene })}
          triggerProps={{ autoAlignPopupWidth: false }} options={[{ value: '', label: '全部场景' },
            ...sceneIds.map(id => ({ value: id, label: byId.get(id)?.name ?? id }))]}/>
        <Select aria-label="任务排序" prefix={<IconSortDescending/>} value={filter.order}
          onChange={order => onFilter({ ...filter, order })}
          options={[{ value: 'latest', label: '最近更新' }, { value: 'created', label: '最近创建' }]}/>
      </div>
    </div>
    <span className="task-count" aria-live="polite">{visible.length} 项任务</span>
    {visible.length ? <>
      <div className="task-row task-columns" aria-hidden="true">
        <span>需求 / 任务编号</span><span>业务场景</span><span>状态</span>
        <span>{filter.order === 'created' ? '创建时间' : '更新时间'}</span><span>操作</span>
      </div>
      <ul>{visible.map(({ run, timestamp }) =>
        <TaskRow key={run.id} run={run} scene={byId.get(run.scene_id)} timestamp={timestamp}/>)}</ul>
    </> : <div className="task-list-empty">
      {runs.length ? <>
        <IconSearch aria-hidden="true"/><strong>没有匹配的任务</strong>
        <button type="button" onClick={() => onFilter(defaultTaskFilter)}>清除筛选</button>
      </> : <>
        <IconList aria-hidden="true"/><strong>暂无任务</strong>
        <span>新建任务后，可以在这里查看进度或继续对话。</span>
      </>}
    </div>}
  </section>
}
