import {assignmentDiff,decisionContext,confirmationEvents} from '../src/decisionContext.ts'
import assert from 'node:assert/strict'
import test from 'node:test'

test('same assignments merge only on re-confirmation, retaining the reviewer’s preferred option', () => {
  const a = {id:'a',assignments:{one:'z',two:'y'}}
  const b = {id:'b',assignments:{two:'y',one:'z'}}
  const review = {preferred:'b',requires_confirmation:true,conflict:false}
  const record = {options:[a,b]}
  assert.deepEqual(decisionContext(record,review).proposals,[b])
  assert.deepEqual(decisionContext(record,{...review,conflict:true}).proposals,[a,b])
  assert.equal(decisionContext(record,{}).identical,false)
  assert.equal(decisionContext({options:[a,{...b,assignments:{one:'z'}}]},review).identical,false)
})

test('recalculation compares the last approved and current destinations, including no assignment', () => {
  const from = {assignments:{a:'p',b:'p'},rows:[{id:'a',name:'甲',destination:'中心'}]}
  const to = {assignments:{b:'p'},rows:[{id:'a',name:'甲',destination:'待安置'}]}
  assert.deepEqual(assignmentDiff(from,to),[{key:'a',name:'甲',from:'中心',to:'待安置'}])
})

test('confirmation markers are limited to the assessment that requested them', () => {
  const log = ['offers_assessed','conflict_detected','conflict_decided','offers_assessed','conflict_detected']
    .map((type,i)=>({type,seq:i+1,payload:{requires_confirmation:i===0,conflict:i===3}}))
  assert.deepEqual([...confirmationEvents(log)],[2,3])
})
