import type { FunctionDraftInput, FunctionField, FunctionInputs, FunctionRef, OntologyFunction, Run, Scene } from './api'

export type FunctionForm = FunctionDraftInput & {code:string}

export function functionHref(ref:FunctionRef, pin = true) {
  return '#ontology/functions/' + encodeURIComponent(ref.code) +
    (pin && ref.revision ? '/' + encodeURIComponent(ref.revision) : '')
}

export function functionKey(ref?:FunctionRef) {
  return ref ? ref.code + '@' + ref.revision : undefined
}

export function publishedForScene(rows:OntologyFunction[], scene:{id:string;kind:string}) {
  return rows.filter(fn => fn.status === 'published' && fn.capability === scene.kind &&
    (fn.origin === 'user' ? fn.scene_id === scene.id : !fn.scene_id || fn.scene_id === scene.id))
}

export function groupFunctions(rows:OntologyFunction[]) {
  const byCode = new Map<string,OntologyFunction[]>()
  for (const fn of rows) {
    const group = byCode.get(fn.code) ?? []
    group.push(fn)
    byCode.set(fn.code,group)
  }
  const weight = (fn:OntologyFunction) => fn.status === 'draft' ? 2 : fn.origin === 'archive' ? 0 : 1
  for (const versions of byCode.values()) {
    versions.sort((a,b) => weight(b)-weight(a) || (b.version ?? 0)-(a.version ?? 0))
  }
  return byCode
}

export function baseFunction(rows:OntologyFunction[], scene?:Scene, ref?:FunctionRef) {
  if (!scene) return
  const candidates = publishedForScene(rows,scene).filter(fn => fn.origin !== 'user')
  if (ref) return candidates.find(fn => functionKey(fn) === functionKey(ref))
  return candidates.find(fn => fn.mandatory && fn.origin !== 'archive')
}

export function editableFields(fn:OntologyFunction, base?:OntologyFunction) {
  const inherited = new Set(base?.input_fields?.map(field=>field.code))
  return fn.input_fields?.filter(field => !inherited.has(field.code)) ?? []
}

export function starterCode(name:string) {
  return `def ${name || 'check_plan'}(snapshot: dict, arguments: dict) -> dict:
    if arguments['operation'] == 'prepare':
        return {'result': {'facts': {}, 'instructions': '请根据业务规则核验方案。'}}
    proposal = arguments.get('proposal', {})
    if not proposal:
        raise ValueError('请提供待核验方案')
    return {'result': {'字段数': len(proposal)}}`
}

export function functionForm(sceneId:string, fn?:OntologyFunction, base?:OntologyFunction):FunctionForm {
  return {scene_id:fn?.scene_id ?? sceneId,code:fn?.code ?? '',version:fn?.version ?? 0,
    name:fn?.name ?? '',description:fn?.description ?? '',content:fn?.content ?? starterCode(''),
    input_fields:fn ? editableFields(fn,base) : [],dependencies:fn?.dependencies ?? {}}
}

export function formError(form:FunctionForm, inherited:FunctionField[] = []) {
  const identifier = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/
  if (!form.scene_id) return '请选择已发布的业务场景。'
  if (!identifier.test(form.code)) return '函数编码须用字母或下划线开头，仅支持字母、数字和下划线，最多 64 位。'
  if (!form.name.trim()) return '请填写函数名称。'
  if ([...form.name].length>120 || [...form.description].length>4000) return '名称最多 120 字，说明最多 4,000 字。'
  if (!form.content.trim()) return '请填写函数源码。'
  if (new TextEncoder().encode(form.content).length > 32768) return '函数源码不能超过 32 KiB。'
  if ((form.input_fields?.length ?? 0) + inherited.length > 32) return '现场参数连同内置参数最多 32 项。'
  const used = new Set(['operation','proposal','plans','snapshot','function','revision','function_ref','constructor','prototype',...inherited.map(field => field.code)])
  for (const field of form.input_fields ?? []) {
    if (!field.label.trim() || [...field.label].length>96) return '请填写不超过 96 字的参数名称。'
    if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(field.code)) return '参数编码须以字母开头，仅支持字母、数字和下划线，最多 64 位。'
    if (used.has(field.code)) return '参数 ' + field.code + ' 重复或已被占用。'
    if (['object','object_list'].includes(field.type) && !field.object_type) return '请为 ' + field.label + ' 选择对象类型。'
    used.add(field.code)
  }
  return ''
}

export function trialInputError(fields:FunctionField[], inputs:FunctionInputs) {
  for (const field of fields) {
    const value = inputs[field.code]
    if (value == null || value === '' || (Array.isArray(value) && !value.length)) {
      if (field.required) return '请填写' + field.label + '。'
      continue
    }
    if (field.type === 'integer' && !Number.isSafeInteger(value)) return field.label + '须为整数。'
    if (field.type === 'number' && !Number.isFinite(value)) return field.label + '须为数字。'
  }
  return ''
}

export function proposalFromText(value:string):Record<string,unknown> {
  let proposal
  try { proposal=JSON.parse(value) }
  catch { throw new Error('待核验方案的 JSON 格式有误。') }
  if (!proposal || Array.isArray(proposal) || typeof proposal !== 'object') throw new Error('待核验方案须为 JSON 对象。')
  if (!Object.keys(proposal).length || Object.hasOwn(proposal,'preferred')) throw new Error('请填写具体专家提案，不能使用空对象或评审意见。')
  return proposal
}

export function trialInputs(args?:Record<string,unknown>, fields?:FunctionField[]) {
  return Object.fromEntries((fields ?? []).filter(field => !field.hidden && args?.[field.code] != null)
    .map(field => [field.code,args![field.code]])) as FunctionInputs
}

export function sameConditions(args:Record<string,unknown>|undefined, inputs:FunctionInputs, fields:FunctionField[]) {
  if (!args) return false
  const prepared = trialInputs(args, fields)
  return fields.every(field=>JSON.stringify(prepared[field.code]) === JSON.stringify(inputs[field.code]))
}

// The service serialises maps in key order. Preserve list order but ignore JSON object key order.
function sortedJSON(value:unknown) {
  return JSON.stringify(value,(_,item)=>item && typeof item==='object' && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])) : item)
}

export function trialState(fn:OntologyFunction, revision:string, inputs:FunctionInputs, proposal:string) {
  const prepare = fn.trials?.prepare, validate = fn.trials?.validate
  const fields = fn.input_fields ?? []
  const prepared = Boolean(prepare?.passed && revision && prepare.scene_revision===revision && sameConditions(prepare.arguments, inputs, fields))
  let matches = false
  if (validate?.arguments.proposal) {
    try { matches = sortedJSON(validate.arguments.proposal)===sortedJSON(proposalFromText(proposal)) }
    catch { /* The editor may still contain a partial proposal. */ }
  }
  return {prepared, validated:Boolean(prepared && validate?.passed && validate.scene_revision===revision &&
    sameConditions(validate.arguments, inputs, fields) && matches)}
}

export function runProposal(run:Run) {
  const decided = run.conflicts?.find(c=>c.status==='decided' && c.decision)
  const option = decided?.options.find(o=>o.id===decided.decision?.option_id)
  if (option?.assignments) return {assignments:option.assignments}
  const plan = run.artifacts?.filter(a=>a.artifact_id==='domain_plan').at(-1)?.content
  if (plan?.assignments) return {assignments:plan.assignments}
  if (plan?.proposal && typeof plan.proposal==='object') return plan.proposal
  if (plan?.title) return Object.fromEntries(['title','objective','rationale','risk'].filter(key=>typeof plan[key]==='string').map(key=>[key,plan[key]]))
}
