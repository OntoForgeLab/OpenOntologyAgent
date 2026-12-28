import type { MatchConstraint, OntologyModel, OntologyField, Experience } from './api'

export const comparisons = {
  requires: '要求时必须具备', equals: '相同', lte: '需求值 ≤ 供给值', gte: '需求值 ≥ 供给值',
} as const
export const numeric = (f: OntologyField) => ['number', 'int', 'integer'].includes(f.type)
export const fieldName = (f: OntologyField) => (f.label || f.name) + (f.unit ? '（' + f.unit + '）' : '')

export function dispatchFields(models: OntologyModel[]) {
  const fields = (id: string) => models.flatMap(m => m.objects).find(t => t.id === id)?.fields ?? []
  const jobs = fields('job'), hubs = fields('hub')
  function pairs(operator: MatchConstraint['operator']) {
    return jobs.flatMap(job => hubs.filter(hub => {
      if (operator === 'requires') return job.type === 'boolean' && hub.type === 'boolean'
      if (operator === 'equals') return job.type === hub.type
      return numeric(job) && numeric(hub)
    }).map(hub => ({job, hub})))
  }
  return {jobs, hubs, pairs}
}

export type Walk = NonNullable<Experience['walks']>[number]
export function walkSteps(models: OntologyModel[], start: string) {
  const name = (id: string) => models.flatMap(m => m.objects).find(o => o.id === id)?.name ?? id
  return models.flatMap(m => m.links).flatMap(l => [
    ...(l.source === start ? [{key:l.id, label:l.name + ' → ' + name(l.target), to:l.target}] : []),
    ...(l.target === start ? [{key:'^' + l.id, label:'逆向 ' + l.name + ' → ' + name(l.source), to:l.source}] : []),
  ])
}

export function walkLabels(models: OntologyModel[], walk: Walk) {
  let from = walk.start
  const start = models.flatMap(m => m.objects).find(o => o.id === from)?.name ?? from
  return [start, ...walk.path.map(key => {
    const step = walkSteps(models, from).find(s => s.key === key)
    from = step?.to ?? ''
    return step?.label ?? key
  })]
}
