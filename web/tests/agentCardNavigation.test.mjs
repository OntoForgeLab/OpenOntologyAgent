import assert from 'node:assert/strict'
import { createServer, request as httpRequest } from 'node:http'
import test from 'node:test'
import { agentCardNavigation } from '../agentCardNavigation.ts'

test('browser document navigation opens the role while protocol and fetch clients receive the card', async t => {
  const server = createServer((req, res) => {
    agentCardNavigation(req, res, () => {
      res.setHeader('Content-Type', 'application/json')
      res.end('{"name":"developer"}')
    })
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise(resolve => server.close(resolve)))
  const origin = `http://127.0.0.1:${server.address().port}`
  const card = '/a2a/developer/.well-known/agent-card.json'
  const html = 'text/html,application/xhtml+xml,*/*;q=0.8'
  function request(path, headers, method = 'GET') {
    return new Promise((resolve, reject) => {
      const request = httpRequest(origin + path, { headers, method }, response => {
        response.resume()
        response.once('end', () => resolve(response))
      })
      request.on('error', reject).end()
    })
  }
  const navigation = await request(card, { Accept: html, 'Sec-Fetch-Mode': 'navigate' })
  assert.equal(navigation.statusCode, 302)
  assert.equal(navigation.headers.location, '/#agents/directory/developer')
  assert.equal(navigation.headers['cache-control'], 'no-store')
  assert.match(navigation.headers.vary, /Sec-Fetch-Mode/i)
  for (const [path, headers, method] of [
    [card, { Accept: 'application/json' }],
    [card, { Accept: '*/*' }],
    [card, { Accept: html, 'Sec-Fetch-Mode': 'cors' }],
    [card + '?raw=1', { Accept: html, 'Sec-Fetch-Mode': 'navigate' }],
    [card, { Accept: html }, 'POST'],
    ['/a2a/developer', { Accept: html }, 'POST'],
    ['/a2a/%2f%2fexample.com/.well-known/agent-card.json', { Accept: html }],
  ]) {
    const response = await request(path, headers, method)
    assert.equal(response.statusCode, 200)
    assert.equal(response.headers['content-type'], 'application/json')
  }
})
