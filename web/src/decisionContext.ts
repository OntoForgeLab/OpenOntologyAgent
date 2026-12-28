import type { Conflict } from './api'

type Review = Record<string,unknown> | undefined
type Option = Conflict['options'][number]

export function decisionContext(conflict:Conflict, review:Review) {
  const confirmation = review?.requires_confirmation === true && review.conflict === false
  const proposals = conflict.options.filter(o => o.id !== 'manual_plan')
  const preferred = proposals.find(o=>o.id===review?.preferred) ?? proposals[0]
  const initial = preferred?.assignments
  const identical = confirmation && proposals.length > 1 && !!initial && proposals.every(({assignments}) =>
    assignments && Object.keys(assignments).length === Object.keys(initial).length
    && Object.entries(initial).every(([id,destination])=>assignments[id]===destination))
  return {confirmation, identical, preferred, proposals:identical ? [preferred] : proposals}
}

export function assignmentDiff(previous:Option, candidate:Option) {
  const before = previous.assignments, after = candidate.assignments
  if (!before || !after) return []
  const old = new Map(previous.rows?.map(r=>[r.id,r]))
  const next = new Map(candidate.rows?.map(r=>[r.id,r]))
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter(key=>before[key]!==after[key])
    .map(key=>({key, name:next.get(key)?.name ?? old.get(key)?.name ?? key,
      from: old.get(key)?.destination ?? before[key] ?? '未分配',
      to:next.get(key)?.destination ?? after[key] ?? '未分配'}))
}

export function confirmationEvents(events: {type:string; seq:number; payload:Record<string,unknown>}[]) {
  let pending = false
  const confirmations = new Set<number>()
  for (const event of events) {
    if (event.type === 'offers_assessed') pending = event.payload.requires_confirmation === true && event.payload.conflict === false
    if (pending && ['conflict_detected','conflict_decided'].includes(event.type)) confirmations.add(event.seq)
    if (['conflict_superseded','offers_rejected','conflict_decided'].includes(event.type)) pending = false
  }
  return confirmations
}
