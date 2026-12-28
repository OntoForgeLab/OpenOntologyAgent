import { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Alert, Tag } from '@arco-design/web-react'
import dagre from '@dagrejs/dagre'
import { type Run, type RunEvent } from './api'
import { PromptBody } from './PromptBody'
import { useLanguage } from './Language'
import type { Message } from './locale'

export const statusNames: Record<string, Message> = {
  queued: '排队中',
  running: '运行中',
  working: '执行中',
  invalidated: '已失效',
  waiting_decision: '等待裁决',
  waiting_confirmation: '重算待确认',
  testing: '验证中',
  rework_required: '等待返工',
  completed: '已完成',
  failed: '失败',
  paused: '已暂停',
  stopped: '已停止',
  cancelled: '已取消',
  draft: '未发布',
  published: '已发布',
  pending: '待执行',
  ready: '已就绪',
  submitted: '已分发',
}

const eventNames: Record<string, string> = {
  run_created: '创建运行',
  run_started: '开始运行',
  plan_created: '生成任务计划',
  plan_refined: '按需求调整任务依赖',
  function_prepared: '本体函数核算本轮条件',
  offers_assessed: '模型评估方案分歧',
  vote_routing: '架构师判断后调整表决任务',
  conflict_superseded: '原裁决与提案失效',
  offers_rejected: '人工退回全部方案',
  iteration_requested: '基于上一轮需求迭代',
  recalculation_requested: '沿用原任务条件重新核算',
  delivery_verified: '正式交付核验通过',
  task_redo_requested: '请求重做任务',
  automatic_repair: '验收未通过，自动返工',
  a2a_status_sync: '同步 A2A 状态',
  worker_bundle_materialized: '角色服务载入任务包',
  worker_result_synced: '协调器收到角色服务结果',
  plan_validated: '校验任务计划',
  a2a_message: 'A2A 消息',
  task_started: '开始执行',
  task_completed: '完成任务',
  task_failed: '任务失败',
  task_cancelled: '取消任务',
  task_redo: '重做任务',
  mcp_call: '调用 MCP 工具',
  mcp_result: '返回工具结果',
  model_request_preview: '模型请求待预览',
  model_request_approved: '确认发送模型请求',
  model_request: '发送模型请求',
  model_fallback: '已切换备用模型',
  model_response: '模型响应状态',
  conflict_detected: '出现方案冲突',
  conflict_decided: '已记录裁决',
  run_paused: '暂停运行',
  run_resumed: '恢复运行',
  run_cancelled: '取消运行',
  artifact_created: '生成产物',
  run_completed: '完成运行',
  run_failed: '运行失败',
}

export function StatusTag({ status }: { status: string }) {
  const {t} = useLanguage()
  const tone = status === 'completed' || status === 'published' ? 'success'
    : status === 'failed' ? 'danger' : ['waiting_decision','waiting_confirmation'].includes(status) ? 'warning'
    : status === 'paused' || status === 'draft' ? 'neutral' : 'info'
  return <Tag className={`status-tag status-tag--${tone}`}>{statusNames[status] ? t(statusNames[status]) : status}</Tag>
}

export function Panel({ title, extra, children, className = '' }: {
  title?: string; extra?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`panel ${className}`}>
    {(title || extra) && <div className="panel-head">{title && <h3>{title}</h3>}{extra}</div>}
    {children}
  </section>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty-state">{children}</div>
}

export function ErrorBanner({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return <Alert className="error-box" type="error" content={children} action={action}/>
}

export function Raw({ value }: { value: unknown }) {
  return <details className="raw">
    <summary>查看原始数据</summary>
    <pre>{JSON.stringify(value, null, 2)}</pre>
  </details>
}

export function publicUrl(value: string) {
  try {
    const url = new URL(value)
    if (/^https?:$/.test(url.protocol)) return url.href
  } catch {
    return undefined
  }
  return undefined
}

export function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined || value === '') return <span className="muted">未注明</span>
  if (typeof value === 'boolean') return <span>{value ? '是' : '否'}</span>
  if (typeof value === 'number') return <span>{new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 10 }).format(value)}</span>
  if (typeof value === 'string') {
    const url = publicUrl(value)
    return url ? <a href={url} target="_blank" rel="noreferrer">查看原文</a> : <span className="text-value">{value}</span>
  }
  if (Array.isArray(value)) {
    if (!value.length) return <span className="muted">无</span>
    return <ul className="value-list">{value.map((item, index) => <li key={index}><Value value={item}/></li>)}</ul>
  }
  if (typeof value === 'object') return <Fields values={value as Record<string, unknown>}/>
  return <span>{String(value)}</span>
}

const fieldLabels: Record<string, string> = {
  tasks: '任务清单', criteria: '验收条件', source_first: '先核验来源', review: '开发前评审',
  routing: '编排依据', checks: '检查步骤', risks: '风险', interactions: '交互设计',
  option_id: '方案编号', options: '候选方案', rationale: '依据', operator: '裁决人',
  producer: '执行角色', proposer: '提议人', assignments: '分配清单', waiting: '待处理对象', served: '已分配数量',
  rows:'核验明细', verified:'核算结果', verification:'交付复核', observed:'浏览器实测', function:'本体函数',
  option:'方案', domain_checks:'业务检查', scene_revision:'场景版本', revision:'版本', destination:'去向',
  total_capacity:'总容量', total_people:'总人数', priority_high_to_low:'优先级顺序',
  candidate_count:'候选企业数', function_inputs:'现场条件', team_source:'团队来源',
  task_id: '任务', tool: '工具', status: '状态', state: '状态', phase: '阶段',
  direction: '方向', name: '名称', artifact_id: '产物', version: '版本', reason: '原因',
  error: '错误', count: '数量', source_refs: '来源', evidence: '依据', source_url: '来源链接',
  source_ref: '来源', requirement: '需求', requirements: '需求', body: '正文',
  summary: '摘要', description: '说明', title: '标题', conclusion: '结论',
  passed: '通过', failed: '失败', stdout: '输出', stderr: '错误输出', result: '结果',
  origin: '来源', domain: '领域', scenario: '场景', rules: '规则', accepted: '已通过',
  acceptance_criteria: '验收条件', tests: '测试', data_snapshot: '数据版本',
}

export function Fields({ values, labels = {} }: {
  values: Record<string, unknown>; labels?: Record<string, string>
}) {
  const items = Object.entries(values)
  if (!items.length) return <span className="muted">暂无信息</span>
  return <dl className="fields">
    {items.map(([name, value]) => <div key={name}>
      <dt>{labels[name] ?? fieldLabels[name] ?? name.replaceAll('_', ' ')}</dt>
      <dd><Value value={value}/></dd>
    </div>)}
  </dl>
}

export interface GraphItem {
  id: string
  title: string
  subtitle?: string
  status?: string
}
export interface GraphLink {
  id: string
  source: string
  target: string
  label?: string
}

export function DependencyGraph({ label, nodes, edges, selected, selectedEdge, onNode, onEdge, showLabels = false, fitView }: {
  label: string; nodes: GraphItem[]; edges: GraphLink[];
  selected?: string; selectedEdge?: string; onNode?: (id: string) => void; onEdge?: (id: string) => void; showLabels?: boolean
  fitView?: boolean
}) {
  const marker = `arrow-${useId().replace(/[^\w-]/g, '')}`
  const viewport = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const fitting = fitView === true
  useLayoutEffect(() => {
    const element = viewport.current
    if (!element || !fitting) return
    const measure = () => setSize({ width: element.clientWidth, height: element.clientHeight })
    measure()
    const resize = new ResizeObserver(measure)
    resize.observe(element)
    return () => resize.disconnect()
  }, [fitting])
  useLayoutEffect(() => {
    const container = viewport.current
    const node = container?.querySelector<HTMLElement>('.graph-node.selected')
    if (!showLabels || !node || !container) return
    const frame = container.getBoundingClientRect()
    const item = node.getBoundingClientRect()
    if (item.left < frame.left || item.right > frame.left + container.clientWidth)
      container.scrollLeft += item.left - frame.left - (container.clientWidth - item.width) / 2
    if (item.top < frame.top || item.bottom > frame.top + container.clientHeight)
      container.scrollTop += item.top - frame.top - (container.clientHeight - item.height) / 2
  }, [selected, nodes.length, edges.length, showLabels, fitting, size])
  if (!nodes.length) return <Empty>暂无节点</Empty>

  // The ontology normal canvas's Dagre layout also keeps orientation and spacing independent of viewport zoom.
  const templateCanvas = fitView !== undefined
  const width = templateCanvas ? 137 : 162
  const height = templateCanvas ? 54 : 62
  const graph = new dagre.graphlib.Graph({ multigraph: true })
  graph.setDefaultEdgeLabel(() => ({}))
  graph.setGraph({ rankdir: 'LR', nodesep: templateCanvas ? 16 : 24, ranksep: templateCanvas ? 62 : 100, marginx: 16, marginy: 18 })
  nodes.forEach(node => graph.setNode(node.id, { width, height }))
  const knownIds = new Set(nodes.map(node => node.id))
  const validEdges = edges.filter(edge => knownIds.has(edge.source) && knownIds.has(edge.target))
  validEdges.forEach(edge => graph.setEdge(edge.source, edge.target, {
    width: showLabels ? 66 : 0, height: showLabels ? 16 : 0,
  }, edge.id))
  dagre.layout(graph)
  const { width: canvasWidth = width, height: canvasHeight = height } = graph.graph()
  const scale = fitting && size.width && size.height
    ? Math.max(.48, Math.min(1, (size.width - 2) / canvasWidth, (size.height - 2) / canvasHeight))
    : undefined

  return <div ref={viewport} className="graph-scroll" role="region" aria-label={label} tabIndex={0}>
    <div className="graph-layout" style={{ width: canvasWidth, height: canvasHeight, zoom: scale }}>
      <svg aria-hidden="true" width={graph.graph().width} height={graph.graph().height}>
        <defs><marker id={marker} markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
          <path d="M0 0 L7 3 L0 6Z"/>
        </marker></defs>
        {validEdges.map(edge => {
          const position = graph.edge(edge.source, edge.target, edge.id)
          const points = position.points.map(point => `${point.x},${point.y}`).join(' ')
          return <polyline key={edge.id} className={edge.id === selectedEdge ? 'selected' : undefined}
            points={points} fill="none" strokeWidth="1.6" markerEnd={`url(#${marker})`}/>
        })}
      </svg>
      {showLabels && validEdges.map(edge => {
        const position = graph.edge(edge.source, edge.target, edge.id)
        return <button key={edge.id} className={'graph-edge' + (edge.id === selectedEdge ? ' selected' : '')}
          aria-pressed={selectedEdge === undefined ? undefined : edge.id === selectedEdge} style={{ left: position.x, top: position.y }}
          title={edge.label || edge.id} onClick={() => onEdge?.(edge.id)}>{edge.label || edge.id}</button>
      })}
      {nodes.map(node => {
        const position = graph.node(node.id)
        const style = { left: position.x - width / 2, top: position.y - height / 2, width, height }
        const content = <><b>{node.title}</b>{node.status ? <StatusTag status={node.status}/> : node.subtitle && <small>{node.subtitle}</small>}</>
        const className = `graph-node${node.id === selected ? ' selected' : ''}`
        return onNode
          ? <button key={node.id} className={className} style={style} title={node.title} aria-pressed={node.id === selected} onClick={() => onNode(node.id)}>{content}</button>
          : <div key={node.id} className={className} style={style} title={node.title}>{content}</div>
      })}
    </div>
  </div>
}

export function Metrics({ run }: { run: Run }) {
  if (!run.metrics) return null
  const values = [
    ['Agent 参与', run.team_snapshot?.agents.length
      ? `${run.metrics.agent_participation} / ${run.team_snapshot.agents.length}`
      : run.metrics.agent_participation],
    ['A2A 消息', run.metrics.a2a_messages],
    ['MCP 调用', run.metrics.mcp_calls],
    ['人工介入', run.metrics.human_interventions],
    ['链路事件', run.metrics.event_count],
  ]
  const metric = run.metrics
  const duration = (ms?:number) => ms == null ? '未记录' : ms < 1000 ? ms + ' 毫秒' : (ms/1000).toFixed(2) + ' 秒'
  return <>
    <div className="run-metrics">{values.map(([label, value]) =>
      <div key={label}><b>{value}</b><span>{label}</span></div>)}</div>
    {metric.model_calls != null && <details className="run-config"><summary>运行耗时与用量 · 模型调用 {metric.model_calls} 次</summary>
      <dl>
        <div><dt>模型累计</dt><dd>{duration(metric.model_duration_ms)}</dd></div>
        <div><dt>工具累计</dt><dd>{duration(metric.tool_duration_ms)}</dd></div>
        <div><dt>等待裁决</dt><dd>{duration(metric.decision_wait_ms)}</dd></div>
        <div><dt>用量报告</dt><dd>{metric.reported_tokens == null ? '模型未报告 Token 数量' : metric.reported_tokens.toLocaleString() + ' Tokens'} · {metric.usage_reports ?? 0} 份报告</dd></div>
        <div><dt>返工次数</dt><dd>{metric.repair_count ?? '未记录'}</dd></div>
      </dl>
      <p>各项耗时按执行记录分别累计，并行步骤会重叠。</p>
    </details>}
  </>
}

export function EventCard({ event, agents, label, initiallyOpen }: {
  event: RunEvent; agents: Map<string, string>; label?:string; initiallyOpen?:boolean
}) {
  return <details className="event" open={initiallyOpen}>
    <summary>
      <span><b>{label ?? eventNames[event.type] ?? event.type}</b><small>#{event.seq} · {agents.get(event.actor) ?? event.actor}</small></span>
      <time dateTime={event.created_at}>{new Date(event.created_at).toLocaleTimeString('zh-CN')}</time>
    </summary>
    {event.type === 'model_request' || event.type === 'model_request_preview'
      ? <PromptBody event={event}/>
      : <><Fields values={event.payload}/><Raw value={event}/></>}
  </details>
}
