import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { IconCheck, IconClose, IconExpand, IconFile, IconRight, IconShareAlt, IconShrink } from '@arco-design/web-react/icon'
import type { Artifact, Run } from './api'
import { Fields, publicUrl, Raw, StatusTag } from './components'
import { OntologyDag } from './OntologyDag'
import { taskLabel } from './threadMessages'
import { roleModel, policyName } from './roleModels'

function taskArtifact(run: Run, taskId: string) {
  const state = run.task_states?.find(item => item.task_id === taskId)
  if (state?.status !== 'completed') return
  const ref = state.artifact_ref
  if (ref && typeof ref === 'object') {
    return run.artifacts?.find(a => a.artifact_id === ref.artifact_id && a.version === ref.version)
  }
  // Older runs may only identify the task. Artifacts arrive in creation order.
  return run.artifacts?.filter(a => a.artifact_id === taskId).at(-1)
}

function SourceList({ sources }: { sources: unknown[] }) {
  return <ol className="inspect-sources">{sources.map((item, index) => {
    const source: Record<string, unknown> = item && typeof item === 'object' ? item as Record<string, unknown> : {}
    const fields = source.properties && typeof source.properties === 'object'
      ? source.properties as Record<string, unknown> : source
    const url = typeof fields.url === 'string' ? publicUrl(fields.url) : undefined
    const title = String(source.name || source.title || source.id || (typeof item === 'string' ? item : '来源 ' + (index + 1)))
    const byline = [fields.publisher, fields.date].filter(Boolean).join(' · ')
    return <li key={index}>
      <strong>{title}</strong>
      {url && <a href={url} target="_blank" rel="noreferrer" aria-label={'查看原文 · ' + title}>查看原文 ↗</a>}
      {byline && <small>{byline}</small>}
      {typeof fields.detail === 'string' && <p>{fields.detail}</p>}
    </li>
  })}</ol>
}

function TaskOutput({ artifact }: { artifact: Artifact }) {
  const content = artifact.content ?? {}
  const { sources } = content
  return <div className="inspect-output" role="region" aria-label="任务产物" tabIndex={0}>
    {artifact.artifact_id === 'sources' && Array.isArray(sources) && sources.length > 0
      ? <SourceList sources={sources}/>
      : <Fields values={content} labels={{
          request: '原始需求', scope: '范围', deliverables: '交付内容', target: '目标', type: '类型',
          models: '本体模型', examples: '样例', links: '关系', related: '关联对象',
          checked_ids: '已核验对象', queried_counts: '查询数量', metric_id: '指标编号',
          group_object_id: '分组对象', verified_result: '核验结果', requires_decision: '需要裁决', shortage: '缺口',
          risk: '风险', objective: '目标', assignment_ref: '分配依据', preferred: '推荐方案',
          conflict: '存在分歧', changes: '方案差异', goal: '目标', design: '设计方案',
          field_map: '字段映射', decision: '裁决', verified_context: '核验依据', charts: '图表',
          query: '检索条件', sources: '公开来源', properties: '属性', source_files: '源码',
          files: '文件', implementation: '实现方式', entry: '入口', source_revision: '源码版本',
          platform_components: '平台组件', cdn: '外部资源', ok: '验收通过', scene: '场景',
          capability: '业务能力', objects_checked: '已核验对象数', record_browser: '原始记录验收',
          browser: '浏览器', app_views: '新增页签',
        }}/>}
    <Raw value={artifact}/>
  </div>
}

export function TaskDependencyPanel({ run, activeNode, focusTask, focusTick, mobile, close, demoUrl }: {
  run: Run; activeNode?: string; focusTask?: string; focusTick: number; mobile: boolean; close: () => void; demoUrl?: string
}) {
  const tasks = run.plan?.tasks ?? []
  const states = new Map(run.task_states?.map(state => {
    const active = ['running', 'working', 'testing'].includes(state.status)
    return [state.task_id, active ? (run.status === 'paused' ? 'paused' : 'running') : state.status]
  }))
  const names = new Map(run.team_snapshot?.agents.map(agent => [agent.id, agent.name]))
  const status = (id: string) => id === activeNode ? 'running' : states.get(id) ?? 'queued'
  const [selectedId, setSelectedId] = useState<string>()
  const [detail, setDetail] = useState<'info' | 'output' | 'expanded'>('info')
  const [tab, setTab] = useState('执行进度')
  const [width, setWidth] = useState(() => {
    try { return Math.min(720, Math.max(320, Number(localStorage.getItem('openontologyagent.taskPanel.width')) || 350)) }
    catch { return 350 }
  })
  const dialog = useRef<HTMLDialogElement>(null)
  const drag = useRef<{x:number; width:number}>()
  const running = tasks.filter(task => status(task.task_id) === 'running')
  const selected = tasks.find(task => task.task_id === (selectedId ?? activeNode))
    ?? tasks.find(task => status(task.task_id) === 'failed') ?? running[0] ?? tasks[0]
  const completed = tasks.filter(task => states.get(task.task_id) === 'completed').length
  const artifacts = run.artifacts ?? []
  const output = selected && selected.task_id !== activeNode ? taskArtifact(run, selected.task_id) : undefined
  const showOutput = output && detail !== 'info'
  const expanded = showOutput && detail === 'expanded'
  const taskName = (id: string) => taskLabel(tasks.find(t => t.task_id === id), id)

  function selectTask(id: string) {
    setSelectedId(id)
    setDetail('output')
    setTab('依赖图')
  }

  useEffect(() => {
    const node = dialog.current
    if (mobile) node?.showModal()
    return () => node?.close()
  }, [mobile])
  useEffect(() => {
    try { localStorage.setItem('openontologyagent.taskPanel.width', String(width)) } catch { /* Session only */ }
  }, [width])
  useEffect(() => {
    if (focusTask) selectTask(focusTask)
  }, [focusTask, focusTick])
  function startResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x: event.clientX, width: event.currentTarget.nextElementSibling?.clientWidth ?? width }
  }

  const content = <>
    <header className="inspect-header">
      <div role="group" aria-label="查看任务信息">
        {['执行进度','依赖图','产物'].map(label => <button type="button" key={label} aria-pressed={tab === label} onClick={() => setTab(label)}>{label}</button>)}
      </div>
      <button type="button" aria-label="收起协作面板" title="收起" onClick={close}><IconClose/></button>
    </header>
    <div className={tab === '依赖图' ? 'inspect-scroll inspect-dependencies' : 'inspect-scroll'} key={tab}
      data-expanded={tab === '依赖图' && !!expanded}>
      {tab === '执行进度' ? <>
        <div className="inspect-progress">
          <div><strong>{run.team_snapshot?.name || '协作团队'}</strong><span>{completed} / {tasks.length} 已完成</span></div>
          <progress aria-label="任务完成进度" max={tasks.length || 1} value={completed}/>
          {running.length > 1 && <small className="inspect-parallel">{running.length} 项任务并行执行中</small>}
        </div>
        {!tasks.length && <p className="inspect-empty">尚未生成执行计划</p>}
        <ol className="inspect-plan">
          {tasks.map((task, index) => <li key={task.task_id} data-state={status(task.task_id)}>
            <button type="button" onClick={() => selectTask(task.task_id)}>
              <i>{status(task.task_id) === 'completed' ? <IconCheck/> : status(task.task_id) === 'failed' ? '!' : index + 1}</i>
              <span><strong>{taskLabel(task)}</strong><small>{names.get(task.agent_id) ?? task.agent_id}</small></span>
              {status(task.task_id) !== 'completed' && <StatusTag status={status(task.task_id)}/>}<IconRight/>
            </button>
          </li>)}
        </ol>
        <dl className="inspect-meta">
          <div><dt>决策方式</dt><dd>{{human:'人工裁决', vote:'团队表决', rule:'规则裁决'}[run.decision_mode] ?? '未指定'}</dd></div>
          {run.role_model_policy && <div><dt>模型策略</dt><dd>{policyName(run.role_model_policy)}</dd></div>}
          {run.model_profile && <div><dt>默认模型</dt><dd>{run.model_profile.name}</dd></div>}
          {!!Object.keys(run.role_model_profiles ?? {}).length && <div><dt>角色模型</dt><dd>
            {Object.entries(run.role_model_profiles ?? {}).map(([role, profile]) =>
              <div key={role}>{names.get(role) ?? role}：{profile.name}
                {run.role_model_fallbacks?.[role]?.length ? `（备用 ${run.role_model_fallbacks[role].map(item => item.name).join(' → ')}）` : ''}
              </div>)}
          </dd></div>}
          {run.scene_revision && <div><dt>场景版本</dt><dd title={run.scene_revision}>{run.scene_revision.slice(0, 10)}</dd></div>}
        </dl>
      </> : tab === '依赖图' ? <>
        <OntologyDag compact focusTick={focusTick} label="任务依赖图" emptyText="任务计划生成后显示依赖图" nodeStatus={Object.fromEntries(states)} activeNode={activeNode}
          nodes={tasks.map(task => ({ id: task.task_id, title: taskLabel(task), subtitle: names.get(task.agent_id) ?? task.agent_id }))}
          edges={tasks.flatMap(task => task.depends_on.map(dependency => ({ id: dependency+'->'+task.task_id, source: dependency, target: task.task_id })))}
          selected={selected?.task_id} onNode={selectTask}/>
        {selected && <section className="inspect-selected">
          <div className="inspect-task-heading">
            <strong>{taskLabel(selected)}</strong>
            <StatusTag status={status(selected.task_id)}/>
            {output && <button type="button" className="inspect-go" onClick={() => setDetail(showOutput ? 'info' : 'output')}>
              {showOutput ? '任务信息' : '查看产物'}
            </button>}
          </div>
          {output && showOutput ? <>
            <div className="inspect-output-header">
              <IconFile/> 产物 v{output.version} · {names.get(output.producer) ?? output.producer}
              {selected.task_id === 'quality' && demoUrl && <a href={demoUrl}>打开应用</a>}
              <button type="button" title={expanded ? '收起产物' : '展开产物'} aria-label={expanded ? '收起产物' : '展开产物'}
                onClick={() => setDetail(expanded ? 'output' : 'expanded')}>
                {expanded ? <IconShrink/> : <IconExpand/>}
              </button>
            </div>
            <TaskOutput key={output.artifact_id + ':' + output.version} artifact={output}/>
          </> : <dl className="inspect-meta">
            <div><dt>执行成员</dt><dd>{names.get(selected.agent_id) ?? selected.agent_id}</dd></div>
            <div><dt>执行模型</dt><dd>{roleModel(run, selected.agent_id, selected.task_id)?.name ?? '未指定'}</dd></div>
            <div><dt>前置任务</dt><dd>{selected.depends_on.length ? selected.depends_on.map(id =>
              <button type="button" key={id} className="inspect-go" onClick={() => selectTask(id)}>{taskName(id)}</button>) : '无'}</dd></div>
            {!output && <div><dt>任务产物</dt><dd>{status(selected.task_id) === 'completed' ? '暂无可查看的产物' : '本次尚未生成产物'}</dd></div>}
          </dl>}
          {activeNode && selectedId && <button className="inspect-go" type="button" onClick={() => {
            setSelectedId(undefined); setDetail('info')
          }}>跟随执行中的任务</button>}
        </section>}
      </> : <>
        <p className="inspect-count">{artifacts.length ? '本轮已生成 ' + artifacts.length + ' 份产物' : '团队提交的产物会显示在这里'}</p>
        {artifacts.slice().reverse().map(a => <details key={a.artifact_id + ':' + a.version} className="inspect-file">
          <summary><IconFile/><span>{taskName(a.artifact_id)}<small>{names.get(a.producer) ?? a.producer}</small></span>v{a.version}</summary>
          <pre>{JSON.stringify(a.content, null, 2)}</pre>
        </details>)}
      </>}
    </div>
    <a className="inspect-link" href={'#tasks/runs/' + run.id}><IconShareAlt/>查看任务详情<IconRight/></a>
  </>
  if (mobile) return <dialog ref={dialog} className="inspect-panel" aria-label="协作面板" onCancel={close}
    onClick={event => { if (event.clientX < event.currentTarget.getBoundingClientRect().left) close() }}>{content}</dialog>
  return <>
    <div className="inspect-resizer" role="separator" aria-label="调整协作面板宽度" tabIndex={0}
      aria-orientation="vertical" aria-valuenow={width} aria-valuemin={320} aria-valuemax={720}
      onPointerDown={startResize} onDoubleClick={() => setWidth(350)} onLostPointerCapture={() => { drag.current = undefined }}
      onPointerMove={event => {
        if (!drag.current) return
        const max = (event.currentTarget.parentElement?.clientWidth ?? 1440) * .48
        setWidth(Math.round(Math.max(320, Math.min(720, max, drag.current.width + drag.current.x - event.clientX))))
      }}
      onKeyDown={event => {
        if (event.key === 'ArrowLeft') { event.preventDefault(); setWidth(value => Math.min(720, value + 20)) }
        if (event.key === 'ArrowRight') { event.preventDefault(); setWidth(value => Math.max(320, value - 20)) }
      }}/>
    <aside className="inspect-panel" aria-label="协作面板" style={{ width }}>{content}</aside>
  </>
}
