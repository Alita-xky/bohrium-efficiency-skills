// HTTP GET with an on-disk cache and polite spacing per host, so a re-run of the
// checks costs nothing and public APIs are not hammered.
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'

const lastCall = new Map()
const queues = new Map()
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// Per-host queue: calls to one host wait their turn and keep the minimum gap; different hosts run in parallel.
function slot(host, gap) {
  const prev = queues.get(host) || Promise.resolve()
  const next = prev.then(async () => {
    const wait = (lastCall.get(host) || 0) + gap - Date.now()
    if (wait > 0) await sleep(wait)
    lastCall.set(host, Date.now())
  })
  queues.set(host, next.catch(() => {}))
  return next
}

export async function cachedFetch(url, { cacheDir, text = false, minGapMs = 1000, retries = 3, offline = process.env.CLAIM_LEDGER_OFFLINE === '1' } = {}) {
  const key = crypto.createHash('sha1').update(url).digest('hex').slice(0, 20)
  const file = cacheDir ? path.join(cacheDir, `${key}.${text ? 'txt' : 'json'}`) : null
  if (file && fs.existsSync(file)) {
    const raw = fs.readFileSync(file, 'utf8')
    return text ? raw : JSON.parse(raw)
  }
  if (offline) return null
  const host = new URL(url).host
  for (let a = 0; a < retries; a++) {
    await slot(host, minGapMs)
    try {
      const r = await fetch(url, { headers: { 'User-Agent': 'claim-ledger/0.1 (research paper checker)' }, signal: AbortSignal.timeout(30000) })
      if (r.status === 429 || r.status >= 500) { await sleep(2000 * (a + 1)); continue }
      if (!r.ok) return null
      const body = text ? await r.text() : await r.json()
      if (file) { fs.mkdirSync(cacheDir, { recursive: true }); fs.writeFileSync(file, text ? body : JSON.stringify(body)) }
      return body
    } catch { await sleep(1500 * (a + 1)) }
  }
  return null
}
