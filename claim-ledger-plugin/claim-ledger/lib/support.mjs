// Does the cited paper say what our sentence attributes to it?
// The model must return a verbatim quote from the source text; code then checks the
// quote really occurs there, so a made-up quote can never pass as "supported".

const SYSTEM = `You check citations in a research paper draft. You get one sentence from the draft that cites a paper,
and the cited paper's title and abstract (sometimes more text). Decide what the draft sentence claims about the cited
paper, and whether the given source text supports that claim.
Answer with JSON only:
{"claim": "<what the sentence attributes to the cited paper, one line>",
 "verdict": "supported" | "partly" | "not_found" | "contradicted",
 "quote": "<the shortest exact span copied character-for-character from the source text that supports or contradicts the claim; empty if none>",
 "why": "<one short sentence>"}
Rules: "supported" only if the quote alone backs the claim. "partly" if the source backs part of it, or is weaker
(e.g. the sentence says "shows", the source only "suggests"). "not_found" if the given text does not address the claim
(when only the abstract is given, the full paper might). "contradicted" if the source says otherwise. Never paraphrase inside "quote".`

const squash = (s = '') => s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9%]+/g, ' ').trim()

export function quoteFound(quote, source) {
  if (!quote) return false
  const q = squash(quote), s = squash(source)
  if (q.length < 8) return false
  if (s.includes(q)) return true
  // tolerate an ellipsis the model added: every piece must be present, in order
  const parts = quote.split(/\s*(?:\.\.\.|…)\s*/).map(squash).filter((p) => p.length > 6)
  let at = 0
  for (const p of parts) { const i = s.indexOf(p, at); if (i < 0) return false; at = i + p.length }
  return parts.length > 1
}

import { arxivFullText, topPassages, htmlToParagraphs } from './fulltext.mjs'
import { cachedFetch } from './net.mjs'
import { pool } from './llm.mjs'

export async function checkSupport(pairs, model, opt = {}) {
  const out = []
  // fetch full texts one by one (polite to arXiv), then judge in parallel
  if (opt.fullText !== false) for (const p of pairs) {
    if (p.source.web && !p.source.extra) {
      // a cited web page (documentation, blog): its own text is the source
      const html = await cachedFetch(p.source.web, { ...opt, text: true })
      const paras = html ? htmlToParagraphs(html) : null
      if (paras?.length) { p.source.paras = paras; p.source.shown = topPassages(paras, p.sentence.text); p.source.extra = 'Passages from the cited web page:\n' + p.source.shown.join('\n---\n') }
    }
    if (p.source.arxiv && !p.source.extra) {
      const paras = await arxivFullText(p.source.arxiv, opt)
      if (paras) { p.source.paras = paras; p.source.shown = topPassages(paras, p.sentence.text); p.source.extra = 'Passages from the full text:\n' + p.source.shown.join('\n---\n') }
    }
  }
  const results = new Array(pairs.length)
  await pool(pairs, opt.concurrency || 4, async (p, idx) => {
    const push = (r) => { results[idx] = r }
    let src = [p.source.title, p.source.abstract, p.source.extra].filter(Boolean).join('\n\n')
    const scope = p.source.web ? 'webpage' : p.source.extra ? 'abstract+fulltext' : 'abstract'
    const base = { scope, sentence_id: p.sentence.id, file: p.sentence.file, line: p.sentence.line, key: p.key, sentence: p.sentence.text, source_url: p.source.url, source_title: p.source.title }
    if (!p.source.abstract && !p.source.extra) { push({ ...base, verdict: 'no_text', why: '没有拿到原文摘要，需要人工核对', quote: '' }); return }
    if (!model || model.backend === 'none') { push({ ...base, verdict: 'unchecked', why: '未配置模型：请人工对照原文', quote: '' }); return }
    const judge = async (text, tag) => {
      const r = await model.ask({ system: SYSTEM, tag, prompt: `Draft sentence (citation marker [${p.key}]):\n${p.sentence.text}\n\nCited paper [${p.key}]:\n${text.slice(0, 9000)}` })
      const j = r?.json || {}
      let verdict = ['supported', 'partly', 'not_found', 'contradicted'].includes(j.verdict) ? j.verdict : 'error'
      const found = quoteFound(j.quote, text)
      let note = ''
      if ((verdict === 'supported' || verdict === 'partly' || verdict === 'contradicted') && !found) { note = '模型给的引文在原文里找不到，判断不采信'; verdict = 'quote_not_in_source' }
      return { claim: j.claim || '', verdict, quote: found ? j.quote : '', model_quote: j.quote || '', why: [j.why, note].filter(Boolean).join('；') }
    }
    let res
    try {
      res = await judge(src, `support:${p.key}:${p.sentence.id}`)
      // second look: when the paper seems to fall short, search the full text again for what was missing
      if (['partly', 'not_found'].includes(res.verdict) && p.source.paras && opt.secondLook !== false) {
        const more = topPassages(p.source.paras.filter((x) => !p.source.shown.includes(x)), `${res.claim} ${res.why}`, 4)
        if (more.length) {
          const src2 = [p.source.title, p.source.abstract, 'Passages from the full text:\n' + [...p.source.shown, ...more].join('\n---\n')].join('\n\n')
          const res2 = await judge(src2, `support2:${p.key}:${p.sentence.id}`)
          const rank = { supported: 3, contradicted: 3, partly: 2, not_found: 1, quote_not_in_source: 0, error: 0 }
          res.first = { verdict: res.verdict, why: res.why }
          if ((rank[res2.verdict] ?? 0) > (rank[res.verdict] ?? 0)) { res = { ...res2, first: res.first }; src = src2 }
          res.second_look = true
        }
      }
    } catch (e) { push({ ...base, verdict: 'error', why: String(e.message).slice(0, 200), quote: '' }); return }
    push({ ...base, ...res })
    opt.onProgress?.(results[idx])
  })
  out.push(...results)
  return out
}
