import type { Message } from './locale'

export class SignInError extends Error {
  readonly label: Message
  readonly status?: number
  constructor(label: Message, status?: number) {
    super(status ? label + '（' + status + '）' : label)
    this.label = label
    this.status = status
  }
}

const AUTH_KEY = 'openontologyagent.auth'
const RETURN_TO_KEY = 'openontologyagent.auth.returnTo'
const DEFAULT_RETURN_TO = '#workspace'
const PROBE_URL = '/api/agent/runs'

// sessionStorage 不可用（隐私模式等）时的内存兜底，避免登录后被立即弹回登录页。
let memoryCredential: string | null = null
let memoryReturnTo = ''

function store(): Storage | undefined {
  try {
    return window.sessionStorage
  } catch {
    return undefined
  }
}

function readItem(key: string): string | null {
  const storage = store()
  if (storage) {
    try {
      return storage.getItem(key)
    } catch {
      /* 读取失败时回退到内存 */
    }
  }
  return key === AUTH_KEY ? memoryCredential : memoryReturnTo || null
}

function writeItem(key: string, value: string): void {
  if (key === AUTH_KEY) memoryCredential = value
  else memoryReturnTo = value
  try {
    store()?.setItem(key, value)
  } catch {
    /* 内存兜底已写入 */
  }
}

function removeItem(key: string): void {
  if (key === AUTH_KEY) memoryCredential = null
  else memoryReturnTo = ''
  try {
    store()?.removeItem(key)
  } catch {
    /* ignore */
  }
}

function toBase64(value: string): string {
  const bytes = new TextEncoder().encode(value)
  let binary = ''
  bytes.forEach(byte => { binary += String.fromCharCode(byte) })
  return btoa(binary)
}

function normalizeHash(value: string | null | undefined): string {
  const trimmed = (value ?? '').trim()
  if (!trimmed) return ''
  return trimmed.startsWith('#') ? trimmed : `#${trimmed}`
}

/** 生成 Basic Auth 的 base64 凭据，仅在内存中流转，不打印日志。 */
export function encodeBasic(username: string, password: string): string {
  return toBase64(`${username}:${password}`)
}

export function getCredential(): string | null {
  return readItem(AUTH_KEY)
}

export function setCredential(credential: string): void {
  writeItem(AUTH_KEY, credential)
}

export function isAuthenticated(): boolean {
  return Boolean(getCredential())
}

export function clearCredential(): void {
  removeItem(AUTH_KEY)
}

/** 供 api.ts 统一注入请求头；未登录时返回 undefined。 */
export function getAuthorizationHeader(): string | undefined {
  const credential = getCredential()
  return credential ? `Basic ${credential}` : undefined
}

export function setReturnTo(hash: string): void {
  const target = normalizeHash(hash)
  if (target && target !== '#login') writeItem(RETURN_TO_KEY, target)
}

export function getReturnTo(): string {
  return normalizeHash(readItem(RETURN_TO_KEY)) || DEFAULT_RETURN_TO
}

export function consumeReturnTo(): string {
  const target = getReturnTo()
  removeItem(RETURN_TO_KEY)
  return target
}

export function clearReturnTo(): void {
  removeItem(RETURN_TO_KEY)
}

export function logout(): void {
  clearCredential()
  clearReturnTo()
}

/**
 * 用受保护 API 探测凭据。200 视为登录成功；401/403 视为凭据错误；
 * 502/503/504 短暂重试后仍失败则给出服务不可用提示。
 * 显式携带 Authorization，避免浏览器弹出原生 Basic Auth 对话框。
 */
export async function login(username: string, password: string): Promise<void> {
  const authorization = `Basic ${encodeBasic(username, password)}`
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 8000)
  const probe = () => fetch(PROBE_URL, {
    method: 'GET',
    headers: { Accept: 'application/json', Authorization: authorization },
    cache: 'no-store',
    signal: controller.signal,
  })

  let response: Response
  try {
    response = await probe()
    for (const wait of [600, 1500]) {
      if (![502, 503, 504].includes(response.status)) break
      await new Promise(resolve => window.setTimeout(resolve, wait))
      response = await probe()
    }
  } catch {
    if (controller.signal.aborted) throw new SignInError('登录验证超时，请重试')
    throw new SignInError('服务暂不可用，请稍后重试')
  } finally {
    window.clearTimeout(timeout)
  }

  if (response.status === 401 || response.status === 403) {
    throw new SignInError('用户名或密码错误，请重试')
  }
  if (!response.ok) {
    if ([502, 503, 504].includes(response.status)) throw new SignInError('服务暂不可用，请稍后重试')
    throw new SignInError('登录验证失败', response.status)
  }

  // 探测通过后再落盘，失败时不会污染会话。
  setCredential(authorization.slice('Basic '.length))
}

/** 解析 #login?next=... 中的目标路由，兼容不带 # 的写法。 */
export function nextFromHash(): string {
  const raw = window.location.hash.slice(1)
  const [path, query] = raw.split('?')
  if (path !== 'login') return ''
  const next = new URLSearchParams(query).get('next')
  return normalizeHash(next)
}
