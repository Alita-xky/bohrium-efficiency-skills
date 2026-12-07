// Minimal BibTeX reader: entries with type, key and fields (braces kept balanced).
import fs from 'node:fs'

export function parseBib(src) {
  const entries = []
  let i = 0
  while ((i = src.indexOf('@', i)) !== -1) {
    const head = src.slice(i).match(/^@(\w+)\s*\{\s*([^,\s]+)\s*,/)
    if (!head || /^(comment|string|preamble)$/i.test(head[1])) { i++; continue }
    let depth = 0, j = i + src.slice(i).indexOf('{')
    for (; j < src.length; j++) {
      if (src[j] === '{') depth++
      else if (src[j] === '}') { depth--; if (depth === 0) break }
    }
    const body = src.slice(i + head[0].length, j)
    const fields = {}
    const re = /(\w+)\s*=\s*/g
    let m
    while ((m = re.exec(body))) {
      let k = m.index + m[0].length, val = ''
      if (body[k] === '{') {
        let d = 0, e = k
        for (; e < body.length; e++) { if (body[e] === '{') d++; else if (body[e] === '}') { d--; if (d === 0) break } }
        val = body.slice(k + 1, e); re.lastIndex = e + 1
      } else if (body[k] === '"') {
        const e = body.indexOf('"', k + 1); val = body.slice(k + 1, e); re.lastIndex = e + 1
      } else {
        const e = body.slice(k).search(/[,\n}]/); val = body.slice(k, k + (e < 0 ? body.length : e)); re.lastIndex = k + (e < 0 ? body.length : e)
      }
      fields[m[1].toLowerCase()] = val.replace(/\s+/g, ' ').trim()
    }
    const line = src.slice(0, i).split('\n').length
    entries.push({ type: head[1].toLowerCase(), key: head[2], fields, line })
    i = j + 1
  }
  return entries
}

export function readBib(p) { return parseBib(fs.readFileSync(p, 'utf8')) }

// "Baumann, Joachim and Li, Xiang" -> [{last:'Baumann', first:'Joachim'}, ...]
// LaTeX accents -> plain letters ({\'c} -> c, \"{o} -> o), enough for name/title matching.
export function deaccent(s = '') {
  return s.replace(/\\[`'^"~=.uvHtcdbk]\s*\{?\s*\\?([a-zA-Z])\}?/g, '$1').replace(/\\(ss|o|O|l|L|ae|AE|oe|OE|aa|AA)\b/g, (m, x) => ({ ss: 'ss', o: 'o', O: 'O', l: 'l', L: 'L', ae: 'ae', AE: 'AE', oe: 'oe', OE: 'OE', aa: 'a', AA: 'A' }[x]))
}

export function authors(field = '') {
  return deaccent(field).split(/\s+and\s+/i).map((a) => a.replace(/[{}]/g, '').trim()).filter(Boolean).map((a) => {
    if (/^others$/i.test(a)) return { last: 'others', first: '', etal: true }
    if (a.includes(',')) { const [last, first] = a.split(',').map((s) => s.trim()); return { last, first } }
    const parts = a.split(/\s+/); return { last: parts.pop(), first: parts.join(' ') }
  })
}

export function cleanTitle(t = '') { return deaccent(t).replace(/[{}\\]/g, '').replace(/\s+/g, ' ').trim() }

export function arxivId(e) {
  const f = e.fields
  const hay = [f.eprint, f.journal, f.url, f.doi, f.note, f.howpublished].filter(Boolean).join(' ')
  const m = hay.match(/(?:arXiv:|arxiv\.org\/(?:abs|pdf)\/|10\.48550\/arXiv\.)?(\d{4}\.\d{4,5})(v\d+)?/i)
  return m && /arxiv/i.test(hay + (f.archiveprefix || '')) ? m[1] : (f.eprint && /^\d{4}\.\d{4,5}/.test(f.eprint) ? f.eprint.slice(0, 10) : null)
}
