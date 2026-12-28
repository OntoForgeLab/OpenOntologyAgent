import type { FunctionRef, OntologyFunction, Run, Scene, SceneSnapshot } from './api'
import { checkRef } from './configuration.ts'

type Publication = {id:string;revision:string;ref?:FunctionRef;failed?:boolean}
type Load = (id:string,revision:string)=>Promise<SceneSnapshot>
const pin=(id:string,revision:string)=>id+'@'+revision

// The run index intentionally omits validation. Resolve immutable publications once
// across equivalent polls, retaining only the binding (never the snapshot data).
export function createUsageResolver(load:Load) {
  const cache = new Map<string,Promise<Publication>>()
  const failed = new Set<string>()
  function lookup(id:string,revision:string) {
    const key=pin(id,revision)
    let pending=cache.get(key)
    if (!pending) {
      pending=load(id,revision).then(({scene})=>{
        if (scene.id!==id || scene.revision!==revision) throw new Error('快照版本不符')
        return {id,revision,ref:checkRef(scene)}
      }).catch(()=>{
        failed.add(key)
        return {id,revision,failed:true}
      })
      cache.set(key,pending)
    }
    return pending
  }
  function retry() {
    for (const key of failed) cache.delete(key)
    failed.clear()
  }
  async function resolve(fn:OntologyFunction,scenes:Scene[],runs:Run[]) {
    const matches=(ref?:FunctionRef)=>ref?.code===fn.code && ref.revision===fn.revision
    const relevant=(id:string)=>!fn.scene_id || fn.scene_id===id
    const publications=new Map<string,Promise<Publication>>()
    const candidates=scenes.filter(s=>relevant(s.id))
    for (const scene of candidates) {
      const {id,revision}=scene
      if (!revision) continue
      // With pending edits, the catalogue carries draft settings and the hash
      // of the published scene. Only the pinned snapshot has the correct pair.
      publications.set(pin(id,revision),scene.has_changes || !scene.delivery
        ? lookup(id,revision) : Promise.resolve({id,revision,ref:checkRef(scene)}))
    }
    for (const {scene_id:id,scene_revision:revision,validation} of runs) {
      if (validation?.function || !relevant(id) || !revision || publications.has(pin(id,revision))) continue
      publications.set(pin(id,revision),lookup(id,revision))
    }
    const records=await Promise.all(publications.values())
    const versions=new Map(records.map(item=>[pin(item.id,item.revision),item]))
    const active=candidates.filter(s=>s.revision && matches(versions.get(pin(s.id,s.revision))?.ref))
    const unresolved=candidates.filter(s=>s.revision && versions.get(pin(s.id,s.revision))?.failed)
    let missing=0, unavailable=0
    const related=runs.filter(run=>{
      if (run.validation?.function) return matches(run.validation.function)
      if (!relevant(run.scene_id)) return false
      if (!run.scene_revision) {missing++; return false}
      const publication=versions.get(pin(run.scene_id,run.scene_revision))
      if (publication?.failed) {unavailable++; return false}
      return matches(publication?.ref)
    })
    return {active,unresolved,related,unavailable,missing,failures:records.filter(item=>item.failed)}
  }
  return {resolve,retry}
}
