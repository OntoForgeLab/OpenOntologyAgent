import { IconDashboard, IconDown, IconFile, IconList, IconShareAlt } from '@arco-design/web-react/icon'
import type { OntologyModel, OntologyObjectType, RunEvent } from './api'
import { Fields, Panel, Raw } from './components'
import './runOntologyTrace.css'

const toolLabels = {
  ontology_run_function: { label: '执行本体函数', Icon: IconDashboard },
  ontology_get_snapshot: { label: '读取场景快照', Icon: IconFile },
  ontology_query_objects: { label: '查询业务对象', Icon: IconList },
  ontology_get_related: { label: '沿关系查找明细', Icon: IconShareAlt },
  ontology_query_metrics: { label: '核对指标', Icon: IconDashboard },
}

type ToolName = keyof typeof toolLabels
type TraceStep = { tool: ToolName; result: RunEvent; request?: RunEvent }
type Data = Record<string, unknown>
type ModelLabels = { types: Map<string, OntologyObjectType>; links: Map<string, string> }

function record(value: unknown): Data {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Data : {}
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function responseText(value: unknown) {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

function readTrace(events: RunEvent[]) {
  const requests = new Map<string, RunEvent>()
  const steps: TraceStep[] = []
  const objects = new Map<string, Data>()
  for (const event of events) {
    if (event.type === 'function_prepared') {
      steps.push({tool:'ontology_run_function',result:event})
      continue
    }
    const tool = event.payload.tool
    if (typeof tool !== 'string' || !Object.hasOwn(toolLabels, tool)) continue
    const key = JSON.stringify([event.actor, event.payload.task_id, tool, event.payload.call_id])
    if (event.type === 'mcp_call') requests.set(key, event)
    if (event.type !== 'mcp_result') continue
    steps.push({ tool: tool as ToolName, result: event, request: requests.get(key) })
    requests.delete(key)
    const rows = record(event.payload.result).objects
    if (Array.isArray(rows)) {
      for (const value of rows) {
        const object = record(value)
        if (typeof object.id === 'string') objects.set(object.id, object)
      }
    }
  }
  return { steps, objects }
}

function summaryValue(tool: ToolName, data: Data) {
  if (tool === 'ontology_query_metrics' && typeof data.value === 'number') {
    return [data.value.toLocaleString('zh-CN', { maximumFractionDigits: 12 }), responseText(data.unit)].filter(Boolean).join(' ')
  }
  if (tool === 'ontology_get_snapshot') {
    return [typeof data.objects === 'number' && `${data.objects} 个对象`,
      typeof data.links === 'number' && `${data.links} 条关系`].filter(Boolean).join(' · ')
  }
  if (tool === 'ontology_get_related' && Array.isArray(data.links)) return `${data.links.length} 条关系`
  if (tool === 'ontology_query_objects' && typeof data.count === 'number') return `${data.count} 个对象`
  return ''
}

function ObjectRef({ id, objects }: { id: string; objects: Map<string, Data> }) {
  const name = responseText(objects.get(id)?.name)
  return <span className="trace-object">{name && <span>{name}</span>}<code>{id}</code></span>
}

function MetricEvidence({ id, objects, schema }: { id: string; objects: Map<string, Data>; schema: ModelLabels }) {
  const object = objects.get(id)
  const properties = record(object?.properties)
  const ref = <ObjectRef id={id} objects={objects}/>
  if (!Object.keys(properties).length) return ref
  const fields = schema.types.get(responseText(object?.type))?.fields ?? []
  return <details className="trace-object-details"><summary>{ref}</summary>
    <Fields values={properties} labels={Object.fromEntries(fields.map(field => [field.name, field.label ?? field.name]))}/>
  </details>
}

function TraceRow({ step, actor, objects, schema, onEvidence }: {
  onEvidence?:(seq:number)=>void
  step: TraceStep; actor: string; objects: Map<string, Data>; schema: ModelLabels
}) {
  const { tool, result, request } = step
  const { Icon, label } = toolLabels[tool]
  const prepared = result.type === 'function_prepared'
  const data = prepared ? result.payload : record(result.payload.result)
  const args = record(request?.payload.arguments)
  const scene = record(data.scene)
  const failed = result.payload.ok === false || Boolean(data.violation)
  const fn = record(data.function ?? request?.payload.function)
  const parameters = prepared ? record(data.inputs) : record(args.arguments)
  const operation = prepared ? 'prepare' : responseText(parameters.operation)
  const action = ({prepare:'核算条件',validate:'核验结果',compare:'比较方案'} as Record<string,string>)[operation] || operation
  const queryObject = responseText(data.group_object_id ?? args.group_object_id ?? args.object_id)
  const refs = strings(data.object_refs)
  const links = Array.isArray(data.links) ? data.links.map(record) : []
  const objectType = schema.types.get(responseText(args.type))?.name ?? responseText(args.type)
  const subject = tool === 'ontology_run_function' ? [action, responseText(fn.code), responseText(fn.revision).slice(0,12)].filter(Boolean).join(' · ')
    : responseText(scene.name ?? data.name ?? objects.get(queryObject)?.name) || objectType || queryObject
  return <details className={`ontology-step${failed ? ' ontology-step--failed' : ''}`}>
    <summary>
      <span className="ontology-step-icon" aria-hidden="true"><Icon/></span>
      <span className="ontology-step-name"><strong>{label}</strong><small>{actor}{subject && ` · ${subject}`}</small></span>
      <b className="ontology-step-value">{tool === 'ontology_run_function' ? (failed ? '未通过' : '核验通过') : failed ? '查询失败' : summaryValue(tool, data)}</b>
      <IconDown className="ontology-step-toggle" aria-hidden="true"/>
    </summary>
    <div className="ontology-step-body">
      <div className="ontology-step-tool"><code>{tool}</code>{onEvidence ? <button className="event-link" onClick={() => onEvidence(result.seq)}>回放记录 #{result.seq}</button> : <span>记录 #{result.seq}</span>}</div>
      {failed && <p role="alert">{responseText(data.violation ?? result.payload.error) || '工具返回失败，请检查服务和版本'}</p>}
      {tool === 'ontology_run_function' && <Fields values={{执行者:actor, 函数版本:fn.revision, 场景版本:prepared ? data.scene_revision : args.revision, 输入:parameters, 核算结果:prepared ? data.summary : data.result}}/>}
      {typeof scene.data_snapshot === 'string' && <p>数据快照 <code>{scene.data_snapshot}</code></p>}
      {typeof args.type === 'string' && <p>查询类型 {objectType !== args.type && objectType} <code>{args.type}</code></p>}
      {queryObject && <p>查询对象 <ObjectRef id={queryObject} objects={objects}/></p>}
      {refs.length > 0 && <div className={`ontology-step-evidence${refs.length > 12 ? ' ontology-step-evidence--long' : ''}`}>
        <h4>{tool === 'ontology_query_metrics' ? '用于计量的明细' : '返回的对象'}</h4>
        <ul>{refs.map((id, i) => <li key={i}>{tool === 'ontology_query_metrics'
          ? <MetricEvidence id={id} objects={objects} schema={schema}/>
          : <ObjectRef id={id} objects={objects}/>}</li>)}</ul>
      </div>}
      {links.length > 0 && <div className={`ontology-step-evidence${links.length > 12 ? ' ontology-step-evidence--long' : ''}`}><h4>关联路径</h4>
        <ul>{links.map((link, i) => <li key={responseText(link.id) || i} className="ontology-step-link">
          <ObjectRef id={responseText(link.source)} objects={objects}/>
          <span className="ontology-edge-type" title={responseText(link.type)}>{schema.links.get(responseText(link.type)) ?? responseText(link.type)} →</span>
          <ObjectRef id={responseText(link.target)} objects={objects}/>
        </li>)}</ul>
      </div>}
      <Raw value={{ request, result }}/>
    </div>
  </details>
}

export function RunOntologyTrace({ events, agents, models, onEvidence }: { onEvidence?:(seq:number)=>void; events: RunEvent[]; agents: Map<string, string>; models?: unknown }) {
  const { steps, objects } = readTrace(events)
  if (!steps.length) return null
  const definitions: OntologyModel[] = Array.isArray(models)
    ? models.filter(model => Array.isArray(model?.objects) && Array.isArray(model?.links)) : []
  const schema: ModelLabels = {
    types: new Map(definitions.flatMap(model => model.objects.map(type => [type.id, type] as const))),
    links: new Map(definitions.flatMap(model => model.links.map(link => [link.id, link.name] as const))),
  }
  return <Panel title="本体查询与核验记录" className="ontology-trace">
    {steps.map(step => <TraceRow key={step.result.seq} step={step}
      onEvidence={onEvidence} actor={agents.get(step.result.actor) ?? (step.result.actor === 'platform' ? '平台' : step.result.actor)} objects={objects} schema={schema}/>)}
  </Panel>
}
