// Read a LaTeX paper into sentences that keep their file and line, with the
// citation keys and numbers each sentence carries.
import fs from 'node:fs'
import path from 'node:path'

// Remove % comments (not \%) while keeping line breaks so line numbers stay right.
export function stripComments(src) {
  return src.split('\n').map((line) => {
    let out = ''
    for (let i = 0; i < line.length; i++) {
      const c = line[i]
      if (c === '\\' && i + 1 < line.length) { out += c + line[i + 1]; i++; continue }
      if (c === '%') break
      out += c
    }
    return out
  }).join('\n')
}

// Follow \input / \include so a multi-file paper reads as one stream of lines,
// each line remembering where it came from.
export function loadTex(mainPath, seen = new Set()) {
  const abs = path.resolve(mainPath)
  if (seen.has(abs)) return []
  seen.add(abs)
  const dir = path.dirname(abs)
  const raw = stripComments(fs.readFileSync(abs, 'utf8'))
  const lines = []
  raw.split('\n').forEach((text, i) => {
    const m = text.match(/\\(?:input|include)\{([^}]+)\}/)
    if (m && !/\.(pdf|png|jpg|pgf)$/i.test(m[1])) {
      let p = path.join(dir, m[1])
      if (!fs.existsSync(p) && fs.existsSync(p + '.tex')) p += '.tex'
      if (fs.existsSync(p)) {
        const before = text.slice(0, m.index)
        if (before.trim()) lines.push({ file: abs, line: i + 1, text: before })
        lines.push(...loadTex(p, seen))
        return
      }
    }
    lines.push({ file: abs, line: i + 1, text })
  })
  return lines
}

const CITE_RE = /\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|parencite|textcite|autocite)\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}/g

export function citeKeys(text) {
  const keys = []
  for (const m of text.matchAll(CITE_RE)) keys.push(...m[1].split(',').map((s) => s.trim()).filter(Boolean))
  return keys
}

// Turn LaTeX markup into plain reading text (good enough for matching and for
// showing a sentence to a person or a model).
export function plain(text) {
  return text
    .replace(CITE_RE, (_m, k) => `[${k}]`)
    .replace(/\\(?:ref|eqref|autoref|cref|Cref)\{([^}]+)\}/g, '<$1>')
    .replace(/\\label\{[^}]*\}/g, '')
    .replace(/\\(?:textbf|textit|emph|texttt|textsc|underline|mathrm|mathbf|text)\{([^{}]*)\}/g, '$1')
    .replace(/\\%/g, '%').replace(/\\&/g, '&').replace(/\\_/g, '_').replace(/~/g, ' ')
    .replace(/\$([^$]*)\$/g, '$1')
    .replace(/\\(?:,|;|!| )/g, ' ')
    .replace(/\\[a-zA-Z]+\*?/g, (m) => (/(times|pm|leq|geq|approx|to|rightarrow)/.test(m) ? ({ '\\times': '×', '\\pm': '±', '\\leq': '≤', '\\geq': '≥', '\\approx': '≈', '\\to': '→', '\\rightarrow': '→' }[m] || ' ') : ' '))
    .replace(/[{}]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

// Environments whose content is not prose (tables are handled separately).
const SKIP_ENV = /^(figure\*?|tikzpicture|equation\*?|align\*?|verbatim|lstlisting|comment)$/

// Split the document body into sentences. Table cells become one "sentence" per row.
export function sentences(lines) {
  const out = []
  let inDoc = !lines.some((l) => /\\begin\{document\}/.test(l.text))
  const envStack = []
  let buf = []
  let table = null // {header, prev}
  const flush = () => {
    if (!buf.length) return
    const raw = buf.map((b) => b.text).join(' ')
    // split on sentence ends; keep position mapping by walking characters
    // English: '. ' before a capital; Chinese: after 。！？；
    const parts = raw.split(/(?<=[.!?])\s+(?=[A-Z\\(])|(?<=[。！？；])\s*/)
    let cursor = 0
    for (const part of parts) {
      const at = raw.indexOf(part, cursor)
      cursor = at + part.length
      let acc = 0
      let origin = buf[0]
      for (const b of buf) { if (acc + b.text.length + 1 > at) { origin = b; break } acc += b.text.length + 1 }
      const p = plain(part)
      if (p.length > 2) out.push({ file: origin.file, line: origin.line, kind: 'prose', raw: part.trim(), text: p, cites: citeKeys(part) })
    }
    buf = []
  }
  for (const l of lines) {
    const t = l.text
    if (/\\begin\{document\}/.test(t)) { inDoc = true; continue }
    if (/\\end\{document\}/.test(t)) { flush(); break }
    if (!inDoc) continue
    for (const m of t.matchAll(/\\(begin|end)\{([^}]+)\}/g)) {
      if (m[1] === 'begin') { envStack.push(m[2]); if (/^tabular/.test(m[2])) table = { header: null, prev: [] } }
      else { const i = envStack.lastIndexOf(m[2]); if (i >= 0) envStack.splice(i, 1) }
    }
    const inTable = envStack.some((e) => /^tabular/.test(e))
    const skip = envStack.some((e) => SKIP_ENV.test(e))
    if (inTable) {
      flush()
      for (const row of t.split(/\\\\/)) {
        const cleaned = row.replace(/\\(hline|midrule|toprule|bottomrule|begin\{tabular\*?\}(?:\{[^{}]*\})?\{(?:[^{}]|\{[^{}]*\})*\}|end\{tabular\*?\})/g, '')
        if (!cleaned.includes('&') && cleaned.replace(/\{[^}]*\}/g, '').trim().length < 2) continue
        const cells = cleaned.split('&').map(plain)
        if (cells.join('').trim().length < 2) continue
        if (!table) table = { header: null, prev: [] }
        const textual = cells.filter((c) => c && !/^[-−\d.,%()\s/*<>]+$/.test(c)).length
        if (!table.header && textual >= cells.filter(Boolean).length - 0 && cells.length > 1) { table.header = cells; out.push({ file: l.file, line: l.line, kind: 'table-header', raw: row.trim(), text: cells.join(' | '), cells, cites: citeKeys(row) }); continue }
        // carry row labels down when the leading cells are empty (multi-row groups)
        const labels = []
        for (let c = 0; c < cells.length; c++) {
          if (/\d/.test(cells[c]) && c > 0) break
          labels.push(cells[c] || table.prev[c] || '')
        }
        table.prev = labels
        out.push({ file: l.file, line: l.line, kind: 'table-row', raw: row.trim(), text: cells.join(' | '), cells, labels, header: table.header, cites: citeKeys(row) })
      }
      continue
    }
    if (/\\caption\{/.test(t)) { flush(); buf.push(l); flush(); continue }
    if (skip) continue
    if (!t.trim()) { flush(); continue }
    if (/^\s*\\(section|subsection|paragraph|subsubsection)\*?\{/.test(t)) flush()
    buf.push(l)
  }
  flush()
  return out
}

// Numbers a reader would check: percentages, decimals, p-values, counts with units.
const NUM_RE = /(?<![\w.\-−])([<>≤≥]?\s?[-−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[<>≤≥]?\s?[-−]?(?:\d+(?:\.\d+)?|\.\d+))(?:(\s?[%％]| ?pp\b| ?points?\b| ?个百分点|\s?百分点)|(?![A-Za-z\d]))/g

export function numbersIn(text) {
  const nums = []
  for (const m of text.matchAll(NUM_RE)) {
    const s = m[1].replace(/\s/g, '').replace('−', '-')
    const v = parseFloat(s.replace(/[<>≤≥,]/g, ''))
    if (!Number.isFinite(v)) continue
    const ctx = text.slice(Math.max(0, m.index - 40), m.index + m[0].length + 30)
    // skip years, section refs, model version strings like "5.5" right after a model name
    if (/^(19|20)\d\d$/.test(s) && !m[2]) continue
    if (/(Sonnet|Haiku|Opus|GPT-|Qwen|Fable|v)\s?$/i.test(text.slice(Math.max(0, m.index - 8), m.index))) continue
    if (/^</.test(text.slice(Math.max(0, m.index - 1), m.index + 1))) continue
    nums.push({ value: v, shown: m[0].trim(), decimals: (s.split('.')[1] || '').length, unit: /[%％]/.test(m[2] || '') ? '%' : /百分点/.test(m[2] || '') ? 'points' : (m[2] || '').trim(), index: m.index, context: ctx })
  }
  return nums
}

function tableNumbers(s) {
  const nums = []
  s.cells.forEach((cell, c) => {
    if (c < s.labels.length && !/^\d/.test(cell)) return
    const found = numbersIn(cell)
    const col = s.header?.[c] || ''
    const rowLabel = s.labels.filter(Boolean).join(' / ')
    // "77 / 8 / 14" under a label "as a rule / only quoted / lost (%)": pair the parts
    const lastLabel = s.labels[s.labels.length - 1] || ''
    const sub = lastLabel.split(':').pop().split('/').map((x) => x.trim())
    found.forEach((n, k) => {
      n.row = rowLabel; n.col = col
      n.part = found.length > 1 && sub.length === found.length ? sub[k] : ''
      n.context = [rowLabel, n.part && `(${n.part})`, col && `column: ${col}`].filter(Boolean).join(' ')
      n.cell = c
      nums.push(n)
    })
  })
  return nums
}

export function readPaper(mainPath) {
  const lines = loadTex(mainPath)
  const sents = sentences(lines)
  sents.forEach((s, i) => { s.id = `S${String(i + 1).padStart(3, '0')}`; s.numbers = s.kind === 'table-row' ? tableNumbers(s) : s.kind === 'table-header' ? [] : numbersIn(s.text) })
  return { main: path.resolve(mainPath), files: [...new Set(lines.map((l) => l.file))], sentences: sents }
}
