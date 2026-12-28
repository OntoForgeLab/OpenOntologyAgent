import test from 'node:test'
import assert from 'node:assert/strict'
import { dispatchFields, walkSteps, walkLabels, fieldName } from '../src/dispatchFields.ts'

const models=[{
  objects:[{id:'job',name:'批次',fields:[{name:'数量',type:'integer'},{name:'冷冻',type:'boolean'},{name:'类别',type:'string'}]},
    {id:'hub',name:'仓',fields:[{name:'容量',type:'number'},{name:'冷库',type:'boolean'},{name:'类别',type:'string'}]},
    {id:'line',name:'班次'}],
  links:[{id:'via',name:'经过',source:'job',target:'line'},{id:'serves',name:'服务',source:'hub',target:'line'}]
}]

test('match controls restrict field pairs to the published operator types',()=>{
  const fields=dispatchFields(models)
  assert.deepEqual(fields.pairs('requires').map(p=>p.job.name),['冷冻'])
  assert.deepEqual(fields.pairs('equals').map(p=>p.job.name),['冷冻','类别'])
  for(const op of ['lte','gte']) assert.deepEqual(fields.pairs(op).map(p=>p.hub.name),['容量'])
  assert.deepEqual(dispatchFields([]).pairs('lte'),[])
  assert.equal(fieldName({name:'size',label:'容量',unit:'托'}),'容量（托）')
})

test('walks follow the current endpoint and carry reverse direction through each step',()=>{
  assert.deepEqual(walkSteps(models,'job').map(s=>s.key),['via'])
  assert.deepEqual(walkSteps(models,'line').map(s=>s.key),['^via','^serves'])
  assert.deepEqual(walkLabels(models,{start:'job',path:['via','^serves']}),['批次','经过 → 班次','逆向 服务 → 仓'])
  assert.deepEqual(walkLabels(models,{start:'job',path:['unknown','^serves']}),['批次','unknown','^serves'])
})
