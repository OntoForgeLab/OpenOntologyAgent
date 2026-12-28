import { useId, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type WheelEvent as ReactWheelEvent } from 'react'
import { IconBranch, IconFullscreen, IconMinus, IconPlus } from '@arco-design/web-react/icon'
import dagre from '@dagrejs/dagre'
import type { GraphItem, GraphLink } from './components'
import './ontologyDag.css'

interface OntologyDagProps {
  label: string
  nodes: GraphItem[]
  edges: GraphLink[]
  selected?: string
  selectedEdge?: string
  onNode?: (id: string) => void
  onEdge?: (id: string) => void
  emptyText?: string
  compact?: boolean
  nodeStatus?: Record<string, string>
  activeNode?: string
  focusTick?: number
}

const accents = ['#7C6BC4', '#5D8FC8', '#B56F9D', '#5C9A93', '#8B7BB7']

function statusLabel(status: string) {
  return ({ paused: '已暂停', invalidated: '待重做', submitted: '已分发', running: '执行中', working: '执行中', testing: '执行中', completed: '已完成', failed: '失败', waiting_decision: '待裁决' } as Record<string, string>)[status] ?? '待执行'
}
function statusGlyph(status: string) {
  if (['running', 'working', 'testing'].includes(status)) return '●'
  if (status === 'completed') return '✓'
  if (status === 'failed') return '!'
  if (status === 'paused') return 'Ⅱ'
  if (status === 'waiting_decision') return '?'
  return ''
}

export function OntologyDag({ label, nodes, edges, selected, selectedEdge, onNode, onEdge, emptyText = '暂无图谱节点', compact = false, nodeStatus, activeNode, focusTick }: OntologyDagProps) {
  const markerId = `dag-arrow-${useId().replace(/[^\w-]/g, '')}`
  const viewport = useRef<HTMLDivElement>(null)
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 })
  // Keep task text at its natural size. Wider vote plans can be scrolled or fit on demand.
  const nodeWidth = compact ? Math.max(110, Math.min(176, Math.floor((viewportSize.width - 50) / 2))) : 200
  const nodeHeight = 56
  const [view, setView] = useState({ scale: 1, x: 0, y: 0 })
  const [panning, setPanning] = useState(false)
  const panOrigin = useRef({ x: 0, y: 0, viewX: 0, viewY: 0 })

  const layout = useMemo(() => {
    const graph = new dagre.graphlib.Graph({ multigraph: true })
    graph.setDefaultEdgeLabel(() => ({}))
    graph.setGraph(compact
      ? { rankdir: 'TB', nodesep: 12, edgesep: 6, ranksep: 24, marginx: 16, marginy: 14 }
      : { rankdir: 'LR', nodesep: 26, ranksep: 86, marginx: 34, marginy: 34 })
    nodes.forEach(node => graph.setNode(node.id, { width: nodeWidth, height: nodeHeight }))
    const nodeIds = new Set(nodes.map(node => node.id))
    const validEdges = edges.filter(edge => nodeIds.has(edge.source) && nodeIds.has(edge.target))
    validEdges.forEach(edge => graph.setEdge(edge.source, edge.target, compact ? {} : { width: 54, height: 18 }, edge.id))
    dagre.layout(graph)
    return { graph, validEdges, width: graph.graph().width ?? nodeWidth, height: graph.graph().height ?? nodeHeight }
  }, [nodes, edges, compact, nodeWidth])

  const statusOf = (id: string) => activeNode === id ? 'running' : (nodeStatus?.[id] ?? 'queued')

  const fitView = () => {
    const element = viewport.current
    if (!element) return
    const padding = compact ? 0 : 28
    const scale = Math.max(.25, Math.min(1, (element.clientWidth - padding) / layout.width, (element.clientHeight - padding) / layout.height))
    if (compact) {
      setView({ scale, x: 0, y: 0 })
      element.scrollTo(0, 0)
      return
    }
    setView({ scale, x: (element.clientWidth - layout.width * scale) / 2, y: (element.clientHeight - layout.height * scale) / 2 })
  }

  useLayoutEffect(() => {
    const element = viewport.current
    if (!element) return
    const measure = () => {
      const next = { width: element.clientWidth, height: element.clientHeight }
      setViewportSize(next)
      if (compact) return
      const scale = Math.max(.25, Math.min(1, (next.width - 28) / layout.width, (next.height - 28) / layout.height))
      setView({ scale, x: (next.width - layout.width * scale) / 2, y: (next.height - layout.height * scale) / 2 })
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [layout.width, layout.height, compact])

  // In the inspector, keep a named step in view even when jumping to the
  // same task again from the transcript after a manual pan.
  const position = compact && selected ? layout.graph.node(selected) : undefined
  const selectedX = position?.x
  const selectedY = position?.y
  useLayoutEffect(() => {
    const element = viewport.current
    if (!element || selectedX == null || selectedY == null) return
    element.scrollTo({
      left: selectedX * view.scale - element.clientWidth / 2,
      top: selectedY * view.scale - element.clientHeight / 2,
    })
  }, [selectedX, selectedY, view.scale, viewportSize.width, viewportSize.height, focusTick])

  const zoom = (delta: number) => {
    const element = viewport.current
    if (!element) return
    setView(current => {
      const scale = Math.max(.25, Math.min(1.8, current.scale + delta))
      if (compact) return { scale, x: 0, y: 0 }
      const centerX = element.clientWidth / 2
      const centerY = element.clientHeight / 2
      return {
        scale,
        x: centerX - (centerX - current.x) * scale / current.scale,
        y: centerY - (centerY - current.y) * scale / current.scale,
      }
    })
  }

  const handleWheel = (event: ReactWheelEvent<HTMLDivElement>) => {
    event.preventDefault()
    zoom(event.deltaY > 0 ? -.08 : .08)
  }

  const startPan = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || (event.target as HTMLElement).closest('button')) return
    if (compact && event.pointerType === 'touch') return
    panOrigin.current = {
      x: event.clientX, y: event.clientY,
      viewX: compact ? -event.currentTarget.scrollLeft : view.x,
      viewY: compact ? -event.currentTarget.scrollTop : view.y,
    }
    setPanning(true)
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  const movePan = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!panning) return
    const x = panOrigin.current.viewX + event.clientX - panOrigin.current.x
    const y = panOrigin.current.viewY + event.clientY - panOrigin.current.y
    if (compact) event.currentTarget.scrollTo(-x, -y)
    else setView(current => ({ ...current, x, y }))
  }

  const endPan = (event: ReactPointerEvent<HTMLDivElement>) => {
    setPanning(false)
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
  }

  if (!nodes.length) return <div className="ontology-dag-empty"><IconBranch/><span>{emptyText}</span></div>

  const toolbar = <div className="ontology-dag-toolbar" aria-label="图谱视图控制">
      <button type="button" aria-label="缩小图谱" title="缩小" onClick={() => zoom(-.1)}><IconMinus/></button>
      {compact
        ? <button type="button" className="task-zoom-reset" aria-label="恢复原始大小" title="恢复原始大小" onClick={() => zoom(1 - view.scale)}>{Math.round(view.scale * 100)}%</button>
        : <span>{Math.round(view.scale * 100)}%</span>}
      <button type="button" aria-label="放大图谱" title="放大" onClick={() => zoom(.1)}><IconPlus/></button>
      <i/>
      <button type="button" aria-label="适应画布" title="适应画布" onClick={fitView}><IconFullscreen/></button>
    </div>

  const stage = <div className="ontology-dag-stage" style={{ width: layout.width, height: layout.height, transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }}>
      <svg className="ontology-dag-edges" width={layout.width} height={layout.height} aria-hidden="true">
        <defs>
          <marker id={markerId} markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto" markerUnits="userSpaceOnUse">
            <path d="M0 0 L7 3 L0 6Z" className="ontology-dag-arrow"/>
          </marker>
        </defs>
        {layout.validEdges.map(edge => {
          const source = layout.graph.node(edge.source)
          const target = layout.graph.node(edge.target)
          let path: string
          if (compact) {
            const {points} = layout.graph.edge(edge.source, edge.target, edge.id)
            path = 'M' + points.map(point => [point.x, point.y].join(' ')).join(' L')
          } else {
            const sourceX = source.x + nodeWidth / 2
            const sourceY = source.y
            const targetX = target.x - nodeWidth / 2 - 3
            const targetY = target.y
            const curve = Math.max(28, Math.abs(targetX - sourceX) * .45)
            path = `M ${sourceX} ${sourceY} C ${sourceX + curve} ${sourceY}, ${targetX - curve} ${targetY}, ${targetX} ${targetY}`
          }
          const active = compact ? selected === edge.source || selected === edge.target : edge.id === selectedEdge
          return <g key={edge.id} className={active ? 'is-selected' : undefined} data-status={statusOf(edge.target)}>
            {!compact && <path className="ontology-dag-edge-hit" d={path} onClick={() => onEdge?.(edge.id)}/>}
            <path className="ontology-dag-edge" d={path} markerEnd={`url(#${markerId})`}/>
          </g>
        })}
      </svg>
      {!compact && layout.validEdges.map(edge => {
        const source = layout.graph.node(edge.source)
        const target = layout.graph.node(edge.target)
        const x = (source.x + target.x) / 2
        const y = (source.y + target.y) / 2
        return <button key={edge.id} type="button" className={`ontology-dag-edge-label${edge.id === selectedEdge ? ' selected' : ''}`}
          style={{ left: x, top: y }} title={edge.label || edge.id} onClick={() => onEdge?.(edge.id)}>{edge.label || edge.id}</button>
      })}
      {nodes.map((node, index) => {
        const position = layout.graph.node(node.id)
        const status = statusOf(node.id)
        return <button key={node.id} type="button" className={`ontology-dag-node${node.id === selected ? ' selected' : ''}`}
          style={{ left: position.x - nodeWidth / 2, top: position.y - nodeHeight / 2, width: nodeWidth, height: nodeHeight, '--node-accent': accents[index % accents.length] } as React.CSSProperties}
          data-status={status} aria-pressed={node.id === selected}
          title={compact ? [node.title, node.subtitle, statusLabel(status)].filter(Boolean).join(' · ') : undefined}
          aria-label={`${node.title} · ${statusLabel(status)}`} onClick={() => onNode?.(node.id)}>
          <span className="ontology-dag-node-accent"/>
          {!compact && <span className="ontology-dag-node-icon"><IconBranch/></span>}
          <span className="ontology-dag-node-copy"><b>{node.title}</b><small>{node.subtitle || node.id}</small></span>
          <span className="ontology-dag-node-state" aria-hidden="true">{statusGlyph(status)}</span>
          {!compact && <><i className="ontology-dag-port ontology-dag-port--in"/><i className="ontology-dag-port ontology-dag-port--out"/></>}
        </button>
      })}
    </div>

  const surface = {
    ref: viewport, onPointerDown: startPan, onPointerMove: movePan, onPointerUp: endPan, onPointerCancel: endPan,
    tabIndex: 0, role: 'region', 'aria-label': label,
  }
  const className = 'ontology-dag' + (panning ? ' is-panning' : '')
  if (compact) return <div className="task-dag-frame">
    <header><span>{nodes.length} 个任务</span>{toolbar}</header>
    <div {...surface} className={className + ' ontology-dag--compact'}>
      <div className="task-dag-surface" style={{width: layout.width * view.scale, height: layout.height * view.scale}}>
        {stage}
      </div>
    </div>
  </div>

  return <div {...surface} className={className} onWheel={handleWheel}>
    <div className="ontology-dag-badge"><IconBranch/><span>本体模型 DAG</span><b>{nodes.length}</b></div>
    {toolbar}
    {stage}
    <div className="ontology-dag-hint">{viewportSize.width < 520 ? '双指缩放 · 拖拽画布' : '滚轮缩放 · 拖拽画布 · 点击节点查看详情'}</div>
  </div>
}
