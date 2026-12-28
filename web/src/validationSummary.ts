import type { Artifact, FunctionRef, Run, RunEvent } from './api'

type ObjectMap = Record<string,unknown>
const record = (value:unknown):value is ObjectMap => Boolean(value) && typeof value==='object' && !Array.isArray(value)
const isRef = (value:unknown):value is FunctionRef =>
  record(value) && typeof value.code==='string' && typeof value.revision==='string'

// These fields belong to the platform's standard result contract. Only additional
// keys are eligible as the custom calculation shown next to the application.
const standardFields = new Set(['rows','served','waiting','summary','verified','assignments','title','rationale','risk','objective',
  'preferred','reason','conflict','id','producer','proposer','decision','function','validation','revision','result','violation'])

function qualityResult(run:Run,events:RunEvent[],matches:(value:unknown)=>boolean,report?:ObjectMap) {
  const history = [...events].reverse()
  const verified = history.find(e=>e.type==='delivery_verified')
  if (!verified || verified.payload.scene_revision!==run.scene_revision || !matches(verified.payload.function)) return
  if (report) {
    const proof=report.verification
    if (report.ok!==true || !record(proof) || !matches(proof.function) || proof.scene_revision!==run.scene_revision ||
      proof.option_id!==verified.payload.option_id || proof.sha256!==verified.payload.sha256) return
  }
  const quality = (e:RunEvent) => e.payload.task_id==='quality' && e.payload.tool==='ontology_run_function'
  const response=history.find(e=>e.seq<verified.seq && e.type==='mcp_result' && quality(e))
  const result=response?.payload.result
  if (!response || response.payload.ok!==true || !record(result) || result.violation || !record(result.result) ||
    !matches(result.function) || !response.payload.call_id) return
  const call=history.find(e=>e.seq<response.seq && e.type==='mcp_call' && quality(e) && e.payload.call_id===response.payload.call_id)
  const args=call?.payload.arguments
  if (!call || !matches(call.payload.function) || !record(args) || args.scene_id!==run.scene_id || args.revision!==run.scene_revision ||
    !record(args.arguments) || args.arguments.operation!=='validate') return
  const outputs = Object.entries(result.result).filter(([key])=>!standardFields.has(key))
    .map(([label,value])=>({label,value}))
  return {seq:response.seq,outputs}
}

function objectLabels(events:RunEvent[],sceneId:string) {
  const names=new Map<string,string>()
  for (const {type,payload} of events) {
    if (type!=='mcp_result' || payload.ok!==true || !record(payload.result) || !Array.isArray(payload.result.objects)) continue
    for (const item of payload.result.objects) {
      if (record(item) && item.scene_id===sceneId && typeof item.id==='string' && typeof item.name==='string' && item.name) names.set(item.id,item.name)
    }
  }
  return names
}

export function validationSummary(run:Run,artifacts:Artifact[],events:RunEvent[]) {
  const latest = (id:string) => artifacts.filter(a=>a.artifact_id===id).at(-1)?.content
  const manifest=latest('AgentManifest')
  const fn=manifest?.function_definition
  if (!record(fn) || fn.origin!=='user' || !isRef(fn) || fn.scene_id!==run.scene_id ||
    !run.scene_revision || manifest?.scene_revision!==run.scene_revision) return
  const matches=(value:unknown) => isRef(value) && value.code===fn.code && value.revision===fn.revision
  if (!matches(run.validation?.function) || (record(manifest.validation) && !matches(manifest.validation.function))) return
  const names=objectLabels(events,run.scene_id)
  const fields=Array.isArray(fn.input_fields) ? fn.input_fields.filter(record) : []
  const labels:Record<string,string> = {}
  const values = run.function_inputs ?? (record(manifest.function_inputs) ? manifest.function_inputs : {})
  const inputs = Object.entries(values).flatMap(([code,value])=>{
    const field=fields.find(f=>f.code===code)
    const label=typeof field?.label==='string' && field.label ? field.label : code
    labels[code]=label
    if (field?.hidden) return []
    const name=(id:unknown)=>typeof id==='string' ? names.get(id) ?? id : id
    const display=field?.type==='object_list' && Array.isArray(value) ? value.map(name).join('、') :
      field?.type==='object' ? name(value) : value
    return [{label,value:display}]
  })
  return {
    ref:{code:fn.code,revision:fn.revision}, name:typeof fn.name==='string' ? fn.name : fn.code,
    version:typeof fn.version==='number' ? fn.version : undefined,
    base:isRef(fn.base_function) ? fn.base_function : undefined,
    labels,inputs,quality:qualityResult(run,events,matches,latest('quality') ?? latest('TestReport')),
  }
}
