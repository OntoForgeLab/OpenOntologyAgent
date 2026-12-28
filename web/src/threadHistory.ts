import type { Run } from './api'

export function canContinue(status: string) {
  return ['completed', 'failed', 'paused', 'stopped', 'cancelled'].includes(status)
}

export function lastActive(run: Run) {
  return Math.max(Date.parse(run.last_message_at ?? '') || 0, Date.parse(run.updated_at) || 0, Date.parse(run.created_at) || 0)
}

// One entry per conversation, including iterations started from an earlier version.
function families(runs: Run[]) {
  const byId = new Map(runs.map(run => [run.id, run]))
  const roots = new Map<string, string>()
  const groups = new Map<string, Run[]>()
  for (const run of runs) {
    let node = run
    const path = new Set<string>()
    while (!roots.has(node.id) && !path.has(node.id)) {
      path.add(node.id)
      const parent = node.parent_run_id && byId.get(node.parent_run_id)
      if (!parent) break
      node = parent
    }
    const root = roots.get(node.id) ?? node.id
    path.forEach(id => roots.set(id, root))
    if (!groups.has(root)) groups.set(root, [])
    groups.get(root)!.push(run)
  }
  return { byId, roots, groups }
}

export function recentThreads(runs: Run[], selectedId: string) {
  const { byId, roots, groups } = families(runs)
  return Array.from(groups, ([id, versions]) => {
    const run = versions.reduce((a, b) => lastActive(b) > lastActive(a) ? b : a)
    const title = byId.get(id)?.requirement || run.requirement || run.id
    return { run, title, active: roots.get(selectedId) === id, count: versions.length }
  }).sort((a, b) => lastActive(b.run) - lastActive(a.run)).slice(0, 8)
}

export function versionsFor(runs: Run[], current: Run) {
  const { roots, groups } = families([current, ...runs.filter(run => run.id !== current.id)])
  return groups.get(roots.get(current.id)!)!.sort((a, b) =>
    Date.parse(a.created_at) - Date.parse(b.created_at) || a.id.localeCompare(b.id))
}
