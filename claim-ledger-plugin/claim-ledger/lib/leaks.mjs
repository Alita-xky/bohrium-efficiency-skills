// Scan what you are about to submit (folder, .zip, .pdf, media) for things that break
// double-blind review or leak secrets: names, emails, home paths, user names, keys,
// non-anonymous links, acknowledgments, and metadata fields carrying any of these.
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import zlib from 'node:zlib'
import { execFileSync } from 'node:child_process'

const TEXT_EXT = /\.(tex|bib|bbl|md|txt|py|js|mjs|ts|json|jsonl|yaml|yml|toml|cfg|ini|sh|ipynb|csv|tsv|html|css|sty|cls|log|r|m|jl|cpp|c|h)$/i
const SECRET = [
  ['OpenAI-style key', /\bsk-[A-Za-z0-9_-]{20,}/g],
  ['Anthropic key', /\bsk-ant-[A-Za-z0-9_-]{20,}/g],
  ['Hugging Face token', /\bhf_[A-Za-z0-9]{30,}/g],
  ['GitHub token', /\bgh[pousr]_[A-Za-z0-9]{30,}/g],
  ['AWS access key', /\bAKIA[0-9A-Z]{16}\b/g],
  ['Bohrium key', /\b(asp|cpa|cpk)_[A-Za-z0-9]{20,}/g],
  ['JWT', /\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}/g],
  ['private key block', /-----BEGIN [A-Z ]*PRIVATE KEY-----/g],
  ['password assignment', /\b(password|passwd|api_key|apikey|secret)\s*[:=]\s*["']?[^\s"']{6,}/gi],
]
const PATHS = [['home path', /(\/Users\/|\/home\/|C:\\\\Users\\\\|\/private\/var\/folders\/|\/mnt\/user\/)[A-Za-z0-9._-]+/g]]
const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g
const LINKS = /https?:\/\/(github\.com|gitlab\.com|huggingface\.co|scholar\.google\.[a-z.]+|[a-z0-9-]+\.github\.io)\/[A-Za-z0-9_.-]+/gi
const TEX_ONLY = [
  ['acknowledgments section', /\\(section|subsection|paragraph)\*?\{\s*acknowledg/i],
  ['self-identifying phrase', /\b(our (previous|prior|earlier) (work|paper)|in our (previous|prior) (work|paper)|we (previously|earlier) (showed|proposed))\b/i],
  ['grant number', /\b(grant|award) (no\.?|number|#)\s*[A-Z0-9-]{4,}/i],
  ['non-anonymous option', /\\usepackage\[[^\]]*\b(final|camera|preprint)\b[^\]]*\]\{(aaai\w*|neurips\w*|icml\w*|iclr\w*|cvpr\w*|acl\w*)\}/i],
]

const mask = (s) => (s.length <= 10 ? s.slice(0, 2) + '…' : s.slice(0, 6) + '…' + s.slice(-3))

export function defaultIdentity() {
  const id = { strings: [], note: [] }
  try { id.strings.push(os.userInfo().username) } catch { /* none */ }
  for (const k of ['user.name', 'user.email']) {
    try { const v = execFileSync('git', ['config', '--get', k], { encoding: 'utf8' }).trim(); if (v) id.strings.push(v) } catch { /* no git */ }
  }
  return id
}

function scanText(text, where, identity, out, { isTex = false } = {}) {
  const lines = text.split('\n')
  const lineOf = (i) => text.slice(0, i).split('\n').length
  const push = (kind, severity, idx, match, secret = false) => out.push({ where, line: lineOf(idx), kind, severity, match: secret ? mask(match) : match.slice(0, 120), context: secret ? '' : (lines[lineOf(idx) - 1] || '').trim().slice(0, 160) })
  for (const [kind, re] of SECRET) for (const m of text.matchAll(re)) {
    if (kind === 'password assignment') {
      const val = m[0].split(/[:=]/).slice(1).join('=').trim().replace(/^["']/, '')
      // code expressions and placeholders are not secrets: opts.apiKey, process.env.X, ${...}, <your key>, ...
      if (/[.(){}$|\\[\]<>]|^(none|null|true|false|undefined|your|xxx|changeme|example)/i.test(val)) continue
    }
    push(kind, 'secret', m.index, m[0], true)
  }
  for (const [kind, re] of PATHS) for (const m of text.matchAll(re)) push(kind, 'identity', m.index, m[0])
  for (const m of text.matchAll(EMAIL)) if (!/example\.(com|org)|noreply|@(\d|x)/i.test(m[0])) push('email address', 'identity', m.index, m[0])
  for (const m of text.matchAll(LINKS)) if (!/anonymous|4open|anon/i.test(m[0])) push('non-anonymous link', 'review', m.index, m[0])
  for (const s of identity.strings || []) {
    if (!s || s.length < 3) continue
    const re = new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi')
    for (const m of text.matchAll(re)) {
      const ln = lineOf(m.index)
      if (out.some((f) => f.where === where && f.line === ln && f.kind === 'home path' && f.match.includes(m[0]))) continue
      push('your name / user name', 'identity', m.index, m[0])
    }
  }
  if (isTex) for (const [kind, re] of TEX_ONLY) { const m = text.match(re); if (m) push(kind, 'review', m.index, m[0]) }
}

// Media and other binary files: metadata is mostly plain ASCII/UTF-16 inside the bytes.
function scanBinary(buf, where, identity, out) {
  const ascii = buf.toString('latin1')
  const utf16 = buf.length < 50_000_000 ? buf.toString('utf16le') : ''
  for (const [hay, enc] of [[ascii, 'bytes'], [utf16, 'utf16']]) {
    for (const [kind, re] of PATHS) for (const m of hay.matchAll(re)) out.push({ where, offset: m.index, kind: `${kind} in file metadata (${enc})`, severity: 'identity', match: m[0] })
    for (const s of identity.strings || []) {
      if (!s || s.length < 3) continue
      const i = hay.toLowerCase().indexOf(s.toLowerCase())
      if (i >= 0) out.push({ where, offset: i, kind: `your name / user name in file data (${enc})`, severity: 'identity', match: hay.slice(i, i + s.length), context: hay.slice(Math.max(0, i - 30), i + s.length + 30).replace(/[^\x20-\x7e]/g, '.') })
    }
  }
}

function pdfInfo(file) {
  const info = {}
  try {
    const txt = execFileSync('pdfinfo', ['-isodates', file], { encoding: 'utf8' })
    for (const l of txt.split('\n')) { const m = l.match(/^([A-Za-z ]+):\s+(.*)$/); if (m) info[m[1].trim()] = m[2].trim() }
  } catch {
    const raw = fs.readFileSync(file).toString('latin1')
    for (const k of ['Author', 'Creator', 'Producer', 'Title', 'Subject', 'Keywords']) { const m = raw.match(new RegExp(`/${k}\\s*\\(([^)]*)\\)`)); if (m) info[k] = m[1] }
  }
  return info
}

function pdfText(file) {
  try { return execFileSync('pdftotext', ['-q', file, '-'], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 }) } catch { return null }
}

// Minimal ZIP reader (central directory; stored and deflated entries).
export function readZip(file) {
  const b = fs.readFileSync(file)
  let eocd = -1
  for (let i = b.length - 22; i >= Math.max(0, b.length - 70000); i--) if (b.readUInt32LE(i) === 0x06054b50) { eocd = i; break }
  if (eocd < 0) throw new Error('not a zip file')
  const n = b.readUInt16LE(eocd + 10)
  let p = b.readUInt32LE(eocd + 16)
  const entries = []
  for (let k = 0; k < n; k++) {
    const method = b.readUInt16LE(p + 10), csize = b.readUInt32LE(p + 20), nameLen = b.readUInt16LE(p + 28), extraLen = b.readUInt16LE(p + 30), commLen = b.readUInt16LE(p + 32), local = b.readUInt32LE(p + 42)
    const name = b.toString('utf8', p + 46, p + 46 + nameLen)
    p += 46 + nameLen + extraLen + commLen
    entries.push({
      name,
      read() {
        const ln = b.readUInt16LE(local + 26), le = b.readUInt16LE(local + 28)
        const data = b.subarray(local + 30 + ln + le, local + 30 + ln + le + csize)
        return method === 0 ? data : method === 8 ? zlib.inflateRawSync(data) : null
      },
    })
  }
  return entries
}

function scanFile(name, buf, identity, out, files) {
  files.push(name)
  const base = path.basename(name)
  if (/\.(log|aux|blg|out|fls|fdb_latexmk|synctex\.gz|toc|pyc)$/i.test(name)) out.push({ where: name, kind: 'build / cache file (usually carries local paths; leave it out of the package)', severity: 'review', match: base })
  if (/(^|\/)(\.git|__MACOSX)(\/|$)|\.DS_Store$/.test(name)) out.push({ where: name, kind: 'system or version-control file (may carry names, history, paths)', severity: 'review', match: base })
  if (/\.pdf$/i.test(name)) {
    const tmp = path.join(os.tmpdir(), `cl-${process.pid}-${files.length}.pdf`)
    fs.writeFileSync(tmp, buf)
    const info = pdfInfo(tmp)
    for (const [k, v] of Object.entries(info)) {
      if (!/^(Author|Creator|Producer|Title|Subject|Keywords)$/.test(k) || !v) continue
      const sub = []
      scanText(v, `${name} [PDF ${k}]`, identity, sub)
      out.push(...sub)
      if (k === 'Author' && v.trim()) out.push({ where: `${name} [PDF Author]`, kind: 'PDF author field is set', severity: 'identity', match: v })
    }
    const text = pdfText(tmp)
    if (text) scanText(text, `${name} [PDF text]`, identity, out)
    fs.rmSync(tmp, { force: true })
    return
  }
  if (TEXT_EXT.test(name) && buf.length < 20_000_000) { scanText(buf.toString('utf8'), name, identity, out, { isTex: /\.tex$/i.test(name) }); return }
  if (/\.zip$/i.test(name)) return // nested archives: listed only
  scanBinary(buf, name, identity, out)
}

export function scanPackage(target, { identity = defaultIdentity() } = {}) {
  const out = [], files = []
  const st = fs.statSync(target)
  if (st.isDirectory()) {
    const walk = (p) => { for (const f of fs.readdirSync(p)) { const q = path.join(p, f); const s = fs.statSync(q); if (s.isDirectory()) { if (f === '.git') { out.push({ where: path.relative(target, q), kind: 'git folder inside the package (history has names and emails)', severity: 'identity', match: '.git' }); continue } walk(q) } else scanFile(path.relative(target, q), fs.readFileSync(q), identity, out, files) } }
    walk(target)
  } else if (/\.zip$/i.test(target)) {
    for (const e of readZip(target)) { if (e.name.endsWith('/')) continue; const data = e.read(); if (data) scanFile(e.name, data, identity, out, files) }
  } else scanFile(path.basename(target), fs.readFileSync(target), identity, out, files)
  return { target, files: files.length, findings: out }
}
