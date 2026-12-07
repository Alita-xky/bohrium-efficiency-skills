// One small interface for the two model steps (reading claims, judging support).
// Backends:
//   dsh         - the model configured in DeepSeek Harness (used inside DSH; key stays in DSH)
//   openai      - any OpenAI-compatible endpoint from env (CLAIM_LEDGER_BASE_URL / _API_KEY / _MODEL)
//   claude-cli  - local development only: Claude Code in print mode, tools off
//   none        - no model: callers fall back to rule-based output and mark items "needs a person"
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import crypto from 'node:crypto'

export function extractJson(text) {
  if (!text) return null
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/)
  const body = fenced ? fenced[1] : text
  const start = body.search(/[[{]/)
  if (start < 0) return null
  for (let end = body.length; end > start; end--) {
    const ch = body[end - 1]
    if (ch !== '}' && ch !== ']') continue
    try { return JSON.parse(body.slice(start, end)) } catch { /* keep shrinking */ }
  }
  return null
}

function findClaude() {
  if (process.env.CLAUDE_CODE_EXECPATH && fs.existsSync(process.env.CLAUDE_CODE_EXECPATH)) return process.env.CLAUDE_CODE_EXECPATH
  const base = path.join(os.homedir(), '.vscode', 'extensions')
  const dirs = fs.existsSync(base) ? fs.readdirSync(base).filter((d) => d.startsWith('anthropic.claude-code-')).sort().reverse() : []
  for (const d of dirs) { const p = path.join(base, d, 'resources', 'native-binary', 'claude'); if (fs.existsSync(p)) return p }
  return 'claude'
}

function claudeCli({ system, prompt, model = 'haiku', timeoutMs = 180000 }) {
  return new Promise((resolve, reject) => {
    const args = ['-p', '--output-format', 'json', '--model', model, '--tools', '', '--strict-mcp-config', '--setting-sources', '',
      '--disable-slash-commands', '--no-session-persistence', '--system-prompt', system]
    const child = spawn(findClaude(), args, { stdio: ['pipe', 'pipe', 'pipe'], cwd: os.tmpdir() })
    let out = '', err = ''
    const t = setTimeout(() => { child.kill('SIGKILL'); reject(new Error('claude-cli timeout')) }, timeoutMs)
    child.stdout.on('data', (d) => { out += d })
    child.stderr.on('data', (d) => { err += d })
    child.on('close', (code) => {
      clearTimeout(t)
      const j = extractJson(out)
      if (code !== 0 || !j) return reject(new Error(`claude-cli exit ${code}: ${(err || out).slice(0, 300)}`))
      resolve({ text: j.result || '', usage: { input: j.usage?.input_tokens, output: j.usage?.output_tokens, cost_usd: j.total_cost_usd } })
    })
    child.stdin.end(prompt)
  })
}

async function openaiCompat({ system, prompt, model, baseUrl, apiKey, timeoutMs = 180000 }) {
  const r = await fetch(`${baseUrl.replace(/\/$/, '')}/chat/completions`, {
    method: 'POST', signal: AbortSignal.timeout(timeoutMs),
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${apiKey}` },
    body: JSON.stringify({ model, temperature: 0, messages: [{ role: 'system', content: system }, { role: 'user', content: prompt }] }),
  })
  if (!r.ok) throw new Error(`model HTTP ${r.status}`)
  const j = await r.json()
  return { text: j.choices?.[0]?.message?.content || '', usage: { input: j.usage?.prompt_tokens, output: j.usage?.completion_tokens } }
}

async function dshStream(ctx, { system, prompt, provider, model, signal }) {
  let text = ''
  let usage = {}
  for await (const chunk of ctx.llm.stream({
    provider, model, system, temperature: 0, signal,
    messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }],
  })) {
    if (chunk.type === 'text-delta') text += chunk.text ?? ''
    else if (chunk.type === 'usage') usage = chunk.usage || {}
    else if (chunk.type === 'finish' && chunk.reason && !['stop', 'end_turn', 'length', 'max_tokens'].includes(chunk.reason.kind)) {
      if (/error|refus|abort|cancel/i.test(String(chunk.reason.kind))) throw new Error(`model finished with ${chunk.reason.kind}: ${chunk.reason.message || ''}`)
    }
  }
  return { text, usage: { input: usage.inputTokens ?? usage.input, output: usage.outputTokens ?? usage.output } }
}

// Returns an object with ask({system, prompt}) -> {text, json, usage}; logs every call.
export function makeModel(opts = {}) {
  const backend = opts.backend || process.env.CLAIM_LEDGER_BACKEND || 'none'
  const log = opts.logFile
  const calls = []
  async function ask({ system, prompt, tag }) {
    if (backend === 'none') return null
    // same question, same model -> same answer from the cache (re-runs are free and reproducible)
    const ck = opts.cacheDir ? path.join(opts.cacheDir, crypto.createHash('sha1').update([backend, opts.model, system, prompt].join('\u0000')).digest('hex').slice(0, 24) + '.json') : null
    if (ck && fs.existsSync(ck)) { const c = JSON.parse(fs.readFileSync(ck, 'utf8')); calls.push({ tag, backend, cached: true, ms: 0, usage: {}, reply: c.text }); return { ...c, json: extractJson(c.text), cached: true } }
    // offline demo mode: only cached answers, never a network call
    if (process.env.CLAIM_LEDGER_OFFLINE === '1') throw new Error('offline mode: no cached answer for this question')
    const t0 = Date.now()
    let res
    if (backend === 'claude-cli') res = await claudeCli({ system, prompt, model: opts.model || 'haiku' })
    else if (backend === 'openai') res = await openaiCompat({ system, prompt, model: opts.model || process.env.CLAIM_LEDGER_MODEL, baseUrl: opts.baseUrl || process.env.CLAIM_LEDGER_BASE_URL, apiKey: opts.apiKey || process.env.CLAIM_LEDGER_API_KEY })
    else if (backend === 'dsh') res = await dshStream(opts.ctx, { system, prompt, provider: opts.provider, model: opts.model, signal: opts.signal })
    else throw new Error(`unknown backend ${backend}`)
    const rec = { tag, backend, model: opts.model || null, ms: Date.now() - t0, usage: res.usage, prompt_chars: prompt.length, reply: res.text }
    calls.push(rec)
    if (log) fs.appendFileSync(log, JSON.stringify({ ...rec, system: system.slice(0, 200), prompt }) + '\n')
    if (ck) { fs.mkdirSync(path.dirname(ck), { recursive: true }); fs.writeFileSync(ck, JSON.stringify({ text: res.text, usage: res.usage })) }
    return { ...res, json: extractJson(res.text) }
  }
  return { backend, model: opts.model || process.env.CLAIM_LEDGER_MODEL || '', provider: opts.provider || '', ask, calls }
}

// Run fn over items with at most n in flight (model calls are the slow part).
export async function pool(items, n, fn) {
  let i = 0
  const run = async () => { while (i < items.length) { const k = i++; await fn(items[k], k) } }
  await Promise.all(Array.from({ length: Math.max(1, Math.min(n, items.length)) }, run))
}
