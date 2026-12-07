// Read a paper given only as PDF: body sentences with their citation markers and numbers,
// and the reference list turned into bib-like entries, so every other check runs unchanged.
// Needs `pdftotext` (poppler). Citation styles: numbered [3], [2, 5-7]; author-year
// (Smith et al., 2020; Lee and Kim 2021) and Smith et al. (2020).
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { numbersIn } from './tex.mjs'
import { pool } from './llm.mjs'

export function pdfText(file) {
  try { return execFileSync('pdftotext', ['-enc', 'UTF-8', file, '-'], { encoding: 'utf8', maxBuffer: 128 * 1024 * 1024 }) } catch (e) {
    throw new Error(`pdftotext 不可用或读取失败（PDF 输入需要安装 poppler）：${e.message.slice(0, 120)}`)
  }
}

// Paragraphs with page/line positions; hyphenated line breaks joined.
function paragraphs(text) {
  const pages = text.split('\f')
  const out = []
  pages.forEach((pg, pi) => {
    const lines = pg.split('\n')
    let buf = [], start = 0
    const flush = () => { if (buf.length) out.push({ page: pi + 1, line: start + 1, text: buf.join('\n') }); buf = [] }
    lines.forEach((l, li) => {
      const t = l.trim()
      if (!t) { flush(); return }
      if (/^\d{1,3}$/.test(t)) return // page numbers
      if (!buf.length) start = li
      buf.push(t)
    })
    flush()
  })
  // a line-end hyphen before a lowercase letter is a word break; before a capital it is a real hyphen
  return out.map((p) => ({ ...p, text: p.text.replace(/(\w)-\n([a-z])/g, '$1$2').replace(/(\w)-\n(\w)/g, '$1-$2').replace(/\n/g, ' ').replace(/\s+/g, ' ').trim() }))
}

const REF_HEAD = /^(\d+\.?\s*)?(references|bibliography|reference list|works cited|参考文献|参 考 文 献)$/i
const STOP_HEAD = /^(appendix|appendices|supplementary material|technical appendix|checklist|neurips paper checklist|附录.*|致谢|[A-H]\s+[A-Z][A-Za-z ]{3,60})$/i

// Split the raw text at the last "References" line: body text before, reference lines after
// (up to an appendix heading).
export function splitText(text) {
  const lines = text.split('\n')
  let r = -1
  lines.forEach((l, i) => { if (REF_HEAD.test(l.trim())) r = i })
  if (r < 0) return { body: text, refLines: [] }
  let end = lines.length
  for (let i = r + 1; i < lines.length; i++) if (STOP_HEAD.test(lines[i].trim()) && i > r + 3) { end = i; break }
  return { body: lines.slice(0, r).join('\n'), refLines: lines.slice(r + 1, end).map((l) => l.replace(/\f/g, '').trim()).filter((l) => l && !/^\d{1,3}$/.test(l)) }
}

// ---- reference list ----

const NUMBERED = /^\[(\d{1,3})\]\s*/
const ENTRY_START = /^(?:[A-Z][A-Za-z'’\-]+(?:\s[A-Z][A-Za-z'’\-]+)?,\s(?:[A-Z]\.|[A-Z][a-z]+)|[A-Z][A-Za-z&'’\- ]{1,60}\.\s(?:19|20)\d{2}[a-z]?\.)/

export function splitRefEntries(refLines) {
  const joinLines = (arr) => arr.reduce((acc, l) => (acc && /[A-Za-z]-$/.test(acc) ? (/^[a-z]/.test(l) ? acc.slice(0, -1) + l : acc + l) : acc ? `${acc} ${l}` : l), '')
  if (NUMBERED.test(refLines[0] || '')) {
    const groups = []
    for (const l of refLines) { if (NUMBERED.test(l) || !groups.length) groups.push([l]); else groups[groups.length - 1].push(l) }
    return { style: 'numbered', entries: groups.map((g) => joinLines(g)).filter((x) => NUMBERED.test(x)).map((s) => ({ n: +s.match(NUMBERED)[1], raw: s.replace(NUMBERED, '') })) }
  }
  const groups = []
  refLines.forEach((l, i) => {
    const prev = i ? refLines[i - 1] : ''
    const starts = !groups.length || (ENTRY_START.test(l) && /[.)]$/.test(prev))
    if (starts) groups.push([l]); else groups[groups.length - 1].push(l)
  })
  return { style: 'author-year', entries: groups.map((g) => ({ raw: joinLines(g) })).filter((e) => e.raw.length > 25) }
}

// Rule parse of one entry (fallback when no model): authors before the year, title after it.
function ruleParse(raw) {
  const ym = raw.match(/\b(19|20)\d{2}[a-z]?\b/)
  const year = ym ? ym[0].slice(0, 4) : ''
  let authorsPart = '', title = ''
  if (ym && ym.index < 400) {
    authorsPart = raw.slice(0, ym.index).replace(/[(.,\s]+$/, '')
    const after = raw.slice(ym.index + ym[0].length).replace(/^[).,:\s]+/, '')
    // title runs to the first ". " (a '?' or '!' inside the title does not end it)
    title = (after.match(/^[“"]?(.+?)(?:[.”"]\s|\.$|$)/) || [])[1] || ''
  } else {
    const parts = raw.split(/\.\s/)
    authorsPart = parts[0]; title = parts[1] || ''
  }
  // numbered styles often put the title in quotes or after authors with the year at the end
  const quoted = raw.match(/[“"]([^”"]{10,})[”"]/)
  if (quoted) title = quoted[1].replace(/[,.]$/, '')
  else if (!ym || ym.index > raw.length * 0.6) {
    const segs = raw.split(/\.\s+/)
    if (segs.length >= 3) { authorsPart = segs[0]; title = segs[1] }
  }
  let authors
  if (authorsPart.includes(';')) {
    // "Baumann, J.; Padmakumar, V.; and Koyejo, S." -> ["J. Baumann", ...]
    authors = authorsPart.split(/;\s*(?:and\s+)?/).map((a) => a.replace(/^and\s+/, '').trim()).filter(Boolean).map((a) => { const [last, first] = a.split(/,\s*/); return first ? `${first} ${last}` : last })
  } else if (/^[A-Z][A-Za-z'’\-]+,\s[A-Z]\./.test(authorsPart)) {
    // "Smith, J., Lee, K., and Kim, H."
    authors = [...authorsPart.matchAll(/([A-Z][A-Za-z'’\-]+),\s((?:[A-Z]\.\s?)+)/g)].map((m) => `${m[2].trim()} ${m[1]}`)
  } else {
    authors = authorsPart.replace(/\bet al\.?/g, '').split(/,\s(?:and\s)?|\sand\s/).map((s) => s.trim()).filter((s) => s && /[A-Za-z]/.test(s) && s.length < 60)
  }
  const arx = raw.match(/arXiv[:\s]*(\d{4}\.\d{4,5})/i)
  return { authors, year, title: title.trim(), arxiv: arx ? arx[1] : '' }
}

const PARSE_SYSTEM = `You turn reference-list entries copied from a PDF into structured records.
Answer with JSON only: {"refs": [{"i": <index>, "authors": ["First Last", ...], "year": "<yyyy or ''>", "title": "<paper title>", "venue": "<journal/conference or ''>", "arxiv": "<id like 2401.01234 or ''>"}]}
Copy the title exactly as printed (fix only line-break hyphens). Keep author order. Do not invent missing fields.`

export async function parseRefs(entries, model) {
  if (!model || model.backend === 'none') return entries.map((e) => ({ ...e, ...ruleParse(e.raw), by: 'rule' }))
  const out = entries.map((e) => ({ ...e }))
  const chunks = []
  for (let i = 0; i < out.length; i += 12) chunks.push(out.slice(i, i + 12).map((e, j) => ({ i: i + j, raw: e.raw })))
  await pool(chunks, 4, async (chunk) => {
    try {
      const r = await model.ask({ system: PARSE_SYSTEM, tag: `refs:${chunk[0].i}`, prompt: chunk.map((c) => `${c.i}: ${c.raw}`).join('\n') })
      for (const x of r?.json?.refs || []) if (out[x.i]) Object.assign(out[x.i], { authors: x.authors || [], year: String(x.year || ''), title: x.title || '', venue: x.venue || '', arxiv: x.arxiv || '', by: 'model' })
    } catch { /* fall back below */ }
  })
  return out.map((e) => (e.title ? e : { ...e, ...ruleParse(e.raw), by: 'rule' }))
}

// Bib-like entries for cite.mjs; keys: R<n> (numbered) or surname+year (author-year)
export function toBibEntries(parsed, style) {
  const seen = new Map()
  return parsed.map((p, idx) => {
    const last = (p.authors[0] || 'anon').split(/\s+/).filter((w) => !/^[A-Z]\.?$/.test(w)).pop() || 'anon'
    let key = style === 'numbered' ? `R${p.n ?? idx + 1}` : `${last.toLowerCase().normalize('NFKD').replace(/[^a-z]/g, '')}${p.year}`
    if (style !== 'numbered') { const c = seen.get(key) || 0; seen.set(key, c + 1); if (c) key += String.fromCharCode(97 + c) }
    const author = p.authors.map((a) => { const w = a.trim().split(/\s+/); return w.length > 1 && !a.includes(',') ? `${w.pop()}, ${w.join(' ')}` : a }).join(' and ')
    // web pages: a URL in the entry and no arXiv id / DOI (URLs are often broken across lines in PDFs)
    const joined = p.raw.replace(/(https?:\/\/\S*[\/\-_])\s+(\S)/g, '$1$2')
    const url = (joined.match(/https?:\/\/[^\s,;)]+/) || [])[0]?.replace(/[.,]$/, '')
    const isWeb = url && !p.arxiv && !/arxiv\.org|doi\.org|openreview\.net|aclanthology|proceedings|ieeexplore|acm\.org/i.test(url)
    return { type: isWeb ? 'misc' : 'article', key, line: idx + 1, raw: p.raw, fields: { title: p.title, author, year: p.year, journal: p.arxiv ? `arXiv preprint arXiv:${p.arxiv}` : isWeb ? '' : p.venue || '', ...(isWeb ? { url, howpublished: `online documentation, \\url{${url}}` } : {}) } }
  })
}

// ---- citation markers in the body ----

export function markers(text, style, entries) {
  const keys = []
  if (style === 'numbered') {
    for (const m of text.matchAll(/\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]/g)) {
      for (const part of m[1].split(',')) {
        const [a, b] = part.split(/[-–]/).map((x) => +x.trim())
        for (let n = a; n <= (b || a) && n - a < 30; n++) keys.push(`R${n}`)
      }
    }
    return [...new Set(keys)]
  }
  // author-year: match "Surname ... yyyy" pairs inside parentheses and "Surname et al. (yyyy)"
  const bySurnameYear = new Map()
  for (const e of entries) {
    const last = (e.fields.author.split(' and ')[0] || '').split(',')[0].toLowerCase().normalize('NFKD').replace(/[^a-z]/g, '')
    bySurnameYear.set(`${last}${e.fields.year}`, [...(bySurnameYear.get(`${last}${e.fields.year}`) || []), e.key])
  }
  const take = (name, year) => {
    const k = `${name.toLowerCase().normalize('NFKD').replace(/[^a-z]/g, '')}${year.slice(0, 4)}`
    const hit = bySurnameYear.get(k)
    if (hit) keys.push(year.length > 4 && hit.length > 1 ? hit[year.charCodeAt(4) - 97] || hit[0] : hit[0])
  }
  for (const m of text.matchAll(/\(([^()]*?\b(?:19|20)\d{2}[a-z]?[^()]*)\)/g)) {
    for (const piece of m[1].split(/;/)) {
      const mm = piece.match(/([A-Z][A-Za-z'’\-]+)(?:\s+(?:et al\.?|and\s+[A-Z][A-Za-z'’\-]+|&\s+[A-Z][A-Za-z'’\-]+))?,?\s+((?:19|20)\d{2}[a-z]?)/)
      if (mm) take(mm[1], mm[2])
    }
  }
  for (const m of text.matchAll(/([A-Z][A-Za-z'’\-]+)(?:\s+(?:et al\.?|and\s+[A-Z][A-Za-z'’\-]+))?\s+\(((?:19|20)\d{2}[a-z]?)\)/g)) take(m[1], m[2])
  return [...new Set(keys)]
}

// Sentence split that does not break after "et al.", "e.g.", "Fig.", initials, or before a "(2026)" year.
export function splitSentences(text) {
  const protectedText = text
    .replace(/\b(et al|e\.g|i\.e|cf|vs|Fig|Figs|Eq|Eqs|Sec|Tab|No|approx|resp|Inc|Ltd|Dr|Prof|St)\./g, (m) => m.slice(0, -1) + '\u2024')
    .replace(/\b([A-Z])\.(?=\s[A-Z])/g, '$1\u2024')
  return protectedText.split(/(?<=[.!?])\s+(?=[A-Z\[])|(?<=[。！？；])\s*/).filter((x) => x.trim()).map((x) => x.replace(/\u2024/g, '.'))
}

export async function readPdfPaper(file, model) {
  const { body, refLines } = splitText(pdfText(file))
  const paras = paragraphs(body)
  const { style, entries: rawEntries } = refLines.length ? splitRefEntries(refLines) : { style: 'none', entries: [] }
  const parsed = await parseRefs(rawEntries, model)
  const bib = toBibEntries(parsed, style)
  const sentences = []
  for (const p of paras) {
    if (p.text.length < 25) continue // headings, caption fragments
    for (const s of splitSentences(p.text)) {
      if (s.length < 15) continue
      const cites = markers(s, style, bib)
      sentences.push({ file: path.resolve(file), line: p.line, page: p.page, kind: 'prose', raw: s, text: s, cites })
    }
  }
  sentences.forEach((s, i) => { s.id = `S${String(i + 1).padStart(3, '0')}`; s.numbers = numbersIn(s.text.replace(/\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]/g, ' ')) })
  return { main: path.resolve(file), files: [path.resolve(file)], sentences, pdf: { style, references: bib.length, parsed_by: parsed.filter((p) => p.by === 'model').length ? 'model' : 'rule' }, bib }
}
