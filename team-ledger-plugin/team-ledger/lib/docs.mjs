// "Written separately, does not fit together": the same quantity stated differently in different
// parts of the shared documents (text vs table, section vs section), with who last edited each place.
import fs from 'node:fs'
import path from 'node:path'
import { git } from './git.mjs'

const NOUNS = 'seeds?|runs?|episodes?|samples?|participants?|subjects?|layouts?|items?|cases?|models?|epochs?|trials?|games?|tasks?|sessions?|revisions?|instructions?|questions?|images?|videos?|stories|story|个种子|个样本|名参与者|位参与者|次实验|个任务|个案例|个模型'
const MENTION = new RegExp(`(?<![\\w.])(\\d{1,3}(?:,\\d{3})*|\\d+)\\s*(?:-|\\s)?(?:random\\s+|real\\s+|different\\s+|independent\\s+)?(${NOUNS})\\b`, 'gi')
const norm = (n) => n.toLowerCase().replace(/ies$/, 'y').replace(/s$/, '').replace(/^个|^名|^位/, '')

function blameAuthor(repo, rev, file, line) {
  const out = git(repo, ['blame', '-L', `${line},${line}`, '--porcelain', rev || 'HEAD', '--', file], { allowFail: true })
  return out ? (out.match(/^author (.+)$/m) || [])[1] : null
}

// mentions in prose plus table columns whose header names a counted thing
export function quantityMentions(repo, rev, files) {
  const out = []
  for (const f of files) {
    const text = rev ? git(repo, ['show', `${rev}:${f}`], { allowFail: true }) : (fs.existsSync(path.join(repo, f)) ? fs.readFileSync(path.join(repo, f), 'utf8') : null)
    if (!text) continue
    const lines = text.split('\n')
    let header = null
    lines.forEach((l, i) => {
      const body = l.replace(/(?<!\\)%.*$/, '')
      for (const m of body.matchAll(MENTION)) out.push({ file: f, line: i + 1, noun: norm(m[2]), value: m[1].replace(/,/g, ''), text: body.trim().slice(0, 140) })
      if (body.includes('&')) {
        const cells = body.split('&').map((c) => c.replace(/\\\\.*$/, '').replace(/[{}\\$]/g, '').trim())
        if (cells.filter((c) => /^\d/.test(c)).length === 0 && cells.length > 1) header = cells.map((c) => norm(c.split(/\s+/).pop() || ''))
        else if (header) cells.forEach((c, k) => { if (/^\d+$/.test(c) && header[k] && new RegExp(`^(${NOUNS})$`, 'i').test(header[k] + (header[k].endsWith('s') ? '' : 's'))) out.push({ file: f, line: i + 1, noun: norm(header[k]), value: c, text: `表格列「${header[k]}」：${body.trim().slice(0, 100)}` }) })
      }
    })
  }
  return out
}

export function docInconsistencies(repo, rev, files) {
  const ms = quantityMentions(repo, rev, files)
  const byNoun = ms.reduce((m, x) => ((m[x.noun] ||= []).push(x), m), {})
  const found = []
  for (const [noun, list] of Object.entries(byNoun)) {
    const values = [...new Set(list.map((x) => x.value))]
    const filesSeen = new Set(list.map((x) => x.file))
    if (values.length < 2 || list.length < 2) continue
    if (values.length > 3) continue // many different values: these are different quantities, not one setting stated twice
    // only report when the disagreeing statements sit in different files or are far apart
    if (filesSeen.size < 2 && Math.max(...list.map((x) => x.line)) - Math.min(...list.map((x) => x.line)) < 30) continue
    const places = list.map((x) => ({ ...x, author: blameAuthor(repo, rev, x.file, x.line) }))
    found.push({ noun, values, places })
  }
  return found
}

// ---- language versions of the same document (x_en.tex / x_zh.tex, en/ vs zh/) --------------

export function bodyNumbers(text) {
  if (!text) return []
  let t = text
  const b = t.indexOf('\\begin{document}')
  if (b >= 0) t = t.slice(b)
  t = t.replace(/(?<!\\)%.*$/gm, ' ')
    .replace(/\\(label|ref|eqref|cref|cite[pt]?|citealp|includegraphics|input|include|begin|end|url|href|usepackage|newcommand|renewcommand|setlength|vspace|hspace)\*?(\[[^\]]*\])?\{[^}]*\}/g, ' ')
    .replace(/(\d)\{,\}(\d{3})/g, '$1$2').replace(/(\d),(\d{3})(?!\d)/g, '$1$2')
  const out = []
  // single digits are mostly prose ("two versions", "第一次") written differently in each language: skip them
  for (const m of t.matchAll(/(?<![\w.\\])\d+(?:\.\d+)?(?![\w])/g)) if (m[0].length >= 2 || m[0].includes('.')) out.push({ v: String(+m[0]), at: m.index, ctx: t.slice(Math.max(0, m.index - 50), m.index + 40).replace(/\s+/g, ' ') })
  return out
}

export function languagePairs(files) {
  const pairs = []
  const set = new Set(files)
  for (const f of files) {
    for (const [en, zh] of [['_en.', '_zh.'], ['-en.', '-zh.'], ['.en.', '.zh.'], ['/en/', '/zh/'], ['_en/', '_zh/']]) {
      if (f.includes(en)) { const g = f.replace(en, zh); if (set.has(g)) pairs.push([f, g]) }
    }
  }
  return pairs
}

export function languageDrift(repo, rev, files) {
  const read = (f) => (rev ? git(repo, ['show', `${rev}:${f}`], { allowFail: true }) : (fs.existsSync(path.join(repo, f)) ? fs.readFileSync(path.join(repo, f), 'utf8') : null))
  const found = []
  for (const [a, b] of languagePairs(files)) {
    const A = bodyNumbers(read(a)), B = bodyNumbers(read(b))
    const count = (L) => L.reduce((m, x) => ((m[x.v] = (m[x.v] || 0) + 1), m), {})
    const ca = count(A), cb = count(B)
    const onlyA = Object.keys(ca).filter((v) => (ca[v] || 0) > (cb[v] || 0)), onlyB = Object.keys(cb).filter((v) => (cb[v] || 0) > (ca[v] || 0))
    if (!onlyA.length && !onlyB.length) continue
    found.push({ a, b, onlyA: onlyA.map((v) => ({ v, ctx: A.find((x) => x.v === v).ctx })), onlyB: onlyB.map((v) => ({ v, ctx: B.find((x) => x.v === v).ctx })) })
  }
  return found
}
