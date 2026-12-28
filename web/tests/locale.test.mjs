import test from 'node:test'
import assert from 'node:assert/strict'
import { readLocale, saveLocale, translate } from '../src/locale.ts'
import { login, SignInError } from '../src/auth.ts'

test('the workbench defaults to Chinese and remembers an explicit language choice', () => {
  const settings = new Map()
  globalThis.window = { localStorage: {
    getItem: key => settings.get(key),
    setItem: (key, value) => settings.set(key, value),
  } }
  assert.equal(readLocale(), 'zh-CN')
  saveLocale('en')
  assert.equal(readLocale(), 'en')
  assert.equal(translate(readLocale(), '总览'), 'Overview')
  saveLocale('zh-CN')
  assert.equal(translate(readLocale(), '总览'), '总览')
  settings.set('openontologyagent.locale', 'invalid')
  assert.equal(readLocale(), 'zh-CN')
})

test('blocked browser storage does not prevent language selection', () => {
  globalThis.window = { get localStorage() { throw new Error('storage disabled') } }
  assert.equal(readLocale(), 'zh-CN')
  assert.doesNotThrow(() => saveLocale('en'))
  assert.equal(translate('en', '新建协作'), 'New conversation')
})

test('sign-in errors retain a translatable message and the HTTP status when applicable', async t => {
  globalThis.window = { setTimeout, clearTimeout }
  const probe = t.mock.method(globalThis, 'fetch', async () => ({ok: false, status: 401}))
  await assert.rejects(login('demo', 'invalid'), error => {
    assert.ok(error instanceof SignInError)
    assert.equal(translate('zh-CN', error.label), '用户名或密码错误，请重试')
    assert.equal(translate('en', error.label), 'Incorrect username or password. Try again.')
    return true
  })
  probe.mock.mockImplementation(async () => ({ok: false, status: 429}))
  await assert.rejects(login('demo', 'invalid'), error => {
    assert.equal(error.status, 429)
    assert.equal(translate('en', error.label), 'Sign-in failed')
    return true
  })
})
