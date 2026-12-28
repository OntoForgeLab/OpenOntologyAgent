import assert from 'node:assert/strict'
import test from 'node:test'
import { api } from '../src/api.ts'

const busy = () => Response.json({ detail: '应等待在途工作结束后恢复暂停的任务' }, { status: 409 })
const paused = () => Response.json({ status: 'paused' })
const run = '/api/agent/runs/example'

function responses(t, ...steps) {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push(options.method + ' ' + url)
    return steps.shift()()
  })
  return calls
}

test('resume can cross one coordinator poll boundary', async t => {
  const calls = responses(t, busy, paused, () => Response.json({ ok: true }))
  assert.deepEqual(await api.action('example', 'resume'), { ok: true })
  assert.deepEqual(calls, ['POST ' + run + '/resume', 'GET ' + run, 'POST ' + run + '/resume'])
})

test('resume does not repeat after cancellation or a second rejection', async t => {
  const calls = responses(t, busy, () => Response.json({ status: 'cancelled' }), busy, paused, busy)
  await assert.rejects(api.action('example', 'resume'), /在途工作/)
  assert.equal(calls.length, 2)
  await assert.rejects(api.action('example', 'resume'), /在途工作/)
  assert.equal(calls.length, 5)
})

test('unrelated conflicts, uncertain requests and other actions are never replayed', async t => {
  const calls = responses(t, () => Response.json({ detail: '运行版本已变化' }, { status: 409 }),
    () => { throw new TypeError('network') }, busy)
  await assert.rejects(api.action('example', 'resume'), /版本已变化/)
  await assert.rejects(api.action('example', 'resume'), /network/)
  await assert.rejects(api.action('example', 'pause'), /在途工作/)
  assert.equal(calls.length, 3)
})
