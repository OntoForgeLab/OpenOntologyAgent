import type { IncomingMessage, ServerResponse } from 'node:http'

const cardPath = /^\/a2a\/([a-z][a-z0-9-]{1,63})\/\.well-known\/agent-card\.json$/

export function agentCardNavigation(req: IncomingMessage, res: ServerResponse, next: () => void) {
  const [path, query] = (req.url ?? '').split('?', 2)
  const match = cardPath.exec(path)
  if (req.method !== 'GET' || !match) return next()

  res.appendHeader('Vary', ['Accept', 'Sec-Fetch-Mode'])
  const mode = req.headers['sec-fetch-mode']
  const preferredType = req.headers.accept?.split(',', 1)[0].trim().toLowerCase()
  if ((mode && mode !== 'navigate') || preferredType !== 'text/html' || new URLSearchParams(query).get('raw') === '1') {
    return next()
  }
  res.writeHead(302, { Location: `/#agents/directory/${match[1]}`, 'Cache-Control': 'no-store' })
  res.end()
}
