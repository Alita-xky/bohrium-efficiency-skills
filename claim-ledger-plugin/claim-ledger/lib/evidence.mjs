// Index every number in a set of result files (JSON, CSV/TSV, Markdown/text) with an
// address that can be read again later: JSON path, CSV row+column, or line number.
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'

export const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex').slice(0, 16)

const EXT = /\.(json|csv|tsv|md|txt|log)$/i

export function listFiles(roots, { maxBytes = 2_000_000, exclude = /(^|\/)(node_modules|\.git|__pycache__|\.cache)(\/|$)/ } = {}) {
  const out = []
  const walk = (p) => {
    if (exclude.test(p)) return
    const st = fs.statSync(p)
    if (st.isDirectory()) { for (const f of fs.readdirSync(p)) walk(path.join(p, f)); return }
    if (EXT.test(p) && st.size <= maxBytes) out.push(path.resolve(p))
  }
  for (const r of [].concat(roots)) if (fs.existsSync(r)) walk(r)
  return out
}

// raw = the value sits inside a long list of records (raw data, not a summary statistic)
function jsonLeaves(v, pre, out, raw = false) {
  if (typeof v === 'number' && Number.isFinite(v)) out.push({ addr: pre, value: v, raw })
  else if (typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v.trim())) out.push({ addr: pre, value: +v, raw })
  else if (Array.isArray(v)) v.forEach((x, i) => jsonLeaves(x, `${pre}[${i}]`, out, raw || (v.length > 20 && x && typeof x === 'object')))
  else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) jsonLeaves(x, pre ? `${pre}.${k}` : k, out, raw)
}

function csvRows(text, sep) {
  return text.split(/\r?\n/).filter(Boolean).map((l) => l.split(sep).map((c) => c.trim().replace(/^"|"$/g, '')))
}

export function indexFile(file) {
  const r = indexFileInner(file)
  r.mtime = fs.statSync(file).mtime.toISOString()
  return r
}

function indexFileInner(file) {
  const raw = fs.readFileSync(file)
  const text = raw.toString('utf8')
  const items = []
  const ext = path.extname(file).toLowerCase()
  if (ext === '.json') {
    let data
    try { data = JSON.parse(text) } catch {
      // JSON lines
      text.split('\n').forEach((l, i) => { try { jsonLeaves(JSON.parse(l), `#${i + 1}`, items, true) } catch { /* skip */ } })
      return { file, hash: sha(raw), kind: 'jsonl', items }
    }
    jsonLeaves(data, '', items)
    return { file, hash: sha(raw), kind: 'json', items }
  }
  if (ext === '.csv' || ext === '.tsv') {
    const rows = csvRows(text, ext === '.tsv' ? '\t' : ',')
    const head = rows[0] || []
    rows.slice(1).forEach((r, i) => r.forEach((c, j) => {
      if (/^-?\d+(\.\d+)?%?$/.test(c)) items.push({ addr: `row ${i + 1} (${r[0]}) / ${head[j] || 'col ' + (j + 1)}`, value: parseFloat(c), rowKey: r[0], col: head[j] })
    }))
    return { file, hash: sha(raw), kind: 'csv', items }
  }
  text.split('\n').forEach((l, i) => {
    for (const m of l.matchAll(/(?<![\w.])-?(?:\d+(?:\.\d+)?|\.\d+)(?![\w.])/g)) items.push({ addr: `line ${i + 1} col ${m.index + 1}`, value: parseFloat(m[0]), lineText: l.slice(0, 240), at: m.index, text: true })
  })
  return { file, hash: sha(raw), kind: 'text', items }
}

export function buildIndex(roots, opt) {
  return listFiles(roots, opt).map(indexFile)
}

// Read one address again (for staleness checks).
export function readAddress(file, addr) {
  if (!fs.existsSync(file)) return { missing: true }
  const idx = indexFile(file)
  const it = idx.items.find((x) => x.addr === addr)
  return it ? { value: it.value, hash: idx.hash } : { gone: true, hash: idx.hash }
}

// The words result files use to name things: per file and depth of the JSON path,
// the set of sibling keys (models, conditions, metrics...). Used to make labels speak
// the files' language and to reject candidates naming a different model/condition.
export function vocabulary(index) {
  const dims = []
  for (const f of index) {
    if (f.kind !== 'json') continue
    const byDepth = new Map()
    for (const it of f.items) {
      if (it.raw) continue
      it.addr.split(/[./]/).forEach((seg, d) => {
        const v = seg.replace(/\[\d+\]$/, '')
        if (!v || /^\d+$/.test(v)) return
        if (!byDepth.has(d)) byDepth.set(d, new Set())
        byDepth.get(d).add(v)
      })
    }
    for (const [d, set] of byDepth) if (set.size >= 2 && set.size <= 40) dims.push({ file: f.file, depth: d, values: [...set] })
  }
  return dims
}
