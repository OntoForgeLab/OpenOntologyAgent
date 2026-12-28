import type { Artifact, Conflict, ReplayData, RunEvent } from './api'

// A redo may replace just one proposal. Use the exact versions the reviewer saw.
export function assessedOffers(events: RunEvent[], artifacts: Artifact[] = []) {
  if (!Array.isArray(artifacts)) return []
  const created = [...events].reverse().find(e => e.type === 'artifact_created' && e.payload.artifact_id === 'mediation')
  const refs = created?.payload.source_refs
  if (!Array.isArray(refs)) return []
  return artifacts.filter(a => a && ['domain_plan', 'metric_plan'].includes(a.artifact_id)
    && refs.includes(`${a.artifact_id}:v${a.version}`) && typeof a.content?.objective === 'string')
}

export function preparationSummary(payload: RunEvent['payload']) {
  const fn = payload.function
  const summary = payload.summary
  if (!record(fn) || !record(summary)) return
  const info = String(fn.code) + ' · ' + String(fn.revision).slice(0, 10)
  const facts = 'gap' in summary
    ? [summary.site ? '模拟关闭' + String(summary.site) : '全部开放', '无障碍需求 ' + summary.need + ' 人',
       '可用 ' + summary.capacity + ' 个名额', '缺口 ' + summary.gap + ' 个']
    : Object.entries(summary).filter(([key]) => key !== 'carry_forward').map(([key, value]) =>
      key === 'candidate_count' ? '下游候选企业 ' + String(value) + ' 家' : key + ' ' + String(value))
  return {info, facts: facts.join(' · ')}
}

// A later redo can change the current status, but cannot change what the
// operator saw at the selected event.
export function decisionsAtCursor(events: RunEvent[], conflicts: Conflict[] = []): Conflict[] {
  for (let i = events.length - 1; i >= 0; --i) {
    const event = events[i]
    if (event.type === 'conflict_superseded' || event.type === 'offers_rejected') return []
    if (event.type !== 'conflict_decided') continue
    const record = conflicts.find(c => c.id === event.payload.conflict_id)
    return record?.decision ? [{ ...record, status: 'decided' }] : []
  }
  return []
}

const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

export function proposalCorrection(event?: RunEvent): string | undefined {
  if (event?.type !== 'model_request' || !['domain_plan', 'metric_plan'].includes(String(event.payload.task_id))) return
  const body = event.payload.body
  if (!record(body) || !Array.isArray(body.messages)) return
  const message = body.messages.find(item => record(item) && item.role === 'user')
  if (typeof message?.content !== 'string') return
  try {
    const input: unknown = JSON.parse(message.content)
    if (record(input) && typeof input.validation_error === 'string') return input.validation_error
  } catch {
    // A legacy or custom prompt can be plain text.
  }
}

export function readReplayFile(text: string): ReplayData {
  const data: unknown = JSON.parse(text)
  if (!record(data) || !record(data.run) || typeof data.run.id !== 'string' || !Array.isArray(data.events)) {
    throw new Error('请选择从任务中导出的回放 JSON')
  }
  for (const event of data.events) {
    if (!record(event) || !Number.isInteger(event.seq) || typeof event.type !== 'string'
      || typeof event.actor !== 'string' || typeof event.created_at !== 'string' || !record(event.payload)) {
      throw new Error('回放包含格式不完整的事件')
    }
  }
  if (data.events.some((event, i) => event.seq !== i + 1)) throw new Error('回放事件缺失或次序不连续，请重新导出。')
  if (data.manifest != null && (!record(data.manifest) || data.manifest.run_id !== data.run.id)) throw new Error('回放清单与任务编号不符')
  if (data.artifacts != null && (!Array.isArray(data.artifacts) || !data.artifacts.every(a => record(a)
    && typeof a.artifact_id === 'string' && Number.isInteger(a.version) && record(a.content)))) throw new Error('回放交付物格式有误')
  if (data.conflicts != null && (!Array.isArray(data.conflicts) || !data.conflicts.every(c => record(c)
    && typeof c.id === 'string' && typeof c.title === 'string' && Array.isArray(c.options)
    && c.options.every((o: unknown) => record(o) && typeof o.title === 'string')
    && (!c.changes || Array.isArray(c.changes) && c.changes.every(record))
    && (!c.decision || record(c.decision) && typeof c.decision.option_id === 'string')))) throw new Error('回放的方案与裁决记录无效')
  // Old exports did not always include collections. When supplied, ensure
  // each public version has one corresponding artifact event in this file.
  const created = new Set(data.events.filter(e => e.type === 'artifact_created')
    .map(e => JSON.stringify([e.payload.artifact_id,e.payload.version])))
  const seen = new Set<string>()
  if (Array.isArray(data.artifacts)) for (const item of data.artifacts) {
    const key = JSON.stringify([item.artifact_id,item.version])
    if (seen.has(key) || (created.size > 0 && !created.has(key))) throw new Error('交付物与回放中的版本记录不符')
    seen.add(key)
  }
  const team = data.run.team_snapshot
  if (team != null && (!record(team) || !Array.isArray(team.agents)
    || !team.agents.every(agent => record(agent) && typeof agent.id === 'string' && typeof agent.name === 'string'))) {
    throw new Error('回放中的团队记录无效')
  }
  return data as unknown as ReplayData
}

// Only expose versions and decisions witnessed by events up to the cursor.
// Runs and conflicts returned by the API also contain their final state.
export function replayAtCursor(events: RunEvent[], artifacts: Artifact[] = [], conflicts: Conflict[] = []) {
  const versions = new Set<string>()
  const visible = new Map<string, Conflict>()
  const originals = new Map(conflicts.map(c => [c.id, c]))
  for (const {type, payload} of events) {
    if (type === 'artifact_created') versions.add(JSON.stringify([payload.artifact_id, payload.version]))
    const id = String(payload.conflict_id ?? '')
    const original = originals.get(id)
    if (type === 'conflict_detected' && original) {
      // A later manual decision can append a new option.
      const options = original.options.filter(o => o.id !== 'manual_plan')
      visible.set(id, {...original, options, status:'open', decision:undefined})
    } else if (type === 'conflict_decided' && original?.decision && visible.has(id)) {
      const options = original.options.filter(o => o.id !== 'manual_plan')
      if (record(payload.amended) && payload.amended.id === 'manual_plan' && typeof payload.amended.title === 'string') {
        options.push(payload.amended as Conflict['options'][number])
      }
      visible.set(id, {...original, options, status:'decided'})
    } else if (type === 'conflict_superseded' || type === 'offers_rejected') {
      for (const [key, row] of visible) {
        if ((!id || key === id) && row.status !== 'superseded') visible.set(key, {...row, status:'superseded'})
      }
    }
  }
  return {
    artifacts: artifacts.filter(a => versions.has(JSON.stringify([a.artifact_id, a.version]))),
    conflicts: [...visible.values()],
  }
}
