import type { Run, RoutingSettings, Strategy } from './api'

export type RoleModels = Record<string, string>

// Keep explicit overrides only for the team that will actually execute the run.
// An empty override means "use the run default" and is never sent to the API.
export function selectedRoleModels(bindings: RoleModels, roleIds?: string[]) {
  const members = new Set(roleIds ?? [])
  return Object.fromEntries(Object.entries(bindings)
    .filter(([role, model]) => members.has(role) && Boolean(model)))
}

export function roleModel(run: Pick<Run, 'model_profile' | 'role_model_profiles' | 'task_states'>, role: string, taskId?: string) {
  const actual = taskId ? run.task_states?.find(state => state.task_id === taskId)?.model_profile : undefined
  return actual ?? run.role_model_profiles?.[role] ?? run.model_profile
}

export const strategyNames: Record<Strategy,string> = {
  smart:'智能调度', unified:'统一模型', custom:'自定义',
}

export function policyName(policy: string) {
  const [mode] = policy.split('-')
  if (mode === 'demo') return strategyNames.smart
  return strategyNames[mode as Strategy] ?? policy
}

export function strategyInput(settings: RoutingSettings, roles?: string[]) {
  const {default_mode:mode, version, unified_model, custom} = settings
  return {
    model_strategy:mode, strategy_version:version,
    ...(mode === 'unified' && unified_model ? {unified_model} : {}),
    ...(mode === 'custom' ? {role_models:selectedRoleModels(custom, roles)} : {}),
  }
}

export function updateChain(chains: RoutingSettings['chains'], role: string, index: number, id: string) {
  const updated = {...chains}
  const chain = [...(chains[role] ?? [])]
  if (id) {
    const previous = chain.indexOf(id)
    if (previous >= 0) {
      if (index >= chain.length) return updated
      chain[previous] = chain[index]
    }
    chain[index] = id
  }
  else if (index === 0) chain.length = 0
  else chain.splice(index, 1)
  if (chain.length) updated[role] = chain
  else delete updated[role]
  return updated
}
