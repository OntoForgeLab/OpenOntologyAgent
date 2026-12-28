import test from 'node:test'
import assert from 'node:assert/strict'
import {validationSummary} from '../src/validationSummary.ts'

function fixture() {
  const ref={code:'check',revision:'abcde'}
  const run={scene_id:'sample',scene_revision:'scene-1',validation:{function:ref},
    function_inputs:{items:['id-1','id-2'],threshold:0,hold:false,locked:'hidden'}}
  const definition={...ref,scene_id:run.scene_id,name:'受理核验',version:2,origin:'user',
    base_function:{code:'basic',revision:'basic-1'},input_fields:[
      {code:'items',label:'选定对象',type:'object_list'},{code:'threshold',label:'限额',type:'integer'},
      {code:'hold',label:'暂停',type:'boolean'},{code:'locked',hidden:true},
    ]}
  const proof={function:ref,scene_revision:run.scene_revision,option_id:'choice',sha256:'sha'}
  const manifest={function_definition:definition,scene_revision:run.scene_revision,validation:run.validation}
  const artifacts=[{artifact_id:'AgentManifest',content:manifest},
    {artifact_id:'quality',content:{ok:true,verification:proof}}]
  const invocation={task_id:'quality',tool:'ontology_run_function',call_id:'final'}
  const events=[
    {seq:1,type:'mcp_result',payload:{ok:true,result:{objects:[{scene_id:run.scene_id,id:'id-1',name:'样例点'}]}}},
    {seq:2,type:'mcp_call',payload:{...invocation,function:ref,arguments:{scene_id:run.scene_id,revision:run.scene_revision,arguments:{operation:'validate'}}}},
    {seq:3,type:'mcp_result',payload:{...invocation,ok:true,result:{function:ref,result:{rows:[{}],served:3,summary:'summary','剩余量':0,'暂停中':false}}}},
    {seq:4,type:'delivery_verified',payload:proof},
  ]
  return {run,artifacts,events,definition}
}

test('custom function uses the pinned labels and actual quality event, keeping zero and false',()=>{
  const {run,artifacts,events}=fixture()
  const summary=validationSummary(run,artifacts,events)
  assert.equal(summary.name,'受理核验')
  assert.equal(summary.version,2)
  assert.equal(summary.base.code,'basic')
  assert.deepEqual(summary.inputs,[{label:'选定对象',value:'样例点、id-2'},{label:'限额',value:0},{label:'暂停',value:false}])
  assert.deepEqual(summary.quality,{seq:3,outputs:[{label:'剩余量',value:0},{label:'暂停中',value:false}]})
})

test('incomplete evidence and proposal checks cannot be presented as delivery recalculation',()=>{
  for (const change of [
    ({events})=>events.pop(),
    ({events})=>events[2].payload.task_id='domain_plan',
    ({events})=>events[2].payload.call_id='other',
    ({events})=>events[2].payload.result.function={code:'check',revision:'changed'},
    ({events})=>events[1].payload.arguments.revision='different',
    ({events})=>events[1].payload.arguments.arguments.operation='prepare',
    ({events})=>events[2].payload.result.violation='failed',
    ({artifacts})=>artifacts[1].content.ok=false,
    ({artifacts})=>artifacts[1].content.verification={...artifacts[1].content.verification,sha256:'other'},
  ]) {
    const input=fixture()
    change(input)
    assert.equal(validationSummary(input.run,input.artifacts,input.events).quality,undefined)
  }
})

test('legacy, built-in and mismatched functions leave the general validation UI alone',()=>{
  const {run,artifacts,events,definition}=fixture()
  assert.equal(validationSummary(run,[],events),undefined)
  assert.equal(validationSummary({...run,validation:undefined},artifacts,events),undefined)
  assert.equal(validationSummary({...run,scene_id:'other'},artifacts,events),undefined)
  definition.origin='registry'
  assert.equal(validationSummary(run,artifacts,events),undefined)
})
