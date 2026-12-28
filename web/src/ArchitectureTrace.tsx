import { useEffect, useState } from 'react'
import { Button, Drawer, Spin } from '@arco-design/web-react'
import { api, errorText, type ReplayData, type RunEvent } from './api'
import { Empty, ErrorBanner } from './components'

export type TraceProtocol = 'A2A' | 'MCP'

const queryNames: Record<string, string> = {
  ontology_get_snapshot: '读取发布快照',
  ontology_query_objects: '查找业务对象',
  ontology_get_related: '沿本体关系读取明细',
  ontology_query_metrics: '计算场景指标',
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function queryResult(event: RunEvent) {
  const result = record(event.payload.result)
  if (!event.payload.ok) return String(event.payload.error ?? '查询失败')
  switch (event.payload.tool) {
    case 'ontology_get_snapshot':
      return [record(result.scene).name, typeof result.objects === 'number' && `${result.objects} 个对象`,
        typeof result.links === 'number' && `${result.links} 条关系`].filter(Boolean).join(' · ')
    case 'ontology_query_objects':
      return typeof result.count === 'number' ? `匹配 ${result.count} 个对象` : ''
    case 'ontology_get_related':
      return Array.isArray(result.objects) ? result.objects.map(record)
        .map(item => String(item.name ?? item.id)).join('，') : ''
    case 'ontology_query_metrics':
      return typeof result.value === 'number' ? `${result.name}为 ${result.value} ${result.unit ?? ''}` : ''
    default:
      return ''
  }
}

export function ArchitectureTrace({ runId, protocol, loadedReplay, onClose, onRun }: {
  runId: string; protocol: TraceProtocol; loadedReplay?: ReplayData; onClose: () => void; onRun: () => void
}) {
  const [fetched, setFetched] = useState<ReplayData>()
  const replay = loadedReplay ?? fetched
  const [error, setError] = useState('')
  useEffect(() => {
    if (loadedReplay) return
    const controller = new AbortController()
    api.replay(runId, controller.signal).then(setFetched)
      .catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)) })
    return () => controller.abort()
  }, [runId, loadedReplay])

  const events = replay?.events ?? []
  const dispatch = protocol === 'A2A'
  const rows = events.filter(event => dispatch
    ? event.type === 'a2a_message' && event.payload.direction === 'request'
    : event.type === 'mcp_result' && Object.hasOwn(queryNames, String(event.payload.tool)))
  const completions = new Map(events
    .filter(event => event.type === 'a2a_message' && event.payload.direction === 'response')
    .map(event => [event.payload.message_id, event]))
  const agents = new Map(replay?.run?.team_snapshot?.agents.map(agent => [agent.id, agent.name]))

  return <Drawer visible focusLock autoFocus title={dispatch ? 'A2A 任务分派' : 'MCP 本体查询'} onCancel={onClose}
    width="min(100vw, 496px)" footer={<div className="drawer-actions">
      <Button onClick={onClose}>关闭</Button><Button type="primary" onClick={onRun}>打开完整运行</Button>
    </div>}>
    <div className="trace-origin"><strong>{replay?.run?.scene_id}</strong><code>{runId}</code></div>
    {error && <ErrorBanner>{error}</ErrorBanner>}
    {!error && !replay && <Spin/>}
    {replay && !rows.length && <Empty>回放中尚无此类事件</Empty>}
    {rows.length > 0 && <ol className="protocol-trace">{rows.map(event => {
      const response = completions.get(event.payload.message_id)
      const detail = dispatch ? (response?.payload.state === 'completed' ? `已交付 · 事件 #${response.seq}` : '')
        : queryResult(event)
      return <li key={event.seq}>
        <span className="trace-sequence">#{event.seq}</span>
        <div><small>{agents.get(event.actor) ?? event.actor}</small>
          <strong>{dispatch ? String(event.payload.name ?? event.payload.task_id) : queryNames[String(event.payload.tool)]}</strong>
          {detail && <p>{detail}</p>}
          {!dispatch && <code>{String(event.payload.tool)}</code>}
        </div>
      </li>
    })}</ol>}
  </Drawer>
}
