import type { Agent, Run, RunEvent, Task } from './api'
import { isSpecialist } from './teamConfig'

type MessageKind = 'user' | 'agent' | 'coordinator'
type MessageStatus = 'info' | 'running' | 'done' | 'failed'

interface ChatMessage {
  key: string
  seq: number
  kind: MessageKind
  actor: string
  name: string
  role: string
  time: string
  phase: string
  text: string
  details: string[]
  status: MessageStatus
  taskId?: string
  keyPhase: boolean
}

interface StageGroup {
  taskId: string
  phase: string
  events: RunEvent[]
  seq: number
}

const taskLabels: Record<string, string> = {
  requirements: '拆解产品需求', sources: '核验公开来源', objects: '查询本体对象与关系', metrics: '核验指标',
  design: '设计业务视图', implementation: '开发应用交互', quality: '构建与验收',
}
const keyPhases = new Set(['启动', '工件产出', '完成'])
const avatarTones = ['pink', 'purple', 'blue', 'cyan', 'violet']

export function taskLabel(task?: Task, id?: string) {
  return task?.name || task?.title || taskLabels[task?.task_id || id || ''] || task?.task_id || id || '任务'
}

export function clock(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

function phaseOf(event: RunEvent) {
  switch (event.type) {
    case 'task_started': return '启动'
    case 'a2a_message': case 'a2a_status_sync': return '协作交接'
    case 'mcp_call': case 'mcp_result': return '证据检索'
    case 'model_request': case 'model_response': case 'model_request_preview': case 'model_fallback': return '模型推理'
    case 'artifact_created': return '工件产出'
    case 'task_completed': case 'task_failed': return '完成'
    default: return undefined
  }
}

export function avatarTone(actor: string) {
  let hash = 0
  for (let index = 0; index < actor.length; index++) hash = (hash * 31 + actor.charCodeAt(index)) >>> 0
  return avatarTones[hash % avatarTones.length]
}

/** 把运行回放事件按「任务 × 产出阶段」聚合为一条条 Agent 回复消息。 */
export function buildMessages(run: Run, events: RunEvent[], names: Map<string, string>, agents: Map<string, Agent>): ChatMessage[] {
  const tasks = run.plan?.tasks ?? []
  const byId = new Map(tasks.map(task => [task.task_id, task]))
  const actorTasks = new Map<string, string[]>()
  tasks.forEach(task => actorTasks.set(task.agent_id, [...(actorTasks.get(task.agent_id) ?? []), task.task_id]))

  const taskOf = (event: RunEvent) => {
    const raw = event.payload.task_id
    if (typeof raw === 'string' && byId.has(raw)) return raw
    if (event.type === 'artifact_created') {
      const id = event.payload.artifact_id
      if (typeof id === 'string' && byId.has(id)) return id
    }
    return actorTasks.get(event.actor)?.[0]
  }

  const attempts = new Map<string, number>()
  const groups = new Map<string, StageGroup>()
  const coordinator: RunEvent[] = []
  events.forEach(event => {
    const phase = phaseOf(event)
    const taskId = taskOf(event)
    if (!phase || !taskId) { coordinator.push(event); return }
    if (event.type === 'task_started') attempts.set(taskId, event.seq)
    const key = `${taskId}::${attempts.get(taskId) ?? 0}::${phase}`
    const group = groups.get(key)
    if (group) group.events.push(event)
    else groups.set(key, { taskId, phase, events: [event], seq: event.seq })
  })

  const describe = (group: StageGroup): { text: string; details: string[]; status: MessageStatus } => {
    const task = byId.get(group.taskId)
    const label = taskLabel(task, group.taskId)
    const payloads = group.events.map(event => event.payload)
    const uniq = (values: string[]) => [...new Set(values.filter(Boolean))]
    switch (group.phase) {
      case '启动': {
        const attempt = payloads.find(payload => typeof payload.attempt === 'number')?.attempt
        return {
          text: `开始「${label}」，我将按本体定义与上游工件推进这一阶段。`,
          details: [`执行成员：${names.get(task?.agent_id ?? '') ?? task?.agent_id ?? '研发成员'}`,
            ...(attempt ? [`第 ${attempt} 次尝试`] : []),
            ...(task?.depends_on.length ? [`前置依赖：${task.depends_on.map(id => taskLabel(byId.get(id), id)).join('、')}`] : ['无前置依赖，可直接开始'])],
          status: 'info',
        }
      }
      case '协作交接': {
        const states = uniq(payloads.map(payload => typeof payload.state === 'string' ? payload.state : ''))
        const directions = payloads.filter(payload => payload.direction === 'response').length
        return { text: `通过 A2A 协议完成 ${group.events.length} 次任务交接${directions ? `，其中 ${directions} 次为结果回传` : ''}。`,
          details: states.length ? states.map(state => `远端状态：${state}`) : [], status: 'info' }
      }
      case '证据检索': {
        const calls = group.events.filter(event => event.type === 'mcp_call')
        const results = group.events.filter(event => event.type === 'mcp_result')
        const ok = results.filter(event => event.payload.ok === true).length
        const tools = uniq(calls.map(event => typeof event.payload.tool === 'string' ? event.payload.tool : ''))
        return { text: `调用 ${calls.length} 次 MCP 工具，取得 ${ok} 组可核验结果，作为「${label}」的证据输入。`,
          details: [`工具：${tools.slice(0, 8).join('、') || '—'}`, ...(tools.length > 8 ? [`另有 ${tools.length - 8} 个工具调用`] : []),
            ...(results.length !== ok ? [`${results.length - ok} 次调用未通过校验`] : [])], status: 'info' }
      }
      case '模型推理': {
        const responses = group.events.filter(event => event.type === 'model_response')
        const models = uniq(payloads.map(payload => {
          const profile = payload.model_profile
          return profile && typeof profile === 'object' && typeof (profile as Record<string, unknown>).model_name === 'string'
            ? String((profile as Record<string, unknown>).model_name) : ''
        }))
        const fallbacks = group.events.filter(event => event.type === 'model_fallback').map(event => {
          const from = event.payload.from_model as {name?:string} | undefined
          const to = event.payload.to_model as {name?:string} | undefined
          return `模型切换　${from?.name ?? '主模型'} → ${to?.name ?? '备用模型'}`
        })
        return { text: responses.length ? `已收到 ${responses.length} 次模型响应。` : '正在等待模型响应或发送确认。',
          details: [...(models.length ? models.map(model => `模型：${model}`) : []), ...fallbacks], status: 'info' }
      }
      case '工件产出': {
        const artifacts = payloads.map(payload => `${String(payload.artifact_id ?? '工件')} v${String(payload.version ?? 1)}`)
        const refs = uniq(payloads.flatMap(payload => Array.isArray(payload.source_refs) ? payload.source_refs.map(String) : []))
        return { text: `已产出交付工件 ${artifacts.join('、')}，写入共享工作区并登记版本。`,
          details: refs.length ? [`引用来源：${refs.slice(0, 6).join('、')}`] : [], status: 'info' }
      }
      case '完成': {
        const failure = group.events.at(-1)?.type === 'task_failed' ? group.events.at(-1) : undefined
        if (failure) return { text: `「${label}」执行失败，已记录诊断信息。`,
          details: typeof failure.payload.error === 'string' ? [failure.payload.error] : [], status: 'failed' }
        return { text: `「${label}」完成，交付工件已归档，后续依赖节点可以开始。`,
          details: [`输出契约：${String(task?.output_schema ?? 'Artifact')}`], status: 'done' }
      }
      default: return { text: '', details: [], status: 'info' }
    }
  }

  const messages: ChatMessage[] = []
  groups.forEach(group => {
    const { text, details, status } = describe(group)
    if (!text) return
    const task = byId.get(group.taskId)
    const actorId = group.events.find(event => event.actor !== 'platform')?.actor ?? task?.agent_id ?? 'sa'
    const agent = agents.get(actorId)
    messages.push({
      key: String(group.seq), seq: group.seq, kind: 'agent', actor: actorId,
      name: names.get(actorId) ?? agent?.name ?? actorId,
      role: agent ? (isSpecialist(agent) ? '业务专家' : '研发成员') : '研发成员',
      time: clock(group.events[0].created_at), phase: group.phase, text,
      details, status, taskId: group.taskId, keyPhase: keyPhases.has(group.phase),
    })
  })

  coordinator.forEach(event => {
    const payload = event.payload
    let text = ''
    let details: string[] = []
    switch (event.type) {
      case 'plan_created': {
        const planned = Array.isArray(payload.tasks) ? payload.tasks as Task[] : tasks
        text = `已固定场景与团队版本，按交付能力把需求拆成 ${planned.length} 个任务，依赖图已生成。`
        details = planned.map(item => taskLabel(item, item.task_id))
        break
      }
      case 'artifact_created': text = `已生成基础工件 ${String(payload.artifact_id ?? '工件')}，协作上下文就绪。`; break
      case 'conflict_detected': text = `检测到需要裁决的冲突：${typeof payload.title === 'string' ? payload.title : '请查看冲突面板'}。`; break
      case 'conflict_decided': text = `已记录人工裁决。${typeof payload.rationale === 'string' ? payload.rationale : ''}`; break
      case 'automatic_repair':
        text = payload.repair_target === 'shell' ? '前端专家调整页面布局，开发工程师更新交互后重新验收。'
          : '开发工程师根据诊断修复交互后重新验收。'
        if (payload.standard_components) text = '页面连续未通过验收，改用标准组件展示原始记录，再次验收。'
        break
      case 'task_redo_requested': text = '已请求重做相关节点及其后续依赖节点。'; break
      case 'run_paused': text = '本次协作已暂停，等待恢复。'; break
      case 'run_resumed': text = '本次协作已恢复，继续执行未完成节点。'; break
      case 'run_cancelled': text = '本次协作已取消，未完成任务已停止，记录保留用于复核。'; break
      case 'task_cancelled': text = '任务已取消，后续依赖节点不再派发。'; break
      case 'run_retried': text = '已重新排队，继续执行未完成节点。'; break
      case 'run_completed': text = '构建与验收通过，全部任务产出已归档，交付物就绪。'; break
      default: return
    }
    messages.push({ key: `coordinator-${event.seq}`, seq: event.seq, kind: 'coordinator', actor: 'sa',
      name: '协作协调器', role: '编排内核', time: clock(event.created_at),
      phase: event.type === 'plan_created' ? '任务编排' : event.type === 'run_completed' ? '交付' : '协作控制',
      text, details, status: event.type === 'run_completed' ? 'done' : 'info', keyPhase: true })
  })

  messages.sort((a, b) => a.seq - b.seq)
  return messages
}

