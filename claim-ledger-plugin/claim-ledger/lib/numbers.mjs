// Bind each number in the paper to the result-file value it came from, and later tell
// which numbers went stale because the result files changed.
import fs from 'node:fs'
import path from 'node:path'
import { readAddress, sha } from './evidence.mjs'
import { pool } from './llm.mjs'

const tok = (s = '') => String(s ?? '').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z0-9+]+/).flatMap((t) => (t.includes('+') && t.length > 1 ? [t, ...t.split('+').filter(Boolean)] : [t])).filter((t) => t && !/^\d+$/.test(t))
// address words that say nothing about which quantity it is
const GENERIC = new Set('mean value val stats stat all line row col results result full summary data json md txt csv pct percent count counts num total n'.split(' '))
const STOP = new Set('the and of in to for with on at by from as is are was were be this that we our a an or vs than more less after before into per each all'.split(' '))

const REF_BEFORE = /(Figure|Fig\.|Table|Tab\.|Section|Sec\.|Eq\.|Equation|Appendix|page|pages|step|Step|Level|level|v|version|Claude Code|图|表|第|公式|式|附录|章|节)\s*$/i

// Which dimension values does a label name? Aliases ("Pin+" -> "S+PinHard") are applied longest first.
export function mentioned(label, dims, aliases = {}) {
  let text = ` ${String(label || '')} `
  const hits = new Set()
  for (const k of Object.keys(aliases).sort((a, b) => b.length - a.length)) {
    const re = new RegExp(`(?<![A-Za-z0-9+_-])${k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9+_-])`, 'gi')
    if (re.test(text)) { hits.add(aliases[k]); text = text.replace(re, ' ') }
  }
  const all = new Set(dims.flatMap((d) => d.values))
  for (const v of all) {
    if (v.length < 2) continue
    const re = new RegExp(`(?<![A-Za-z0-9+_-])${v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9+_-])`, 'i')
    if (re.test(text)) hits.add(v)
  }
  return hits
}

// A candidate conflicts when, for some dimension, the label names exactly one value and the address holds another.
export function conflicts(addr, hits, dims, file) {
  const segs = addr.split(/[./]/).map((x) => x.replace(/\[\d+\]$/, ''))
  for (const d of dims) {
    if (d.file !== file) continue
    const named = d.values.filter((v) => hits.has(v))
    if (named.length !== 1) continue
    const seg = segs[d.depth]
    const n0 = named[0]
    // the named value sits at another level of this address (e.g. tests.llama2-7b.x): not a conflict
    if (segs.some((g) => g === n0 || g.startsWith(n0 + '_'))) continue
    const family = seg && (seg.startsWith(n0 + '_') || n0.startsWith(seg + '_')) // rc vs rc_vs_S: same family
    if (seg && d.values.includes(seg) && seg !== n0 && !family) return `${seg} ≠ ${n0}`
  }
  return null
}

export function roundTo(v, d) { const f = 10 ** d; return Math.round(v * f) / f }

// Does an evidence value print as the paper's number?
export function valueMatches(n, v) {
  const target = n.value
  const d = n.decimals
  const tests = [['', v]]
  const countLike = /\b(count|cases?|number of|replies|sessions|samples|messages|instructions|revisions|items|n)\b/i.test(n.label || '')
  const pctHint = n.unit === '%' || /%|percent|rate|share|accuracy|\bacc\b|\bRC\b|\bOR\b|stale|compliance|resistance/i.test(`${n.label || ''} ${n.context || ''}`)
  // table cells are usually percentages when the result file holds fractions
  const tableCell = n.col != null && n.row != null && Math.abs(target) > 1 && d >= 1
  if (Math.abs(v) <= 1 && !countLike && (pctHint || tableCell)) tests.push(['×100', v * 100])
  for (const [how, x] of tests) {
    if (Math.abs(roundTo(x, d) - Math.abs(target) * Math.sign(target || 1)) < 1e-9) return how || 'exact'
    if (d === 0 && Math.abs(x - target) < 1e-9) return how || 'exact'
  }
  return null
}

function aliasTokens(words, aliases) {
  const out = new Set(words)
  for (const w of words) for (const [k, v] of Object.entries(aliases || {})) if (tok(k).join(' ') === w || k.toLowerCase() === w) tok(v).forEach((t) => out.add(t))
  return out
}

export function contextScore(n, item, file, aliases) {
  const labelRaw = [n.row, n.part, n.col].filter(Boolean).join(' ') || n.context
  const words = tok(labelRaw).filter((w) => !STOP.has(w))
  // aliases are keyed by the label text as written ("Summ.", "Pin+"), so also try whole labels
  const whole = [n.row, n.col, n.part, ...(n.row || '').split('/')].filter(Boolean).map((s) => s.trim())
  const A = aliasTokens(words, aliases)
  for (const w of whole) if (aliases?.[w]) tok(aliases[w]).forEach((t) => A.add(t))
  // for a line of text, only its head ("- prohibition:") and the words just before the number describe it
  let local = ''
  if (item.lineText != null) {
    const head = (item.lineText.match(/^[-*#\s]*([^:=]{1,40})[:=]/) || [])[1] || ''
    const pre = item.lineText.slice(0, item.at ?? 0).split(/[,;(]/).pop()
    local = `${head} ${pre}`
  }
  const addrList = [...tok(item.lineText != null ? local : item.addr), ...tok(item.rowKey), ...tok(item.col)].filter((t) => !GENERIC.has(t))
  const addr = new Set(addrList)
  const fileT = new Set(tok(path.basename(file)))
  let s = 0
  const used = new Set()
  for (const w of A) {
    if (addr.has(w)) { s += 2; used.add(w) }
    else if (w.length >= 3) {
      const a = [...addr].find((x) => x.length >= 3 && (x.startsWith(w) || w.startsWith(x)))
      if (a) { s += 1.2; used.add(a) } else if (fileT.has(w)) s += 0.5
    } else if (fileT.has(w)) s += 0.5
  }
  // in a line of text, the word right before the number naming the label part is strong evidence ("NEW_ONLY 26")
  if (item.lineText != null) {
    const before = tok(item.lineText.slice(0, item.at ?? 0)).filter((t) => !GENERIC.has(t)).slice(-2)
    const partT = tok(n.part || '').filter((w) => !STOP.has(w))
    if (partT.length && before.some((b) => partT.some((w) => b === w || (w.length >= 3 && b.startsWith(w))))) s += 1.5
  }
  // address words the label does not explain (another model, another condition) cost points
  const unexplained = [...addr].filter((a) => !used.has(a) && !STOP.has(a) && !(a.includes('+') && a.split('+').every((p) => !p || used.has(p))))
  s -= 0.6 * unexplained.length
  return s
}

export function traceNumbers(paper, index, { aliases = {}, minScore = 2, dims = [] } = {}) {
  const out = []
  for (const s of paper.sentences) {
    for (const n of s.numbers || []) {
      const rec = { id: `${s.id}#${out.filter((o) => o.sentence_id === s.id).length + 1}`, sentence_id: s.id, file: s.file, line: s.line, kind: s.kind, shown: n.shown, value: n.value, decimals: n.decimals, unit: n.unit, row: n.row, col: n.col, part: n.part, context: n.context, sentence: s.text, cellText: n.cell != null ? s.cells?.[n.cell] : undefined }
      const before = s.text.slice(Math.max(0, n.index - 14), n.index)
      if (s.kind === 'prose' && REF_BEFORE.test(before)) { rec.status = 'reference'; out.push(rec); continue }
      if (n.isResult === false) { rec.status = 'design'; rec.label = n.label; out.push(rec); continue }
      rec.label = n.label
      const cands = []
      let rec_coinc = 0, rec_conflict = 0
      const hits = mentioned([n.row, n.col, n.part, n.label, s.kind === 'table-row' ? '' : ''].filter(Boolean).join(' | '), dims, aliases)
      for (const f of index) for (const it of f.items) {
        const how = valueMatches(n, it.value)
        if (!how) continue
        if (dims.length && !it.text && conflicts(it.addr, hits, dims, f.file)) { rec_conflict++; continue }
        const score = contextScore(n, it, f.file, aliases)
        // raw records and free text only count when their labels fit; otherwise it is a coincidence of digits
        if ((it.raw || it.text) && score < minScore) { rec_coinc++; continue }
        cands.push({ file: f.file, hash: f.hash, mtime: f.mtime, addr: it.addr, value: it.value, how, score, raw: !!it.raw, text: !!it.text, lineText: it.lineText })
      }
      cands.sort((a, b) => b.score - a.score)
      rec.n_value_matches = cands.length
      rec.n_coincidences = rec_coinc
      rec.n_conflicts = rec_conflict
      rec.names = [...hits]
      const structured = cands.some((c) => !c.text && c.score >= 1)
      rec.candidates = s.kind === 'prose' ? cands.filter((c) => (!c.text || (c.score >= minScore && !structured))).slice(0, 14) : cands.filter((c) => c.score >= 1 || cands.length <= 3).slice(0, 8)
      if (!rec.candidates.length) {
        rec.status = 'no_source'
        // near miss: a value whose labels fit well but prints differently -> likely a typo or an old number
        let best = null
        // only for table cells: their row/column labels are precise enough to name the intended field
        if (s.kind === 'table-row') for (const f of index) for (const it of f.items) {
          if (it.raw || it.text) continue
          if (dims.length && conflicts(it.addr, hits, dims, f.file)) continue
          const sc = contextScore(n, it, f.file, aliases)
          if (sc < minScore + 2) continue
          const pv = n.unit === '%' || (Math.abs(it.value) <= 1 && Math.abs(n.value) > 1) ? it.value * 100 : it.value
          const rel = Math.abs(pv - n.value) / Math.max(1e-9, Math.abs(n.value))
          if (roundTo(pv, n.decimals) === n.value) continue // prints the same: rejected for another reason, not a typo
          if (rel > 0 && rel < 0.25 && (!best || sc > best.score || (sc === best.score && rel < best.rel))) best = { file: f.file, hash: f.hash, addr: it.addr, value: it.value, score: sc, rel, prints: roundTo(pv, n.decimals) }
        }
        if (best) { rec.status = 'mismatch'; rec.near = best }
      }
      else if (s.kind === 'prose') rec.status = 'ambiguous' // prose labels are free text: let the model pick, code checks the pick
      else {
        const top = cands[0].score
        const tied = cands.filter((c) => c.score >= top - 0.01)
        const key = (c) => tok(c.addr).filter((t) => !GENERIC.has(t)).sort().join(' ')
        const sameQuantity = tied.every((c) => key(c) === key(tied[0]) && c.value === tied[0].value)
        if (top >= minScore && (tied.length === 1 || sameQuantity)) { rec.status = 'bound'; rec.evidence = tied.sort((a, b) => a.addr.length - b.addr.length)[0]; rec.also = tied.length > 1 ? tied.slice(1).map((c) => `${path.basename(c.file)} :: ${c.addr}`) : undefined; rec.by = 'rule' }
        else rec.status = 'ambiguous'
      }
      out.push(rec)
    }
  }
  return rowConsistency(out)
}

// Row consistency: in one table row, if some numbers found a source and others did not,
// the found ones may be coincidences in an older or different file. Run after every binding step.
export function rowConsistency(traces) {
  const rows = new Map()
  for (const t of traces) if (t.kind === 'table-row') { if (!rows.has(t.sentence_id)) rows.set(t.sentence_id, []); rows.get(t.sentence_id).push(t) }
  for (const row of rows.values()) {
    const live = row.filter((o) => o.status !== 'design' && o.status !== 'reference')
    const bound = live.filter((o) => o.status === 'bound')
    const missing = live.filter((o) => o.status === 'no_source') // a mismatch found its field: it confirms the row's source
    if (!bound.length || !missing.length) continue
    for (const o of bound) {
      o.status = 'ambiguous'
      o.candidates = [o.evidence]
      o.why = `同一行还有 ${missing.length} 个数在结果文件里找不到；这个出处（${path.basename(o.evidence.file)}，修改于 ${String(o.evidence.mtime || '').slice(0, 10)}）可能是旧版本或巧合，请确认`
      o.evidence = undefined
      o.row_check = true
    }
  }
  return traces
}

const PICK_SYSTEM = `You link a number printed in a research paper to the result-file value it came from.
You get the paper sentence (or table row with its row and column labels) and a numbered list of candidate values
from result files (file + address). Pick the candidate that this printed number reports. Rounding is already
checked: every candidate prints as this number. The address must name the same model, condition, subset and metric
as the sentence; a count must come from a count field, a p-value from a test field, a percentage from a rate field.
Many candidates are coincidences (another model or condition whose value happens to print the same). If none
names the same quantity, answer 0: an honest "no source" is better than a coincidence.
Answer with JSON only: {"pick": <candidate number or 0 if none fits>, "why": "<short>"}`

// Ask a model only for numbers the rules could not settle.
export async function resolveAmbiguous(traces, model, { max = 400, concurrency = 4, aliases = {}, dims = [] } = {}) {
  const aliasLine = Object.keys(aliases).length ? `\nPaper wording -> result-file key: ${Object.entries(aliases).map(([k, v]) => `${k} -> ${v}`).join('; ')}` : ''
  if (!model || model.backend === 'none') return traces
  const todo = traces.filter((t) => t.status === 'ambiguous' && !t.row_check).slice(0, max)
  await pool(todo, concurrency, async (t) => {
    const list = t.candidates.map((c, i) => `${i + 1}. ${path.basename(c.file)} :: ${c.addr} = ${c.value}${c.how === '×100' ? ' (as percent)' : ''}`).join('\n')
    const where = t.kind === 'table-row' ? `Table row "${t.row}"${t.part ? `, part "${t.part}"` : ''}, column "${t.col}"` : `Sentence: ${t.sentence}\nThis number (in context): …${t.context}…${t.label ? `\nWhat it measures: ${t.label}` : ''}`
    try {
      const r = await model.ask({ system: PICK_SYSTEM, tag: `number:${t.id}`, prompt: `Printed number: ${t.shown}\n${where}${aliasLine}\n\nCandidates:\n${list}` })
      const k = +r?.json?.pick
      if (k >= 1 && k <= t.candidates.length) { t.status = 'bound'; t.evidence = t.candidates[k - 1]; t.by = 'model'; t.why = r.json.why }
      else { t.status = 'no_source'; t.by = 'model'; t.why = r?.json?.why || 'model found no fitting candidate' }
    } catch (e) { t.why = `model error: ${e.message}` }
  })
  return traces
}

// The lock file records which value each printed number was taken from.
export function makeLock(traces, paperMain) {
  return {
    version: 1, paper: paperMain, created: new Date().toISOString(),
    bindings: traces.filter((t) => t.status === 'bound').map((t) => ({ id: t.id, sentence: t.sentence.slice(0, 240), row: t.row, col: t.col, part: t.part, label: t.label, shown: t.shown, decimals: t.decimals, unit: t.unit, context: t.context, evidence: { file: t.evidence.file, addr: t.evidence.addr, value: t.evidence.value, hash: t.evidence.hash, how: t.evidence.how }, by: t.by })),
  }
}

// Re-read every bound value; report numbers whose source changed so the print is now wrong.
export function checkStale(lock) {
  const out = []
  for (const b of lock.bindings) {
    const now = readAddress(b.evidence.file, b.evidence.addr)
    const r = { ...b, now }
    if (now.missing) r.status = 'source_missing'
    else if (now.gone) r.status = 'address_gone'
    else {
      const printed = { value: parseFloat(b.shown.replace(/[^\d.\-]/g, '')), decimals: b.decimals, unit: b.unit, context: b.context || '', row: b.row, col: b.col, label: b.label }
      // the binding said how the value prints (as is, or x100); re-check the same way
      const ok = b.evidence.how === '×100' ? roundTo(now.value * 100, b.decimals) === printed.value : valueMatches(printed, now.value)
      r.status = ok ? (now.hash !== b.evidence.hash ? 'ok_file_changed' : 'ok') : 'stale'
      if (!ok) r.should_print = b.evidence.how === '×100' ? roundTo(now.value * 100, b.decimals) : roundTo(now.value, b.decimals)
    }
    out.push(r)
  }
  return out
}

export function saveJson(p, obj) { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, JSON.stringify(obj, null, 1)) }
export { sha }

const LABEL_SYSTEM = `You label the numbers in one sentence of a research paper so each can be matched to a results file.
For every listed number say what quantity it reports. Answer with JSON only:
{"numbers": [{"i": <index>, "result": true|false, "label": "<words that identify the quantity: model, condition, metric, subset; use the result-file keys listed below when one applies, e.g. 'sonnet | S+PinHard | rc', otherwise plain words>"}]}
"result": false for numbers that describe the study design or text rather than a measured result
(sample sizes chosen in advance, number of models, page counts, dates, versions, list positions).`

// One model call per prose sentence: what does each number measure? Fills n.row with the label.
export async function labelProse(paper, model, { onProgress, concurrency = 4, dims = [], aliases = {} } = {}) {
  const vocab = dims.length ? 'Result files name things with these keys (use them in labels when they apply):\n' + [...new Map(dims.map((d) => [d.values.slice().sort().join(','), d])).values()].slice(0, 12).map((d) => `- ${d.values.slice(0, 30).join(', ')}`).join('\n') + (Object.keys(aliases).length ? `\nPaper wording -> key: ${Object.entries(aliases).map(([k, v]) => `${k} -> ${v}`).join('; ')}` : '') : ''
  if (!model || model.backend === 'none') return 0
  let calls = 0
  await pool(paper.sentences.filter((s) => s.kind === 'prose' && s.numbers?.length), concurrency, async (s) => {
    const list = s.numbers.map((n, i) => `${i}: ${n.shown}  (…${n.context.trim()}…)`).join('\n')
    try {
      const r = await model.ask({ system: LABEL_SYSTEM, tag: `label:${s.id}`, prompt: `Sentence: ${s.text}\n\nNumbers:\n${list}${vocab ? `\n\n${vocab}` : ''}` })
      calls++
      for (const x of r?.json?.numbers || []) {
        const n = s.numbers[x.i]
        if (!n) continue
        n.label = x.label || ''
        n.isResult = x.result !== false
        if (n.label) n.row = n.label
      }
      onProgress?.(s)
    } catch { /* leave unlabeled */ }
  })
  return calls
}
