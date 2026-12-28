import type { DecisionMode, FunctionInputs, Run, Scene } from './api'
import type { Layer } from './applicationBridge'

export type TaskSeed = {
  requirement:string
  mode:DecisionMode
  discuss:boolean
  inputs:FunctionInputs
  notice:string
}

// Copy only editable, public conditions into the normal review form. A case
// does not confer access to a historic profile or replay a decision.
export function taskFromCase(run:Run, current:Scene, view:Layer):TaskSeed {
  if (run.scene_id!==current.id || !current.revision || run.status!=='completed') throw new Error('未找到该应用对应的已发布场景。')
  const same=Boolean(run.scene_revision && current.revision===run.scene_revision)
  const inputs:FunctionInputs={}
  let notice='沿用案例需求和协商方式。新任务使用当前发布的团队与工作台默认模型。'
  if(!same) {
    notice='场景已更新，仅复制案例需求。请重新核对当前版本的规则、条件和协商方式。'
  } else if(current.kind==='resource-dispatch') {
    const source=view.simulation ?? run.function_inputs ?? {}
    for (const key of ['budget','delay_minutes'] as const) {
      const n=source[key]
      if(typeof n==='number' && Number.isInteger(n) && n>=0 && n<=(key==='budget'?100000000:1440))inputs[key]=n
    }
    for (const key of ['closed_hubs','closed_lanes'] as const) {
      const value=source[key]
      if(Array.isArray(value)&&value.length&&value.length<=(key==='closed_hubs'?30:1200)
        && value.every(item=>typeof item==='string'&&/^[a-zA-Z][a-zA-Z0-9_-]{0,62}$/.test(item)))inputs[key]=[...new Set(value)]
    }
    notice+=(view.simulation?'已带入当前试算的停用、延误和预算条件。':'已带入原任务的公开调度条件。')+'名单和固定去向由新任务重新核验，不会自动沿用。'
  } else if(view.assumptions) {
    notice+='成本敏感性假设只用于当前应用，请把需要讨论的假设写入需求。'
  } else if(Object.keys(run.function_inputs ?? {}).length) {
    notice+='请重新填写该场景的本轮条件。'
  }
  const discuss=same&&run.discuss===true
  const mode=discuss && (run.decision_mode==='rule'||run.decision_mode==='vote') ? run.decision_mode : 'human'
  return {requirement:run.requirement,mode,discuss,inputs,notice}
}
