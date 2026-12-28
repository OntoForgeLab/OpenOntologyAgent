import assert from 'node:assert/strict'
import test from 'node:test'
import { latestSceneApplication } from '../src/sceneApplications.ts'

test('selects the latest completed application from the requested publication', () => {
  const scene = { id: 'publication-test', revision: 'current' }
  const run = (id, fields = {}) => ({
    id, scene_id: scene.id, scene_revision: scene.revision, status: 'completed',
    demo_url: `/api/agent/runs/${id}/demo`, updated_at: '2026-12-10T09:00:00+00:00', ...fields,
  })
  const other = [
    run('old', { scene_revision: 'earlier' }), run('legacy', { scene_revision: null }),
    run('wrong', { scene_id: 'other' }), run('queued', { status: 'working' }),
    run('external', { demo_url: 'https://external.invalid/' }), run('borrowed', { demo_url: '/demo/other/' }),
    run('../assets'), run('absent', { demo_url: null }),
  ]
  assert.equal(latestSceneApplication(scene, other), undefined)
  const first = run('first')
  const last = run('last', { updated_at: '2026-12-11T09:00:00+00:00', demo_url: '/demo/last/' })
  assert.equal(latestSceneApplication(scene, [last, ...other, first]), '/demo/last/')
  assert.equal(latestSceneApplication(scene, [first, ...other]), first.demo_url)
  assert.equal(latestSceneApplication({ id: 'publication-test' }, [first]), undefined)
})
