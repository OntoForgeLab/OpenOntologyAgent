import assert from 'node:assert/strict'
import test from 'node:test'
import { readArchitectureEvidence } from '../src/architectureEvidence.ts'

const event = (seq, type, payload, actor = 'recovery-expert') => ({ seq, type, actor, payload: { task_id: 'objects', ...payload } })
const events = [
  event(12, 'a2a_message', { message_id: 'first', direction: 'request' }),
  event(27, 'mcp_call', { tool: 'ontology_get_related', arguments: { object_id: 'assessment' } }),
  event(28, 'mcp_result', { tool: 'ontology_get_related', ok: true, result: {
    objects: [
      { id: 'assessment', type: 'milestone', name: '复课评估', properties: { date: '2025-04-02' } },
      { id: 'service', type: 'service', name: '学校教学', properties: { service_name: '学校教学' } },
      { id: 'document', type: 'source-document', name: '复课公告', properties: { date: '2025-04-01' } },
    ],
    links: [
      { source: 'assessment', target: 'service', type: 'evaluates-service' },
      { source: 'assessment', target: 'document', type: 'cites' },
      { source: 'other-assessment', target: 'document', type: 'cites' },
    ],
  } }),
  event(31, 'a2a_message', { message_id: 'first', direction: 'response', state: 'completed' }),
]

test('joins only the requested assessment links and returns the recorded event sequence', () => {
  const evidence = readArchitectureEvidence([...events].reverse())
  assert.deepEqual(evidence.related.map(row => [row.id, row.relation, row.date]),
    [['service', 'evaluates-service', undefined], ['document', 'cites', '2025-04-01']])
  assert.equal(evidence.anchor.id, 'assessment')
  assert.deepEqual(evidence.seq, { dispatch: 12, query: 27, linked: 28, returned: 31 })
})

test('an unmatched, failed or different-agent response does not complete the displayed chain', () => {
  for (const response of [
    event(35, 'a2a_message', { message_id: 'retry', direction: 'response', state: 'completed' }),
    event(35, 'a2a_message', { message_id: 'first', direction: 'response', state: 'failed' }),
    event(35, 'a2a_message', { message_id: 'first', direction: 'response', state: 'completed' }, 'different'),
  ]) {
    assert.equal(readArchitectureEvidence([...events.slice(0, 3), response]), undefined)
  }
})

test('custom tasks use their own request, tool call and response; the objects task retains precedence', () => {
  const custom = events.map(e => ({ ...e, seq: e.seq + 30, payload: { ...e.payload, task_id: 'service-review' } }))
  const otherCall = event(58, 'mcp_call', { task_id: 'other-task', tool: 'ontology_get_related', arguments: { object_id: 'other' } })
  assert.deepEqual(readArchitectureEvidence([otherCall, ...custom]).seq, { dispatch: 42, query: 57, linked: 58, returned: 61 })
  assert.equal(readArchitectureEvidence([...custom, ...events]).seq.dispatch, 12)
  assert.equal(readArchitectureEvidence([...custom.slice(0, 3), events[3]]), undefined)
  const adjacent = event(59, 'a2a_message', { task_id: 'service-review', message_id: 'retry', direction: 'request' })
  assert.equal(readArchitectureEvidence([...custom, adjacent]), undefined)
})
