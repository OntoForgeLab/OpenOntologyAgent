import type { RunEvent } from './api'

/** Render the recorded request without shortening long prompts or changing whitespace. */
export function PromptBody({ event }: { event: RunEvent }) {
  const body = event.payload.body as { model: string; messages: { role: string; content: string }[] }
  const profile = event.payload.model_profile as { name: string; version: number } | undefined
  if (!body || typeof body.model !== 'string' || !Array.isArray(body.messages) ||
      !body.messages.every(message => message && typeof message.role === 'string' && typeof message.content === 'string')) {
    return <pre>{JSON.stringify(event.payload, null, 2)}</pre>
  }
  return <div className="prompt-body">
    <small>{[profile ? `${profile.name} v${profile.version}（${body.model}）` : body.model,
      event.payload.agent_version && `角色 v${event.payload.agent_version}`,
      event.payload.scene_revision && `场景 ${String(event.payload.scene_revision).slice(0, 12)}`]
      .filter(Boolean).join(' · ')}</small>
    {body.messages.map((message, index) => <div key={index}>
      <b>{message.role}</b><pre>{message.content}</pre>
    </div>)}
    <details><summary>完整请求 JSON</summary><pre>{JSON.stringify(body, null, 2)}</pre></details>
  </div>
}
