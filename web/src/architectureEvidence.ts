import type { RunEvent } from './api'

type BusinessObject = { id: string; name: string; type: string }
type Neighbour = BusinessObject & { relation: string; date?: string; phase?: string }

export interface ArchitectureEvidence {
  actor: string
  anchor: BusinessObject
  related: Neighbour[]
  seq: { dispatch: number; query: number; linked: number; returned: number }
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function readRelations(result: Record<string, unknown>, anchorId: string) {
  if (!Array.isArray(result.objects) || !Array.isArray(result.links)) return
  const rows = new Map<string, BusinessObject & { properties: Record<string, unknown> }>()
  for (const raw of result.objects) {
    const { id, name, type, properties } = record(raw)
    if (typeof id === 'string' && typeof name === 'string' && typeof type === 'string') {
      rows.set(id, { id, name, type, properties: record(properties) })
    }
  }
  const anchor = rows.get(anchorId)
  if (!anchor) return
  const related: Neighbour[] = []
  for (const raw of result.links) {
    const link = record(raw)
    const otherId = link.source === anchorId ? link.target : link.target === anchorId ? link.source : undefined
    const neighbour = typeof otherId === 'string' ? rows.get(otherId) : undefined
    if (!neighbour || typeof link.type !== 'string') continue
    const { id, name, type, properties } = neighbour
    const date = typeof properties.date === 'string' ? properties.date : undefined
    const phase = typeof properties.phase === 'string' ? properties.phase : undefined
    related.push({ id, name, type, relation: link.type, date, phase })
  }
  if (!related.length) return
  return { anchor: { id: anchor.id, name: anchor.name, type: anchor.type }, related }
}

export function readArchitectureEvidence(events: RunEvent[]): ArchitectureEvidence | undefined {
  // Agent requests, MCP calls and their responses can interleave between parallel tasks.
  const ordered = [...events].sort((a, b) => a.seq - b.seq)
  const requests = ordered.filter(event => event.type === 'a2a_message' && event.payload.direction === 'request').reverse()
  const preferred = requests.filter(event => event.payload.task_id === 'objects')
  for (const dispatch of [...preferred, ...requests.filter(event => event.payload.task_id !== 'objects')]) {
    const { task_id, message_id } = dispatch.payload
    if (typeof task_id !== 'string' || !task_id.trim() || typeof message_id !== 'string' || !message_id.trim() || !dispatch.actor?.trim()) continue
    const actorEvents = ordered.filter(event => event.seq > dispatch.seq && event.actor === dispatch.actor && event.payload.task_id === task_id)
    // MCP events have no message ID. A new request on the same task makes a later response ambiguous.
    const returned = actorEvents.find(event => event.type === 'a2a_message'
      && (event.payload.direction === 'request' || event.payload.direction === 'response'))
    if (!returned || returned.payload.direction !== 'response' || returned.payload.message_id !== message_id
      || returned.payload.state !== 'completed') continue
    let query: RunEvent | undefined
    for (const event of actorEvents) {
      if (event.seq >= returned.seq) break
      if (event.payload.tool !== 'ontology_get_related') continue
      if (event.type === 'mcp_call') query = event
      if (event.type !== 'mcp_result' || !query) continue
      const anchorId = record(query.payload.arguments).object_id
      const data = event.payload.ok === true && typeof anchorId === 'string'
        ? readRelations(record(event.payload.result), anchorId) : undefined
      if (data) return {
        actor: dispatch.actor, ...data,
        seq: { dispatch: dispatch.seq, query: query.seq, linked: event.seq, returned: returned.seq },
      }
      query = undefined
    }
  }
}
