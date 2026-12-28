import assert from 'node:assert/strict'
import test from 'node:test'
import { assessedOffers, decisionsAtCursor, proposalCorrection } from '../src/replayFile.ts'

test('replay shows only the objectives reviewed in this attempt', () => {
  const artifacts = [1,2].map(version => ({artifact_id:'domain_plan',version,content:{objective:'目标' + version}}))
  const events = [1,2].map(version => ({type:'artifact_created',payload:{artifact_id:'mediation',source_refs:['domain_plan:v' + version]}}))
  assert.deepEqual(assessedOffers([], artifacts), [])
  assert.deepEqual(assessedOffers(events.slice(0,1), artifacts), [artifacts[0]])
  assert.deepEqual(assessedOffers(events, artifacts), [artifacts[1]])
})

test('only sent proposal retries show the recorded validation feedback', () => {
  const body = {messages:[{role:'user', content:JSON.stringify({validation_error:'超出容量'})}]}
  const payload = {task_id:'domain_plan', body}
  assert.equal(proposalCorrection({type:'model_request', payload}), '超出容量')
  assert.equal(proposalCorrection({type:'model_request_preview', payload}), undefined)
  body.messages[0].content = '历史文本'
  assert.equal(proposalCorrection({type:'model_request', payload}), undefined)
})

test('redo invalidates the old choice only at the corresponding replay event', () => {
  const first = {id:'a', status:'superseded', decision:{option_id:'domain_plan'}}
  const second = {id:'b', status:'decided', decision:{option_id:'metric_plan'}}
  const events = [
    {type:'conflict_detected', payload:{conflict_id:'a'}},
    {type:'conflict_decided', payload:{conflict_id:'a'}},
    {type:'conflict_superseded', payload:{}},
    {type:'conflict_detected', payload:{conflict_id:'b'}},
    {type:'conflict_decided', payload:{conflict_id:'b'}},
  ]
  const at = n => decisionsAtCursor(events.slice(0,n), [first, second])
  assert.deepEqual(at(1), [])
  assert.deepEqual(at(2), [{...first, status:'decided'}])
  assert.deepEqual(at(3), [])
  assert.deepEqual(at(4), [])
  assert.deepEqual(at(5), [second])
  assert.equal(first.status, 'superseded')
})

import { readReplayFile, replayAtCursor } from '../src/replayFile.ts'

test('online and imported history reveal only recorded artifact versions and decisions', () => {
  const conflicts = [{id:'A',status:'superseded',options:[{id:'B'},{id:'manual_plan'}],decision:{option_id:'manual_plan'}}]
  const artifacts = [1, 2].map(version => ({artifact_id:'proposal', version}))
  const events = [
    {type:'artifact_created', payload:{artifact_id:'proposal', version:1}},
    {type:'conflict_detected', payload:{conflict_id:'A'}},
    {type:'conflict_decided', payload:{conflict_id:'A',amended:{id:'manual_plan',title:'手动调整'}}},
    {type:'conflict_superseded', payload:{}},
    {type:'artifact_created', payload:{artifact_id:'proposal', version:2}},
  ]
  const at = n => replayAtCursor(events.slice(0, n), artifacts, conflicts)
  assert.deepEqual(at(1), {conflicts:[], artifacts:[artifacts[0]]})
  assert.equal(at(2).conflicts[0].decision, undefined)
  assert.deepEqual(at(2).conflicts[0].options, [{id:'B'}])
  assert.equal(at(3).conflicts[0].status, 'decided')
  assert.equal(at(3).conflicts[0].options.at(-1).title,'手动调整')
  assert.equal(at(4).conflicts[0].status, 'superseded')
  assert.deepEqual(at(5).artifacts, artifacts)
  assert.deepEqual(conflicts[0].decision, {option_id:'manual_plan'})
})

test('import rejects partial timelines, mixed manifests and malformed decisions', () => {
  const payload = {run:{id:'a'}, events:[{type:'artifact_created',seq:1,actor:'a',created_at:'x',payload:{}}]}
  assert.deepEqual(readReplayFile(JSON.stringify(payload)), payload)
  assert.throws(() => readReplayFile(JSON.stringify({...payload, conflicts:[{}]})), /方案与裁决/)
  assert.throws(() => readReplayFile(JSON.stringify({...payload, manifest:{run_id:'b'}})), /任务编号/)
  assert.throws(() => readReplayFile(JSON.stringify({...payload, events:[...payload.events,...payload.events]})), /次序/)
})
