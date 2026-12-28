import { useEffect, useRef, useState } from 'react'
import { IconArrowUp, IconBranch, IconMessage, IconRefresh, IconSend } from '@arco-design/web-react/icon'
import { api, errorText, type ConversationTurn, type Run } from './api'
import { canContinue } from './threadHistory'

type Mode = ConversationTurn['mode']
type Draft = Pick<ConversationTurn, 'request_id' | 'mode' | 'message'>

function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, v => v.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

export function useConversation(id: string, onChange: () => Promise<void>, lastMessage?: string) {
  const [turns, setTurns] = useState<ConversationTurn[]>([])
  const [pending, setPending] = useState<Draft>()
  const [failure, setFailure] = useState('')
  const [readError, setReadError] = useState('')
  const [reload, setReload] = useState(0)
  const inFlight = useRef<AbortController>()
  const retry = useRef<Draft>()

  useEffect(() => () => inFlight.current?.abort(), [])
  useEffect(() => {
    const controller = new AbortController()
    api.conversation(id, controller.signal).then(({ turns: history }) => {
      if (controller.signal.aborted) return
      setTurns(current => {
        const known = new Set(history.map(t => t.request_id))
        return [...history, ...current.filter(t => !known.has(t.request_id))]
      })
      setReadError('')
    }).catch(e => { if (!controller.signal.aborted) setReadError(errorText(e)) })
    return () => controller.abort()
  }, [id, reload, lastMessage])

  async function send(mode: Mode, message: string) {
    if (inFlight.current || !message) return false
    const previous = retry.current
    const input = previous && previous.message === message && previous.mode === mode
      ? previous : { mode, message, request_id: requestId() }
    const controller = new AbortController()
    inFlight.current = controller
    setFailure('')
    setPending(input)
    try {
      const turn = await api.sendTurn(id, input, controller.signal)
      if (controller.signal.aborted) return false
      retry.current = undefined
      setTurns(items => [...items.filter(t => t.request_id !== turn.request_id), turn])
      void onChange()
      if (turn.child_run_id) window.location.hash = '#workspace/' + encodeURIComponent(turn.child_run_id)
      return true
    } catch (e) {
      if (!controller.signal.aborted) {
        retry.current = input
        setFailure(errorText(e))
      }
      return false
    } finally {
      inFlight.current = undefined
      if (!controller.signal.aborted) setPending(undefined)
    }
  }
  return { turns, pending, failure, readError, reload: () => setReload(n => n + 1), send }
}

export function FollowUp({run, chat, onSend}: {
  run: Run; chat: ReturnType<typeof useConversation>; onSend: () => void
}) {
  const [mode, setMode] = useState<Mode>('ask')
  const [text, setText] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const busy = !!chat.pending
  const ready = canContinue(run.status)
  const ask = mode === 'ask'
  const blocked = !ready || busy || !text.trim()
  const starter = run.status === 'failed' ? '这次失败的原因是什么？建议怎么修复？'
    : run.status === 'completed' ? '总结本轮交付成果，还有哪些需要验证？' : '当前进展如何？还有哪些任务没完成？'
  async function submit() {
    if (blocked) return
    onSend()
    if (await chat.send(mode, text.trim())) setText('')
    requestAnimationFrame(() => input.current?.focus({ preventScroll: true }))
  }
  return <form className="follow-up" onSubmit={e => { e.preventDefault(); void submit() }}>
    {chat.failure && <div className="follow-error" role="alert">{chat.failure} <span>内容已保留，可修改后重发。</span></div>}
    {ready && !text && !busy && <div className="follow-starters">
      <button type="button" onClick={() => { setMode('ask'); setText(starter); input.current?.focus() }}>
        <IconMessage/>{run.status === 'failed' ? '分析失败原因' : run.status === 'completed' ? '总结交付成果' : '梳理当前进度'}
      </button>
      <button type="button" onClick={() => { setMode('ask'); setText('根据本轮结果，下一轮应该优先改进哪些地方？'); input.current?.focus() }}>建议下一步</button>
    </div>}
    <div className="follow-box">
      <textarea ref={input} aria-label={ask ? '追问本轮任务' : '描述迭代要求'} rows={2} value={text} maxLength={4000} readOnly={busy}
        placeholder={!ready ? '可先写下想法，暂停或本轮结束后发送…' : ask ? '询问本轮的进展、结果或原因…' : '描述下一轮要保留和修改的内容…'}
        onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
            e.preventDefault()
            void submit()
          }
        }}/>
      <div className="follow-toolbar">
        <div role="group" aria-label="对话方式">
          <button type="button" aria-pressed={ask} disabled={busy} onClick={() => {setMode('ask'); input.current?.focus()}}><IconMessage/>问答</button>
          <button type="button" aria-pressed={!ask} disabled={busy} onClick={() => {setMode('iterate'); input.current?.focus()}}><IconBranch/>迭代</button>
        </div>
        {text.length > 3600 && <small>{text.length}/4000</small>}
        <button type="submit" className="follow-send" disabled={blocked} aria-label={ask ? '发送问题' : '开始新一轮迭代'} title="Enter 发送，Shift + Enter 换行">
          {busy ? <IconRefresh/> : ask ? <IconArrowUp/> : <><IconSend/>开始迭代</>}
        </button>
      </div>
    </div>
    <div className="follow-hint">{!ready ? '本轮暂不接受新消息，草稿可在本页继续编辑' : ask ? '基于当前任务回答，保留本轮状态' : '沿用当前场景与团队，启动新一轮并保留本轮记录'}<span>Shift + Enter 换行</span></div>
  </form>
}
