import type { Run, Scene } from './api'

export function latestSceneApplication(scene: Pick<Scene, 'id' | 'revision'>, runs: Run[]): string | undefined {
  if (!scene.revision) return
  let latest: Run | undefined
  for (const run of runs) {
    if (run.scene_id !== scene.id || run.scene_revision !== scene.revision || run.status !== 'completed') continue
    if (!/^[A-Za-z0-9_-]{1,96}$/.test(run.id)) continue
    if (run.demo_url !== `/api/agent/runs/${run.id}/demo` && run.demo_url !== `/demo/${run.id}/`) continue
    // The store writes UTC ISO timestamps with microsecond precision.
    if (!latest || run.updated_at > latest.updated_at || (run.updated_at === latest.updated_at && run.id > latest.id)) {
      latest = run
    }
  }
  return latest?.demo_url
}
