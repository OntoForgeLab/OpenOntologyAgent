import type { FunctionRef, Scene } from './api'

export function checkRef(scene?: Scene) {
  return scene?.delivery?.validation?.function ?? scene?.delivery?.discussion?.function
}

// Removing optional deliberation must not discard the pinned validator of an
// earlier publication. The upgrade only occurs when editing the configuration.
export function withValidation(scene: Scene, ref: FunctionRef | undefined, discuss: boolean): Scene {
  if (!scene.delivery) return scene
  const {topic, criteria} = scene.delivery.discussion ?? {}
  const validation = ref ? {function:{code:ref.code, revision:ref.revision}} : undefined
  const discussion = discuss ? {topic, criteria} : undefined
  return {...scene, delivery:{...scene.delivery, validation, discussion}}
}

const sourceNames: Record<string,string> = {
  template:'沿用领域模型',dataset:'沿用数据快照',scene:'场景自定义',disabled:'已明确停用',
  legacy:'历史配置',none:'未配置',inherit:'自动继承',
}
export function ruleSource(scene: Pick<Scene,'business_rules'|'business_rules_source'>) {
  return sourceNames[scene.business_rules_source ?? ''] ??
    (scene.business_rules === '' ? '空白说明' : scene.business_rules ? '旧版本未记录来源' : '无规则说明')
}

export function changedSettings(draft: Scene, publication: Scene) {
  const groups: Record<string, (s:Scene)=>unknown> = {
    场景说明:s=>[s.name,s.summary,s.delivery?.requirement], 规则:s=>[s.business_rules,s.business_rules_source],
    数据:s=>[s.data_snapshot,s.model_ids,s.metric_ids], 必检函数:checkRef, 方案协商:s=>s.delivery?.discussion,
    团队:s=>[s.team_id,s.delivery?.team,s.delivery?.agents], 验收:s=>[s.delivery?.workspace,s.delivery?.acceptance],
    分配规则:s=>s.delivery?.dispatch, 展示与问答:s=>s.delivery?.experience,
  }
  return Object.entries(groups).filter(([,read]) => JSON.stringify(read(draft)) !== JSON.stringify(read(publication))).map(([k]) => k)
}
