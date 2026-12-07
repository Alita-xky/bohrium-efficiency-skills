// Fetch the full text of an arXiv paper (HTML version) and pick the passages most
// related to a draft sentence, so support is judged on the paper, not only its abstract.
import { cachedFetch } from './net.mjs'

const STOP = new Set('a an and the of for in on to from with by via at is are as its into how what when why do does can we our your their this that these those be been was were it they them which who not no or but than then also only more most less such each per both'.split(' '))
// light stemming so "hardens" meets "Hardening", "compacted" meets "compaction"
const stem = (w) => (w.length > 5 ? w.replace(/(ations?|ings?|edly|ed|ers?|ies|es|s|ly|ion)$/, '') : w)
const words = (s) => (s.toLowerCase().match(/[a-z0-9][a-z0-9-]{1,}/g) || []).filter((w) => !STOP.has(w) && !/^\d+([.,]\d+)?$/.test(w) && (w.length > 2 || /\d/.test(w))).map(stem)

export function htmlToParagraphs(html) {
  const body = html.replace(/<(script|style|nav|header|footer)[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<math[\s\S]*?<\/math>/gi, ' ')
  return body.split(/<\/(?:p|li|figcaption|h\d|td|div class="ltx_para[^"]*")>/i)
    .map((p) => p.replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&#\d+;/g, ' ').replace(/[“”]/g, '"').replace(/\s+/g, ' ').trim())
    .filter((p) => p.length > 60)
}

export async function arxivFullText(id, opt) {
  if (!id) return null
  const html = await cachedFetch(`https://arxiv.org/html/${id}`, { ...opt, text: true, minGapMs: 1500 })
  if (!html || html.length < 5000) return null
  const paras = htmlToParagraphs(html)
  return paras.length > 5 ? paras : null
}

// Top passages by shared content words with the sentence (rarer words count more).
export function topPassages(paras, sentence, k = 4, maxChars = 4500) {
  const q = new Set(words(sentence))
  const df = new Map()
  for (const p of paras) for (const w of new Set(words(p))) df.set(w, (df.get(w) || 0) + 1)
  const scored = paras.map((p, i) => {
    let s = 0
    for (const w of new Set(words(p))) if (q.has(w)) s += Math.log(1 + paras.length / (df.get(w) || 1))
    return { i, p, s: s / Math.sqrt(1 + p.length / 600) }
  }).sort((a, b) => b.s - a.s)
  const pick = []
  let n = 0
  for (const x of scored.slice(0, k)) { if (n + x.p.length > maxChars) continue; pick.push(x); n += x.p.length }
  return pick.sort((a, b) => a.i - b.i).map((x) => x.p)
}
