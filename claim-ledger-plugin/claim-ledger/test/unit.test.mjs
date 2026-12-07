// node --test test/  (no network, no model)
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { parseBib, authors, deaccent, arxivId } from '../lib/bib.mjs'
import { numbersIn, citeKeys, plain } from '../lib/tex.mjs'
import { valueMatches, mentioned, conflicts } from '../lib/numbers.mjs'
import { quoteFound } from '../lib/support.mjs'
import { compare, titleSim } from '../lib/cite.mjs'
import { scanPackage } from '../lib/leaks.mjs'
import { extractJson } from '../lib/llm.mjs'

test('bib: fields, nested braces, accents, arXiv id', () => {
  const [e] = parseBib('@article{k1,\n title = {{SWE-chat}: Real {LLM} Use},\n author = {Balunovi{\\\'c}, Mislav and K{\\"u}ttler, Heinrich and others},\n journal = {arXiv preprint arXiv:2604.20779},\n year = {2026}\n}')
  assert.equal(e.key, 'k1')
  assert.equal(e.fields.year, '2026')
  assert.deepEqual(authors(e.fields.author).map((a) => a.last), ['Balunovic', 'Kuttler', 'others'])
  assert.equal(arxivId(e), '2604.20779')
  assert.equal(deaccent('Rockt{\\"a}schel').replace(/[{}]/g, ''), 'Rocktaschel')
})

test('tex: numbers skip model names and versions, keep percents and p-values', () => {
  const got = numbersIn('Llama-2-7B reaches 41.2% (p=.003, n = 1,415) on Qwen3.6-35B-A3B; 16 points lower.').map((n) => n.shown)
  assert.deepEqual(got, ['41.2%', '.003', '1,415', '16 points'])
  assert.deepEqual(citeKeys('as shown \\citep[see][p.~3]{a2020,b2021} and \\citet{c}'), ['a2020', 'b2021', 'c'])
  assert.equal(plain('\\textbf{RC} of 82\\% \\citep{x}'), 'RC of 82% [x]')
})

test('numbers: rounding and percent scaling', () => {
  assert.equal(valueMatches({ value: 82, decimals: 0, unit: '%', context: '' }, 0.816), '×100')
  assert.equal(valueMatches({ value: 0.003, decimals: 3, unit: '', context: 'p=' }, 0.0026), 'exact')
  assert.equal(valueMatches({ value: 56.7, decimals: 1, unit: '', context: '', row: 'm', col: 'c' }, 0.561), null)
  assert.equal(valueMatches({ value: 12, decimals: 0, unit: '', context: '', label: 'cases count' }, 0.12), null)
})

test('numbers: dimension conflicts reject another model or condition, allow key families', () => {
  const dims = [{ file: 'f', depth: 0, values: ['sonnet', 'gpt'] }, { file: 'f', depth: 1, values: ['S', 'S+Pin', 'S+PinHard'] }, { file: 'f', depth: 2, values: ['rc', 'rc_vs_S', 'or'] }]
  const hits = mentioned('GPT-5.5 RC under Pin+', dims, { 'GPT-5.5': 'gpt', 'Pin+': 'S+PinHard', Pin: 'S+Pin', RC: 'rc' })
  assert.ok(hits.has('S+PinHard') && !hits.has('S+Pin'))
  assert.ok(conflicts('gpt.S+Pin.rc', hits, dims, 'f'))
  assert.equal(conflicts('gpt.S+PinHard.rc_vs_S[1]', hits, dims, 'f'), null)
  // a value named in the label that sits at another depth (tests.<model>.<cond>) is not a conflict
  const d2 = [{ file: 'g', depth: 0, values: ['llama2-7b', 'tests'] }, { file: 'g', depth: 1, values: ['rag', 'llama2-7b'] }]
  assert.equal(conflicts('tests.llama2-7b.rag_vs_closed_book', mentioned('Llama-2-7B RAG p-value', d2, { 'Llama-2-7B': 'llama2-7b' }), d2, 'g'), null)
})

test('support: a quote must really be in the source', () => {
  const src = 'We propose Constraint Pinning, a simple mitigation that quarantines governance constraints from lossy compaction.'
  assert.ok(quoteFound('quarantines governance constraints from lossy compaction', src))
  assert.ok(quoteFound('We propose Constraint Pinning ... from lossy compaction', src))
  assert.ok(!quoteFound('pinning routes changes through a trusted channel', src))
})

test('cite: missing author, wrong order, wrong year', () => {
  const entry = { fields: { title: 'Dense Passage Retrieval for Open-Domain Question Answering', author: 'Oguz, Barlas and Karpukhin, Vladimir', year: '2019' } }
  const rec = { source: 'arXiv', title: 'Dense Passage Retrieval for Open-Domain Question Answering', authors: ['Vladimir Karpukhin', 'Barlas Oğuz', 'Sewon Min'], year: 2020 }
  const { issues } = compare(entry, rec)
  assert.ok(issues.some((i) => i.field === 'author' && /min/.test(i.msg)))
  assert.ok(issues.some((i) => i.field === 'year'))
  assert.ok(titleSim('A B C D', 'a b c d') === 1)
})

test('leaks: key, home path, name, acknowledgments, build file; secrets masked', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'cl-'))
  fs.writeFileSync(path.join(d, 'main.tex'), '\\section*{Acknowledgments}\nThanks to Alice Example. https://github.com/alice-x/repo\n')
  fs.writeFileSync(path.join(d, 'run.log'), 'open /Users/alice/proj/run.py\n')
  const fakeKey = ['sk', 'test1234567890abcdefghijklmnop'].join('-') // assembled at run time: no key-like literal in the repo
  fs.writeFileSync(path.join(d, 'cfg.yaml'), `api_key: ${fakeKey}\n`)
  const r = scanPackage(d, { identity: { strings: ['Alice Example'] } })
  const kinds = r.findings.map((f) => f.kind)
  for (const k of ['acknowledgments section', 'non-anonymous link', 'home path', 'OpenAI-style key', 'your name / user name']) assert.ok(kinds.includes(k), k)
  assert.ok(kinds.some((k) => k.startsWith('build / cache file')))
  const key = r.findings.find((f) => f.kind === 'OpenAI-style key')
  assert.ok(!key.match.includes('abcdefghij'), 'secret must be masked')
  fs.rmSync(d, { recursive: true, force: true })
})

test('llm: JSON is recovered from fenced or chatty replies', () => {
  assert.deepEqual(extractJson('Sure:\n```json\n{"pick": 2, "why": "x"}\n```'), { pick: 2, why: 'x' })
  assert.deepEqual(extractJson('answer {"a":[1,2]} done'), { a: [1, 2] })
})

test('pdf: sentences keep "et al." together; numbered and author-year markers; reference splitting', async () => {
  const { splitSentences, markers, splitRefEntries, toBibEntries, parseRefs } = await import('../lib/pdf.mjs')
  assert.equal(splitSentences('As Salle et al. (2026) and Zha et al. (2026) show, rules drop. Next one.').length, 2)
  assert.deepEqual(markers('see [3, 5-7] and [12]', 'numbered', []), ['R3', 'R5', 'R6', 'R7', 'R12'])
  const lines = ['Baumann, J.; Padmakumar, V.; and Koyejo, S. 2026. SWE-chat: Coding Agent', 'Interactions From Real Users in the Wild. In COLM.', 'Chen, S. 2026. Governance Decay: How Context Compaction', 'Erases Constraints. arXiv preprint arXiv:2606.22528.']
  const { style, entries } = splitRefEntries(lines)
  assert.equal(style, 'author-year')
  assert.equal(entries.length, 2)
  const bib = toBibEntries(await parseRefs(entries, null), style)
  assert.equal(bib[0].key, 'baumann2026')
  assert.match(bib[0].fields.title, /^SWE-chat: Coding Agent Interactions From Real Users in the Wild$/)
  assert.match(bib[1].fields.journal, /2606\.22528/)
  assert.deepEqual(markers('as shown (Baumann et al. 2026; Chen 2026) and Chen (2026)', style, bib), ['baumann2026', 'chen2026'])
  const num = splitRefEntries(['[1] A. Smith and B. Lee. Dense retrieval at scale. In ACL, 2020.', '[2] C. Wu. A second paper title here. arXiv:2101.00001, 2021.'])
  assert.equal(num.style, 'numbered'); assert.equal(num.entries.length, 2); assert.equal(num.entries[1].n, 2)
})

test('chinese: sentences, numbers with 百分点, process statements, significance wording', async () => {
  const { readPaper } = await import('../lib/tex.mjs')
  const { findProcessClaims } = await import('../lib/process.mjs')
  const { proseSignificance } = await import('../lib/compare.mjs')
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'cl-zh-'))
  fs.writeFileSync(path.join(d, 'main.tex'), [
    '\\documentclass{ctexart}', '\\begin{document}',
    '检索增强使准确率从 41.2\\% 提高到 53.8\\%，提升 12.6 个百分点\\cite{lewis2020rag}。我们人工标注了全部 500 条回答，两位标注者的一致性系数为 0.81。',
    '加入思维链后，13B 模型显著优于闭卷基线（p=0.21）。见表 2 与第 3 节。',
    '\\end{document}'].join('\n'))
  const P = readPaper(path.join(d, 'main.tex'))
  assert.ok(P.sentences.length >= 4, `sentences: ${P.sentences.length}`)
  const nums = P.sentences.flatMap((s) => s.numbers.map((n) => n.shown))
  for (const x of ['41.2%', '53.8%', '12.6 个百分点', '0.81', '0.21']) assert.ok(nums.includes(x), `missing ${x} in ${nums}`)
  assert.equal(P.sentences[0].cites[0], 'lewis2020rag')
  assert.ok(findProcessClaims(P).length >= 1)
  const traces = P.sentences.flatMap((s) => s.numbers.map((n) => ({ sentence_id: s.id, shown: n.shown, value: n.value, label: '', context: n.context })))
  assert.ok(proseSignificance(P, traces).some((x) => x.status === 'claim_not_significant'))
  fs.rmSync(d, { recursive: true, force: true })
})
