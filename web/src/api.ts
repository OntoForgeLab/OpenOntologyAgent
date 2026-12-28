import { getAuthorizationHeader } from './auth.ts'

export interface FunctionRef { code: string; revision: string }
export interface FunctionField {
  code: string; label: string; type: string; object_type?: string; required?: boolean; hidden?:boolean
}
export interface FunctionDependencies {
  objects?: Record<string,string[]>
  links?: Record<string,[string,string]>
}
export interface FunctionDraftInput {
  version:number
  scene_id:string
  name:string
  description:string
  input_fields?:FunctionField[]
  dependencies?:FunctionDependencies
  content:string
}
export interface FunctionTrial {
  scene_revision:string
  arguments:Record<string,unknown>
  result?:Record<string,unknown>
  violation?:string
  passed:boolean
  checked_at:string
}
export interface OntologyFunction extends FunctionRef {
  scene_id?:string
  version?:number
  base_function?:FunctionRef
  source_sha256?:string
  dependencies?: FunctionDependencies
  trials?: Record<string,FunctionTrial>
  input_fields?: FunctionField[]
  mandatory?: boolean
  origin?: 'registry' | 'user' | 'archive'
  name: string
  status: string
  capability: string
  description: string
  content: string
  params: { name: string; code: string; type: string; inputType: string }[]
}
export interface Discussion {
  function?: FunctionRef
  topic?: string
  criteria?: string
  closed_site_id?: string
}
export interface SceneWorkspace {
  title: string
  description?: string
  object_type: string
  columns: string[]
  filters?: string[]
  minimum_field?: string
  sort_desc?: string
  group_by?: string
  totals?: string[]
  cases: {name:string; filters?:Record<string,string>; minimum?:number; query?:string; expected_ids:string[]; expected_totals?:Record<string,number>}[]
}
export interface MatchConstraint {
  name:string
  demand:string
  supply:string
  operator:'requires'|'equals'|'lte'|'gte'
}
export interface DispatchPolicy {
  item:string; destination:string; unit:string
  demand:string; capacity:string; priority:string; deadline:string
  group?:string; together:boolean; reserve:number; budget:number; fill:boolean
  checks:MatchConstraint[]|null
}
export interface Experience {
  theme?:'teal'|'amber'|'indigo'
  title:string; region:string; caption:string
  roles:{id:string;name:string;focus:string;questions:string[]}[]
  water?:number[][]
  walks?:{name:string;start:string;path:string[]}[]
}
export interface Scene {
  delivery?: { capability: string; requirement: string; team?: Pick<Team, 'id' | 'name' | 'agent_ids' | 'version'>; agents?: Agent[]; acceptance?: string[]; validation?: { function: FunctionRef }; discussion?: Discussion; workspace?: SceneWorkspace; dispatch?:DispatchPolicy; experience?:Experience }
  id: string
  kind: string
  name: string
  summary: string
  business_rules?: string
  business_rules_source?: string
  model_ids: string[]
  data_snapshot: string
  metric_ids?: string[]
  team_id?: string
  published_team_id?: string
  has_changes?: boolean
  template_id?: string
  template_revision?: string
  revision?: string
}

export interface DomainTemplate {
  id: string
  revision: string
  name: string
  summary: string
  business_rules?: string
  data_snapshot?: string
  models: OntologyModel[]
  metrics: OntologyMetric[]
  object_types: number
  link_types: number
}

export interface Task {
  task_id: string
  name?: string
  agent_id: string
  depends_on: string[]
  input_refs?: unknown[]
  output_schema?: string | Record<string, unknown>
  title?: string
}

export interface TaskState {
  task_id: string
  status: string
  attempt: number
  artifact_ref?: { artifact_id: string; version: number } | string
  model_profile?: Pick<ModelProfile, 'id' | 'version' | 'name' | 'model_name'>
}
export interface Artifact {
  artifact_id: string
  version: number
  producer: string
  content: Record<string, unknown>
  created_at: string
  source_refs: string[]
}
export interface Conflict {
  id: string
  title: string
  status: string
  changes?: {
    id: string; name: string; people?: number; priority?: number; accessible?: boolean
    domain_plan: { id: string; name: string } | null
    metric_plan: { id: string; name: string } | null
  }[]
  options: { id?: string; rows?: {id:string; name:string; destination:string}[]; assignments?: Record<string,string>; waiting?: string[]; served?: number; verified?: Record<string, unknown>; title: string; rationale: string; risk?: string; proposer?: string; objective?: string; summary?: string }[]
  decision?: { option_id: string; rationale: string; operator: string }
}

export type DecisionMode = 'human' | 'rule' | 'vote'
export type FunctionInputs = Record<string, string | string[] | number | boolean>
export type TeamSource = 'scene' | 'saved' | 'custom' | 'recommended'
export interface ConversationTurn {
  request_id: string
  mode: 'ask' | 'iterate'
  message: string
  answer: string
  created_at: string
  child_run_id?: string
  source: 'model' | 'record' | 'iteration'
}

export interface Run {
  iteration?: string
  last_message_at?: string
  id: string
  scene_id: string
  scene_revision?: string
  requirement: string
  status: string
  decision_mode: DecisionMode
  team_source?: TeamSource
  discuss?: boolean
  validation?: { function: FunctionRef }
  business_rules_source?: string
  parent_run_id?: string
  function_inputs?: FunctionInputs
  pending_model_requests?: string[]
  plan?: { tasks?: Task[] }
  source_revision?: string
  demo_url?: string
  error?: string
  created_at: string
  updated_at: string
  artifacts?: Artifact[]
  conflicts?: Conflict[]
  task_states?: TaskState[]
  team_snapshot?: { id?: string; name?: string; version?: number; agents: Agent[] }
  model_profile?: Pick<ModelProfile, 'id' | 'version' | 'name' | 'model_name'>
  role_model_profiles?: Record<string, Pick<ModelProfile, 'id' | 'version' | 'name' | 'model_name'>>
  role_model_fallbacks?: Record<string, Pick<ModelProfile, 'id' | 'version' | 'name' | 'model_name'>[]>
  role_model_policy?: string
  metrics?: {
    agent_participation: number
    event_count: number
    human_interventions: number
    mcp_calls: number
    a2a_messages: number
    model_calls?: number
    model_duration_ms?: number
    tool_duration_ms?: number
    reported_tokens?: number | null
    usage_reports?: number
    decision_wait_ms?: number
    repair_count?: number
  }
}

export interface AgentCard {
  name: string
  description: string
  protocolVersion: string
  preferredTransport: string
  version: string
  url: string
  defaultInputModes: string[]
  defaultOutputModes: string[]
  skills: { id: string; name: string; description: string; tags: string[] }[]
}

export interface Agent {
  id: string
  name: string
  instructions?: string
  prompt_templates?: Record<string, string>
  tools: string[]
  outputs?: string[]
  specialties?: string[]
  version?: number
  agent_card?: string
  preset?: boolean
  role_group?: 'engineering' | 'specialist'
  capabilities?: string[]
  work_steps?: {
    task_id: string; name: string; execution: string; input_refs: string[]; output: string; next_tasks: string[]
  }[]
}
export type PromptTemplateCatalog = Record<string, {
  output: string; name: string; variables: string[]; text: string
}>
export interface Team {
  id: string
  name: string
  agent_ids: string[]
  version?: number
  kind?: 'base' | 'scenario' | 'custom'
}
export interface Recommendation {
  members: { agent_id: string; name: string; reason: string; deliverable: string }[]
  missing_capabilities: string[]
  advisor: string
}
export interface Tool {
  name: string
  description?: string
}
export type ModelThinkingMode = 'default' | 'disabled' | 'enabled'
export interface ModelParameters {
  name: string
  base_url: string
  model_name: string
  temperature: number
  max_tokens: number
  timeout_seconds: number
  thinking_mode: ModelThinkingMode
}
export interface ModelProfile extends ModelParameters {
  id: string
  version: number
  is_default: boolean
  has_api_key: boolean
}
export type Strategy = 'smart' | 'unified' | 'custom'
export interface RoutingSettings {
  version: number
  default_mode: Strategy
  unified_model: string | null
  chains: Record<string, string[]>
  default_backups?: string[]
  custom: Record<string, string>
}
export interface ModelSettingsInput extends ModelParameters {
  api_key?: string
  version?: number
}
export interface OntologyField {
  name: string
  type: string
  required?: boolean
  label?: string
  unit?: string
}
export interface OntologyObjectType {
  id: string
  name: string
  description?: string
  color?: string
  fields: OntologyField[]
}
export interface OntologyLinkType {
  id: string
  name: string
  source: string
  target: string
  cardinality?: string
}
export interface OntologyModel {
  id: string
  name: string
  revision: string
  objects: OntologyObjectType[]
  links: OntologyLinkType[]
}
export interface ModelDefinition extends OntologyModel {
  metrics?: OntologyMetric[]
}
export interface Dataset {
  id: string
  name: string
  kind: string
  business_rules?: string
  model_ids: string[]
  model_refs?: Pick<OntologyModel, 'id' | 'revision'>[]
  metric_ids: string[]
}
export interface OntologyObject {
  id: string
  type: string
  name: string
  scene_id: string
  properties: Record<string, unknown>
  source_refs?: unknown[]
}
export interface OntologyLink {
  id: string
  type: string
  source: string
  target: string
  scene_id: string
}
export interface OntologyMetric {
  id: string
  name: string
  kind: string
  object_type: string
  field?: string
  unit?: string
  group_link_type?: string
  filters?: Record<string, unknown>
}
export interface MetricResult {
  metric_id: string
  name: string
  unit?: string
  value: number
  sample_count: number
  model_revision?: string
  data_snapshot?: string
  object_refs?: string[]
  group_object_id?: string
}
export interface SceneSnapshot {
  scene: Scene
  models: OntologyModel[]
  objects: OntologyObject[]
  links: OntologyLink[]
  metrics: OntologyMetric[]
  metric_results?: Record<string, MetricResult>
}
export interface EvidenceReview {
  command_id: string
  created_at: string
  properties: { object_id: string; conclusion: string; source_ref: string; revision: string }
}
export interface RunEvent {
  seq: number
  type: string
  actor: string
  payload: Record<string, unknown>
  created_at: string
}
export interface ReplayData {
  run?: Run
  events: RunEvent[]
  artifacts?: Artifact[]
  conflicts?: Conflict[]
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

export class LoginRequired extends Error {
  constructor() { super('请登录工作台后继续') }
}

class ResumeBusy extends Error {}

export async function request<T>(url: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = body === undefined
    ? { Accept: 'application/json' }
    : { Accept: 'application/json', 'Content-Type': 'application/json' }
  const authorization = getAuthorizationHeader()
  if (authorization) headers.Authorization = authorization
  const options: RequestInit = {
    method,
    signal,
    headers,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  }
  let response = await fetch(url, options)
  if (method === 'GET') {
    for (const wait of [600, 1500]) {
      if (![502, 503, 504].includes(response.status)) break
      await new Promise(resolve => window.setTimeout(resolve, wait))
      signal?.throwIfAborted()
      response = await fetch(url, options)
    }
  }
  if (response.status === 401) throw new LoginRequired()
  const payload = await response.json().catch(() => undefined)
  if (!response.ok) {
    if (response.status === 404 && url.endsWith('/conversation') && payload?.detail === 'Not Found') {
      throw new Error('当前 Agent 服务未加载对话接口，请重启后端服务后重试。')
    }
    const reason = payload?.error ?? payload?.detail
    const message = Array.isArray(reason)
      ? reason.map(item => [item.loc?.join('.'), item.msg].filter(Boolean).join(' ')).join('，')
      : typeof reason === 'string' ? reason : reason?.message
    const service = url.startsWith('/api/agent/') || url.startsWith('/a2a/') ? 'Agent 服务' : '本体服务'
    const fallback = [502, 503, 504].includes(response.status)
      ? `${service}暂时无法连接（${response.status}）` : `请求失败（${response.status}）`
    if (response.status === 409 && reason === '应等待在途工作结束后恢复暂停的任务') {
      throw new ResumeBusy(reason)
    }
    throw new Error(message || fallback)
  }
  if (payload === undefined) throw new Error('服务未返回 JSON 数据')
  return Object.hasOwn(payload, 'data') ? payload.data : payload
}

function path(id: string) {
  return encodeURIComponent(id)
}

function query(params: Record<string, string | undefined>) {
  const values = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value) values.set(key, value)
  })
  const suffix = values.toString()
  return suffix ? `?${suffix}` : ''
}

const ontology = '/api/ontology'
const agent = '/api/agent'
export async function downloadRun(id: string, kind: 'source' | 'replay') {
  const auth = getAuthorizationHeader()
  const response = await fetch(kind === 'source' ? api.sourceUrl(id) : api.replayUrl(id), {
    headers: auth ? { Authorization: auth } : {},
  })
  if (!response.ok) throw new Error('下载失败，请确认任务状态及登录信息')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(await response.blob())
  link.download = id + (kind === 'source' ? '-source.zip' : '-replay.json')
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}

export const api = {
  functions: (signal?: AbortSignal) => request<OntologyFunction[]>(`${ontology}/functions`, 'GET', undefined, signal),
  functionDrafts: (signal?:AbortSignal) => request<OntologyFunction[]>(`${ontology}/functions/drafts`, 'GET', undefined, signal),
  saveFunction: (code:string, input:FunctionDraftInput) =>
    request<OntologyFunction>(`${ontology}/functions/${path(code)}/draft`, 'PUT', input),
  trialFunction: (code:string, input:{version:number;scene_revision:string;arguments:Record<string,unknown>}) =>
    request<{function:FunctionRef;result?:Record<string,unknown>;violation?:string;draft:OntologyFunction}>(
      `${ontology}/functions/${path(code)}/trial`, 'POST', input),
  publishFunction: (code:string, version:number) =>
    request<OntologyFunction>(`${ontology}/functions/${path(code)}/publish`, 'POST', { version }),
  suggestFunction: (input:{scene_id:string; scene_revision:string; code:string; instruction:string; input_fields?:FunctionField[]; content?:string}, signal?:AbortSignal) =>
    request<{content:string;model_name:string}>(`${agent}/functions/suggest`, 'POST', input, signal),
  previewModel: (definition: unknown) => request<ModelDefinition>(`${ontology}/domain-models/preview`, 'POST', definition),
  importModel: (definition: unknown) => request<ModelDefinition>(`${ontology}/domain-models/import`, 'POST', definition),
  previewPackage: (bundle: unknown) => request<{
    scene: Scene; object_count: number; link_count: number; model_count: number; metric_count: number
    effect: 'create' | 'unchanged' | 'update' | 'draft' | 'historical'
    revision: string; current_revision?: string; changes?: string[]
  }>(`${ontology}/scene-packages/preview`, 'POST', bundle),
  importPackage: (bundle: unknown, base = '') => request<Scene>(`${ontology}/scene-packages/import?base_revision=${encodeURIComponent(base)}`, 'POST', bundle),
  packageUrl: (scene: Scene) => `${ontology}/scenes/${path(scene.id)}/package${query({revision: scene.revision})}`,
  scenes: () => request<Scene[]>(`${ontology}/scenes`),
  domainTemplates: () => request<DomainTemplate[]>(`${ontology}/domain-templates`),
  domainTemplate: (id: string, revision: string, signal?: AbortSignal) =>
    request<DomainTemplate>(`${ontology}/domain-templates/${path(id)}/versions/${path(revision)}`, 'GET', undefined, signal),
  models: () => request<OntologyModel[]>(`${ontology}/models`),
  datasets: () => request<Dataset[]>(`${ontology}/datasets`),
  dataset: (id: string, signal?: AbortSignal) =>
    request<SceneSnapshot>(`${ontology}/datasets/${path(id)}`, 'GET', undefined, signal),
  metrics: () => request<OntologyMetric[]>(`${ontology}/metrics`),
  saveScene: (scene: Scene, existing: boolean) =>
    request<Scene>(existing ? `${ontology}/scenes/${path(scene.id)}` : `${ontology}/scenes`, existing ? 'PUT' : 'POST', scene),
  publishScene: (id: string) =>
    request<{ revision: string }>(`${ontology}/scenes/${path(id)}/publish`, 'POST'),
  snapshot: (id: string, revision?: string, signal?: AbortSignal) =>
    request<SceneSnapshot>(`${ontology}/scenes/${path(id)}/snapshot${query({ revision })}`, 'GET', undefined, signal),
  related: (scene_id: string, object_id: string, revision?: string, signal?: AbortSignal) =>
    request<{ links: OntologyLink[]; objects: OntologyObject[] }>(
      `${ontology}/related${query({ scene_id, object_id, revision })}`, 'GET', undefined, signal,
    ),
  metric: (sceneId: string, metric_id: string, revision?: string, group_object_id?: string, signal?: AbortSignal) =>
    request<MetricResult>(`${ontology}/scenes/${path(sceneId)}/metrics/query`, 'POST', {
      metric_id, revision, group_object_id,
    }, signal),
  review: (sceneId: string, command_id: string, properties: { object_id: string; conclusion: string; source_ref: string; revision?: string }) =>
    request(`${ontology}/scenes/${path(sceneId)}/actions/register_evidence_review`, 'POST', { command_id, properties }),
  reviews: (sceneId: string, revision?: string, signal?: AbortSignal) =>
    request<EvidenceReview[]>(`${ontology}/scenes/${path(sceneId)}/reviews${query({ revision })}`, 'GET', undefined, signal),
  agents: () => request<Agent[]>(`${agent}/agents`),
  promptTemplates: () => request<PromptTemplateCatalog>(`${agent}/prompt-templates`),
  routing: (signal?: AbortSignal) => request<RoutingSettings>(`${agent}/models/routing`, 'GET', undefined, signal),
  saveRouting: (settings: RoutingSettings) => request<RoutingSettings>(`${agent}/models/routing`, 'PUT', settings),
  modelProfiles: (signal?: AbortSignal) => request<ModelProfile[]>(`${agent}/models`, 'GET', undefined, signal),
  saveModelProfile: (body: ModelSettingsInput, id?: string) => request<ModelProfile>(
    id ? `${agent}/models/${path(id)}` : `${agent}/models`, id ? 'PUT' : 'POST', body),
  setDefaultModel: (id: string) => request<ModelProfile>(`${agent}/models/${path(id)}/default`, 'POST'),
  testModel: (id: string) => request<{ ok: boolean; latency_ms: number }>(`${agent}/models/${path(id)}/test`, 'POST'),
  agentCard: (id: string, signal?: AbortSignal) =>
    request<AgentCard>(`/a2a/${path(id)}/.well-known/agent-card.json`, 'GET', undefined, signal),
  tools: () => request<Tool[]>(`${agent}/tools`),
  teams: () => request<Team[]>(`${agent}/teams`),
  saveAgent: (definition: Agent, existing: boolean) =>
    request<Agent>(existing ? `${agent}/agents/${path(definition.id)}` : `${agent}/agents`, existing ? 'PUT' : 'POST', definition),
  saveTeam: (team: Team, existing: boolean) =>
    request<Team>(existing ? `${agent}/teams/${path(team.id)}` : `${agent}/teams`, existing ? 'PUT' : 'POST', team),
  recommend: (sceneId: string, requirement: string, scene_revision?: string, members?: { team_source?: TeamSource; team_id?: string; team_version?: number; agent_ids?: string[] }) =>
    request<Recommendation>(`${agent}/scenes/${path(sceneId)}/recommend-team`, 'POST', { requirement, scene_revision, ...members }),
  runs: (signal?: AbortSignal) => request<Run[]>(`${agent}/runs`, 'GET', undefined, signal),
  run: (id: string, signal?: AbortSignal) => request<Run>(`${agent}/runs/${path(id)}`, 'GET', undefined, signal),
  conversation: (id: string, signal?: AbortSignal) =>
    request<{ turns: ConversationTurn[] }>(`${agent}/runs/${path(id)}/conversation`, 'GET', undefined, signal),
  sendTurn: (id: string, input: Pick<ConversationTurn, 'request_id' | 'mode' | 'message'>, signal?: AbortSignal) =>
    request<ConversationTurn>(`${agent}/runs/${path(id)}/conversation`, 'POST', input, signal),
  events: (id: string, signal?: AbortSignal) => request<RunEvent[]>(`${agent}/runs/${path(id)}/events`, 'GET', undefined, signal),
  replay: (id: string, signal?: AbortSignal) => request<ReplayData>(`${agent}/runs/${path(id)}/replay`, 'GET', undefined, signal),
  create: (sceneId: string, input: { requirement: string; decision_mode: DecisionMode; scene_revision?: string; team_id?: string; team_version?: number; agent_ids?: string[]; model_strategy?: Strategy; strategy_version?: number; unified_model?: string; role_models?: Record<string, string>; preview_prompts?: boolean; discuss?: boolean; closed_site_id?: string; function_inputs?: FunctionInputs; team_source?: TeamSource }) =>
    request<Run>(`${agent}/scenes/${path(sceneId)}/runs`, 'POST', input),
  recalculate: (id: string, function_inputs: FunctionInputs, rationale: string) =>
    request<Run>(`${agent}/runs/${path(id)}/recalculate`, 'POST', { function_inputs, rationale }),
  sendModelRequest: (id: string, requestId: string) =>
    request(`${agent}/runs/${path(id)}/model-requests/${path(requestId)}/send`, 'POST'),
  action: async (id: string, action: 'pause' | 'resume' | 'retry' | 'cancel') => {
    const runUrl = `${agent}/runs/${path(id)}`
    const send = () => request(`${runUrl}/${action}`, 'POST')
    try {
      return await send()
    } catch (error) {
      // The worker can finish just before the coordinator's next A2A poll.
      // Only a known rejection is safe to repeat. Never replay a lost response.
      if (action !== 'resume' || !(error instanceof ResumeBusy)) throw error
      await new Promise(resolve => setTimeout(resolve, 500))
      const current = await request<Run>(runUrl)
      if (current.status !== 'paused') throw error
      return send()
    }
  },
  redo: (id: string, taskId: string) =>
    request(`${agent}/runs/${path(id)}/tasks/${path(taskId)}/redo`, 'POST'),
  previewAdjustment: (id:string, conflictId:string, option_id:string, assignments:Record<string,string>) =>
    request<{summary?:string;verified?:Record<string,unknown>;served?:number;waiting?:string[]}>(
      `${agent}/runs/${path(id)}/conflicts/${path(conflictId)}/preview`,'POST',{option_id,assignments}),
  decide: (id: string, conflictId: string, option_id: string, rationale: string, assignments?: Record<string,string>) =>
    request(`${agent}/runs/${path(id)}/conflicts/${path(conflictId)}/decide`, 'POST', {
      option_id, rationale, assignments, operator: 'local-user',
    }),
  sourceUrl: (id: string) => `${agent}/runs/${path(id)}/source/download`,
  replayUrl: (id: string) => `${agent}/runs/${path(id)}/replay/download`,
}
