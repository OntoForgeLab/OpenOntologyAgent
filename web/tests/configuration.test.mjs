import assert from 'node:assert/strict'
import test from 'node:test'
import { checkRef, withValidation, changedSettings, ruleSource } from '../src/configuration.ts'

test('turning off discussion keeps the legacy check pinned without mutating history', () => {
  const ref = {code:'evaluate',revision:'old'}
  const scene = {delivery:{discussion:{function:ref,topic:'topic'}}}
  const draft = withValidation(scene, checkRef(scene), false)
  assert.deepEqual(draft.delivery.validation.function, ref)
  assert.equal(draft.delivery.discussion, undefined)
  assert.equal(scene.delivery.discussion.topic, 'topic')
  assert.deepEqual(changedSettings(draft,scene), ['方案协商'])
})

test('rebinding changes only validation and preserves the topic', () => {
  const scene = {delivery:{discussion:{function:{code:'old',revision:'1'},topic:'topic'}}}
  const next = withValidation(scene, {code:'new',revision:'2',content:'ignored'}, true)
  assert.deepEqual(checkRef(next), {code:'new',revision:'2'})
  assert.equal(next.delivery.discussion.topic,'topic')
  assert.equal(next.delivery.discussion.function,undefined)
  assert.equal(ruleSource({business_rules_source:'disabled'}), '已明确停用')
  assert.equal(ruleSource({business_rules_source:'template'}), '沿用领域模型')
})
