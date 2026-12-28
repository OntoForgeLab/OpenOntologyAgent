import assert from 'node:assert/strict'
import test from 'node:test'
import { appReference, applicationLink, readLayer, layerName } from '../src/applicationBridge.ts'
import { taskFromCase } from '../src/taskFromCase.ts'

const simulation={budget:1200,delay_minutes:5,closed_hubs:['A2'],closed_lanes:['road1'],assignments:{F01:'A1'}}
const message=(view,revision='rev')=>({type:'workbench-view-v1',revision,view})
const read = view=>readLayer(message(view),'rev')

test('conversation shows names from the verified snapshot and all kinds of interruptions',()=>{
  const ctx={object_names:{A2:'东库',road1:'港口往东库',F01:'批次 01'},chart_labels:{G1:['低温','常温']}}
  const view=read({simulation,selected:'A2',name:'untrusted',object_names:{A2:'untrusted'}})
  const scope=layerName(view,ctx)
  assert.match(scope,/停用 1 处（东库）/)
  assert.match(scope,/中断 1 条线路（港口往东库）/)
  assert.doesNotMatch(scope,/untrusted| · 东库$/)
  assert.match(layerName({chart:{axis:'G1',row:1}},ctx),/常温/)
  assert.match(layerName({selected:'F01'},ctx),/批次 01/)
  assert.equal(layerName({selected:'constructor'},ctx),'交付快照 · constructor')
})

test('only concrete workbench application references can enter the app route',()=>{
  for(const source of ['release','run']) {
    assert.deepEqual(appReference(applicationLink(source,'test-scene','run-01')),{source,scene:'test-scene',id:'run-01'})
  }
  for(const key of ['','#applications/release/../id','#applications/run/s/x?x','#applications/run/a/b/link',
    '#applications/trial/s/id','#applications/run/s/'+encodeURIComponent('a/b')])assert.equal(appReference(key),undefined)
})

test('the frame can report bounded controls and identifiers, never a model request',()=>{
  assert.equal(readLayer(message({comparison:true},'old'),'rev'),undefined)
  assert.equal(readLayer(message({} ),''),undefined)
  const layer=read({simulation,selected:'A2',prompt:'unsafe',autoAsk:true,profile:42})
  assert.deepEqual(layer,{simulation,selected:'A2'})
  assert.match(layerName(layer),/停用 1 处/)
  layer.simulation.closed_hubs.push('other')
  assert.equal(simulation.closed_hubs.length,1)
  assert.deepEqual(read({chart:{axis:'G10',row:0}}),{chart:{axis:'G10',row:0}})
  assert.deepEqual(read({comparison:true}),{comparison:true})
  for(const v of [{chart:{axis:'G1',row:60}}, {chart:{axis:'path',row:2}}, {comparison:true,simulation},
    {selected:'invent a number'}, {simulation,subject:'tire'}, {simulation,assumptions:{price_change:25,cost_share:35}},
    {assumptions:{price_change:-1,cost_share:10}}, {simulation:{...simulation,closed_hubs:Array(31).fill('OK')}},
    {simulation:{...simulation,budget:'1250'}},{simulation:{...simulation,assignments:{F04:'unsafe text'}}}]) {
    assert.equal(read(v),undefined)
  }
})

const scene={id:'delta',revision:'rev',kind:'resource-dispatch'}
const run={id:'demo',status:'completed',scene_id:scene.id,scene_revision:'rev',requirement:'重新计算两份可行名单',
  function_inputs:{budget:800,delay_minutes:0,locked_assignments:{F01:'A1'},secret:'hidden'},
  decision_mode:'vote',discuss:true,model_profile:'sensitive',team_snapshot:{},operator:'delegated'}

test('a new task copies public conditions only and never replays a decision or adopts model credentials',()=>{
  const draft=taskFromCase(run,scene,{simulation})
  assert.deepEqual(draft.inputs,{budget:1200,delay_minutes:5,closed_hubs:['A2'],closed_lanes:['road1']})
  assert.deepEqual(Object.keys(draft).sort(),['discuss','inputs','mode','notice','requirement'])
  assert.equal(draft.mode,'vote')
  assert.equal(draft.discuss,true)
  assert.deepEqual(taskFromCase(run,scene,{}).inputs,{budget:800,delay_minutes:0})
  assert.deepEqual(taskFromCase(run,scene,{simulation:{...simulation,closed_hubs:[],closed_lanes:[],budget:0}}).inputs,
    {budget:0,delay_minutes:5})
  const changed=taskFromCase(run,{...scene,revision:'new'},{simulation})
  assert.deepEqual(changed.inputs,{})
  assert.match(changed.notice,/场景已更新/)
  assert.equal(changed.discuss,false)
  assert.equal(changed.mode,'human')
  assert.throws(()=>taskFromCase({...run,status:'failed'},scene,{}))
  assert.throws(()=>taskFromCase(run,{...scene,id:'other'},{}))
  assert.deepEqual(taskFromCase(run,{...scene,kind:'analysis'},{assumptions:{price_change:10,cost_share:50}}).inputs,{})
})
