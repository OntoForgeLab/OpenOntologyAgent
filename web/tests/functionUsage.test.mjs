import test from 'node:test'
import assert from 'node:assert/strict'
import {createUsageResolver} from '../src/functionUsage.ts'

const fn={code:'cap',revision:'digest',scene_id:'region'}
const other={...fn,revision:'other'}
const publication=(id,revision,ref)=>({id,revision,delivery:{validation:{function:ref}}})
const item=(id,revision,reference,scene='region')=>({id,scene_id:scene,scene_revision:revision,
  ...(reference ? {validation:{function:reference}} : {})})

test('current publication works without fetching individual tasks or snapshots; explicit run binding takes priority',async()=>{
  const resolver=createUsageResolver(()=>assert.fail('no network expected'))
  const runs=[item('matches','v2'),item('other','v2',other),item('custom','v1',fn),item('omitted',undefined)]
  const usage=await resolver.resolve(fn,[publication('region','v2',fn)],runs)
  assert.deepEqual(usage.related.map(run=>run.id),['matches','custom'])
  assert.equal(usage.active.length,1)
  assert.equal(usage.missing,1)
})

test('draft settings never override a published binding, and old revisions are fetched once across polls',async()=>{
  const requests=[]
  const resolver=createUsageResolver(async(id,revision)=>{
    requests.push([id,revision])
    return {scene:revision==='v1' ? {id,revision,delivery:{discussion:{function:fn}}} : publication(id,revision,other)}
  })
  const dirty={...publication('region','v2',fn),has_changes:true}
  const runs=[item('a','v1'),item('b','v1'),item('c','v2'),item('d','v1',null,'foreign')]
  const [result]=await Promise.all([resolver.resolve(fn,[dirty],runs),resolver.resolve(fn,[dirty],[...runs])])
  assert.deepEqual(result.related.map(run=>run.id),['a','b'])
  assert.equal(result.active.length,0)
  await resolver.resolve(fn,[dirty],[...runs,item('e','v1')])
  assert.deepEqual(requests,[['region','v2'],['region','v1']])
})

test('failed and mismatched snapshots remain distinct from absent bindings and can be retried independently',async()=>{
  const calls=[]
  let recovering=false
  const resolver=createUsageResolver(async(id,revision)=>{
    calls.push(revision)
    if (revision==='wrong' && !recovering) return {scene:publication(id,'different',fn)}
    if (revision==='unreachable' && !recovering) throw new Error('offline')
    return {scene:publication(id,revision,revision==='unrelated'?other:fn)}
  })
  const runs=[item('a','wrong'),item('b','unreachable'),item('c','unreachable'),item('d','unrelated')]
  const result=await resolver.resolve(fn,[],runs)
  assert.equal(result.related.length,0)
  assert.equal(result.failures.length,2)
  assert.equal(result.unavailable,3)
  await resolver.resolve(fn,[],runs)
  assert.equal(calls.length,3)
  recovering=true
  resolver.retry()
  const recovered=await resolver.resolve(fn,[],runs)
  assert.deepEqual(recovered.related.map(r=>r.id),['a','b','c'])
  assert.deepEqual(calls,['wrong','unreachable','unrelated','wrong','unreachable'])
})

test('publication lookup is scoped by both scene and revision for shared functions',async()=>{
  const resolver=createUsageResolver(async(id,revision)=>({scene:publication(id,revision,id==='region'?fn:other)}))
  const result=await resolver.resolve({...fn,scene_id:undefined},[],[item('one','old'),item('two','old',null,'other')])
  assert.deepEqual(result.related.map(run=>run.id),['one'])
})
