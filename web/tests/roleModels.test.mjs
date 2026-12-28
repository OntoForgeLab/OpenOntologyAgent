import assert from 'node:assert/strict'
import test from 'node:test'
import { roleModel, selectedRoleModels, strategyInput, updateChain, policyName } from '../src/roleModels.ts'

test('role model selection drops removed members and empty overrides', () => {
  const bindings = {product:'qwen-role', architect:'deep-role', stale:'old-role', frontend:''}
  assert.deepEqual(selectedRoleModels(bindings, ['product', 'architect', 'frontend']), {
    product:'qwen-role', architect:'deep-role',
  })
  assert.deepEqual(selectedRoleModels(bindings), {})
  assert.deepEqual(bindings, {product:'qwen-role', architect:'deep-role', stale:'old-role', frontend:''})
})

test('run details use the exact role binding and otherwise the default model', () => {
  const run = {
    model_profile:{id:'default', name:'Default', model_name:'default-model'},
    role_model_profiles:{frontend:{id:'visual', name:'Visual', model_name:'model'}},
  }
  assert.equal(roleModel(run, 'frontend').id, 'visual')
  assert.equal(roleModel(run, 'architect').id, 'default')
  assert.equal(roleModel({model_profile:run.model_profile}, 'architect').id, 'default')
  const withActual = {...run, task_states:[{task_id:'shell', status:'completed', attempt:1,
    model_profile:{id:'backup', name:'Backup', model_name:'model'}}]}
  assert.equal(roleModel(withActual, 'frontend', 'shell').id, 'backup')
  assert.equal(roleModel(withActual, 'frontend', 'other-task').id, 'visual')
})


test('a strategy switch sends only applicable models, including explicit clears', () => {
  const cfg = {version:4, default_mode:'smart', unified_model:'one', custom:{product:'other',outside:'ignore'}}
  assert.deepEqual(strategyInput(cfg,['product']), {model_strategy:'smart',strategy_version:4})
  assert.deepEqual(strategyInput({...cfg,default_mode:'unified'},['product']),
    {model_strategy:'unified',strategy_version:4,unified_model:'one'})
  assert.deepEqual(strategyInput({...cfg,default_mode:'custom'},['product']),
    {model_strategy:'custom',strategy_version:4,role_models:{product:'other'}})
  assert.deepEqual(strategyInput({...cfg,default_mode:'custom'},['tester']).role_models, {})
  assert.equal(policyName('demo-failover-v1'), '智能调度')
  assert.equal(policyName('unified-v4'), '统一模型')
})

test('editing fallback order leaves the saved strategy intact', () => {
  const cfg = {product:['a','b','c'],frontend:['d']}
  assert.deepEqual(updateChain(cfg,'product',1,''), {product:['a','c'],frontend:['d']})
  assert.deepEqual(updateChain(cfg,'product',0,''), {frontend:['d']})
  assert.deepEqual(updateChain(cfg,'frontend',1,'c').frontend, ['d','c'])
  assert.deepEqual(updateChain(cfg,'product',0,'c').product, ['c','b','a'])
  assert.deepEqual(updateChain(cfg,'product',3,'d').product, ['a','b','c','d'])
  assert.deepEqual(cfg, {product:['a','b','c'],frontend:['d']})
})
