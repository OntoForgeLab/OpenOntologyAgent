import assert from 'node:assert/strict'
import test from 'node:test'
import {
  baseFunction, editableFields, formError, functionForm, functionHref, functionKey, groupFunctions,
  proposalFromText, publishedForScene, runProposal, sameConditions, trialInputError, trialInputs, trialState,
} from '../src/functionDraft.ts'

const scene={id:'sample',kind:'assign'}
const fields=[
  {code:'closed',type:'object_list',object_type:'site',label:'停用点'},
  {code:'locked',type:'mapping',label:'原方案',hidden:true},
]
const base={code:'basic',revision:'11',origin:'registry',status:'published',capability:scene.kind,mandatory:true,input_fields:fields}
const extra={code:'limit',type:'integer',label:'上限'}
const published={...base,code:'limit_check',origin:'user',version:1,scene_id:'sample',name:'测试上限',
  base_function:{code:base.code,revision:base.revision},input_fields:[...fields,extra],content:'def limit_check(): pass'}
const draft={...published,version:2,revision:'22',status:'draft'}

test('published options are scoped to the selected scene and distinguish code even with the same digest',()=>{
  const functions=[base,published,draft,{...published,scene_id:'copy',revision:'33'}]
  assert.deepEqual(publishedForScene(functions,scene),[base,published])
  assert.deepEqual(publishedForScene(functions,{...scene,id:'new'}),[base])
  assert.deepEqual(publishedForScene(functions,{...scene,kind:'different'}),[])
  assert.notEqual(functionKey(base),functionKey(published))
  assert.equal(functionHref(published),'#ontology/functions/limit_check/11')
  assert.equal(functionHref(draft,false),'#ontology/functions/limit_check')
})

test('draft, compiled version and immutable history each keep their appropriate order',()=>{
  const old={...base,origin:'archive',revision:'00'}
  const groups=groupFunctions([old,published,base,draft])
  assert.deepEqual(groups.get('basic'),[base,old])
  assert.deepEqual(groups.get('limit_check'),[draft,published])
  assert.equal(baseFunction([old,base,published],scene),base)
  assert.equal(baseFunction([old,base,published],scene,old),old)
  assert.deepEqual(editableFields(published,base),[extra])
  const form=functionForm('other',draft,base)
  assert.equal(form.scene_id,'sample')
  assert.equal(form.version,2)
  assert.deepEqual(form.input_fields,[extra])
  assert.equal(Object.hasOwn(form,'trials'),false)
  assert.equal(formError(form,base.input_fields),'')
})

test('parameters reject inherited, duplicate, reserved names and missing object types',()=>{
  const form=functionForm('sample',published,base)
  for (const code of ['_hidden','proposal','prototype','constructor','revision','locked','closed','limit','x.y']) {
    assert.ok(formError({...form,input_fields:[extra,{...extra,code}]},fields))
  }
  assert.ok(formError({...form,input_fields:[{...extra,type:'object'}]}))
  assert.equal(formError({...form,input_fields:[{...extra,type:'object',object_type:'site'}]}),'')
})

test('trial readiness requires the same snapshot, conditions and proposal, regardless of JSON property order',()=>{
  const inputs={closed:['s1'],limit:3}
  const proposal={assignments:{a:'a',b:'b'}}
  const prepare={scene_revision:'aa',passed:true,arguments:{...inputs,operation:'prepare'}}
  const validate={...prepare,arguments:{...inputs,operation:'validate',proposal}}
  const fn={...draft,trials:{prepare,validate}}
  const reordered='{"assignments":{"b":"b","a":"a"}}'
  assert.deepEqual(trialState(fn,'aa',inputs,reordered),{prepared:true,validated:true})
  assert.deepEqual(trialState(fn,'aa',inputs,'{"assignments":{}}'),{prepared:true,validated:false})
  assert.equal(trialState(fn,'aa',{...inputs,limit:2},reordered).prepared,false)
  assert.equal(trialState(fn,'bb',inputs,reordered).validated,false)
  assert.equal(trialState(fn,'aa',inputs,'{').validated,false)
  assert.equal(trialState({...fn,trials:{prepare,validate:{...validate,passed:false}}},'aa',inputs,reordered).validated,false)
  assert.equal(trialState({...fn,trials:{prepare}},'aa',inputs,reordered).validated,false)
  assert.equal(sameConditions(undefined,{},[]),false)
})

test('zero and false survive import while hidden, unknown and operation fields do not',()=>{
  const visible=[...fields,extra,{code:'urgent',type:'boolean',label:'紧急',required:true}]
  const inputs=trialInputs({locked:{a:'b'},other:'x',urgent:false,limit:0,operation:'prepare'},visible)
  assert.deepEqual(inputs,{urgent:false,limit:0})
  assert.equal(trialInputError(visible,inputs),'')
  assert.ok(trialInputError(visible,{limit:0}))
  assert.ok(trialInputError(visible,{urgent:false,limit:1.5}))
  for(const invalid of ['{','null','[]','{}','{"preferred":"left"}']) assert.throws(()=>proposalFromText(invalid))
})

test('sample reuse prefers approved amendments and falls back to the latest expert proposal',()=>{
  const run={artifacts:[{artifact_id:'domain_plan',content:{assignments:{a:'b'}}}]}
  assert.deepEqual(runProposal(run),{assignments:{a:'b'}})
  assert.deepEqual(runProposal({...run,conflicts:[{status:'decided',decision:{option_id:'manual_plan'},
    options:[{id:'manual_plan',assignments:{a:'c'}}]}]}),{assignments:{a:'c'}})
  assert.equal(runProposal({}),undefined)
})
