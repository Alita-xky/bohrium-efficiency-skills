// "A is lower than B" claims: do the tests in the result files back the words and the
// significance stars the paper prints?
import { indexFile } from './evidence.mjs'

const HEDGE = /\b(not (statistically )?significant|n\.s\.|no significant|did not reach|trend|tendency|might|may|suggest|small|similar|comparable|within noise|not reliable|no clear|neither|nor|no (cost|difference|change|effect|gain|loss)|only|little|barely|hardly|slightly)\b|不显著|无显著|未达到?显著|差异不大|相近|相当|可能|或许|趋势|仅|略|没有(明显|显著)/i
const COMPARE = /\b(lower|higher|less|more|fewer|greater|smaller|larger|improv\w*|reduc\w*|increas\w*|decreas\w*|drop\w*|ris\w*|outperform\w*|beat\w*|worse|better|significant\w*|costs?|raises?|lowers?)\b|高于|低于|优于|劣于|提升|提高|降低|下降|增加|减少|更好|更差|显著/i

const pValueOf = (t) => (/\bp\b|p-value|p value|p 值|p值/i.test(`${t.label || ''} ${t.context || ''}`) && t.value < 1 ? t.value : null)

// Prose: a comparison stated as fact while its own p-value is >= alpha.
export function proseSignificance(paper, traces, { alpha = 0.05 } = {}) {
  const out = []
  for (const s of paper.sentences) {
    if (s.kind !== 'prose' || !COMPARE.test(s.text)) continue
    const ps = traces.filter((t) => t.sentence_id === s.id && /p\s*[=<>≤]\s*$/.test(s.text.slice(0, s.text.indexOf(t.shown, Math.max(0, s.text.indexOf(t.shown) - 1))).slice(-6)) || (t.sentence_id === s.id && pValueOf(t) != null))
    for (const t of ps) {
      const p = t.value
      if (p >= alpha && !HEDGE.test(s.text)) out.push({ sentence_id: s.id, file: s.file, line: s.line, sentence: s.text, p, status: 'claim_not_significant', msg: `句中的比较对应 p=${t.shown}（≥${alpha}），但句子没有说明差异不显著` })
    }
    const saysSig = (/\bsignificant(ly)?\b/i.test(s.text) && !/\bnot (statistically )?significant/i.test(s.text)) || (/显著/.test(s.text) && !/(不|无|未)显著|显著性检验/.test(s.text))
    if (saysSig && !/p\s*[<=]|CI|interval|\bp\b|置信区间|检验/.test(s.text)) out.push({ sentence_id: s.id, file: s.file, line: s.line, sentence: s.text, status: 'significant_without_test', msg: '说了"显著"，本句没有给出检验或区间' })
  }
  return out
}

// Table stars: each starred cell must have p < alpha in its test record, each unstarred one p >= alpha.
// `testAddr` turns the cell's bound address into its test's address, e.g. "{parent}.{metric}_vs_S[2]".
export function starChecks(traces, { alpha = 0.05, testAddr } = {}) {
  const out = []
  if (!testAddr) return out
  const cache = new Map()
  for (const t of traces) {
    if (t.kind !== 'table-row' || t.status !== 'bound') continue
    const starred = /\*/.test(t.cellText || '')
    const a = t.evidence.addr
    const parent = a.slice(0, a.lastIndexOf('.'))
    const metric = a.slice(a.lastIndexOf('.') + 1)
    const seg = a.split('.')
    const want = testAddr.replace('{parent}', parent).replace('{metric}', metric).replace(/\{(\d+)\}/g, (_m, i) => seg[+i] ?? '')
    if (want === a) continue
    if (!cache.has(t.evidence.file)) cache.set(t.evidence.file, indexFile(t.evidence.file))
    const it = cache.get(t.evidence.file).items.find((x) => x.addr === want)
    if (!it) { if (starred) out.push({ id: t.id, row: t.row, col: t.col, shown: t.shown, status: 'test_missing', msg: `标了星号，但结果文件里没有对应检验（${want}）` }); continue }
    const p = it.value
    if (starred && p >= alpha) out.push({ id: t.id, row: t.row, col: t.col, shown: t.shown, p, addr: want, status: 'star_not_significant', msg: `标了星号，检验 p=${p}（≥${alpha}）` })
    else if (!starred && p < alpha) out.push({ id: t.id, row: t.row, col: t.col, shown: t.shown, p, addr: want, status: 'missing_star', msg: `检验 p=${p}（<${alpha}），表里没标星号` })
    else out.push({ id: t.id, row: t.row, col: t.col, shown: t.shown, p, addr: want, status: 'ok' })
  }
  return out
}

// How many tests does the paper report, and does it say anything about multiplicity?
export function multiplicity(paper, traces) {
  const ps = traces.filter((t) => pValueOf(t) != null || /p\s*[=<]\s*$/.test(String(t.context || '').split(t.shown)[0] || '')).length
  const said = paper.sentences.some((s) => /multiple[- ]comparison|bonferroni|holm|false discovery|benjamini|family-?wise/i.test(s.text))
  return { p_values_reported: ps, correction_mentioned: said, status: ps > 5 && !said ? 'not_addressed' : 'ok', msg: ps > 5 && !said ? `正文报告了 ${ps} 个 p 值，没有提到多重比较` : said ? '正文提到了多重比较问题' : '' }
}
