// Run every check on one paper and write the ledger: ledger.json (all items with evidence),
// numbers.lock.json (which value each printed number came from), report.html (workbench),
// report.md (short summary). Reads claim-ledger.json next to the paper for settings.
import fs from 'node:fs'
import path from 'node:path'
import { readPaper } from './tex.mjs'
import { readPdfPaper } from './pdf.mjs'
import { readBib } from './bib.mjs'
import { checkBib } from './cite.mjs'
import { checkSupport } from './support.mjs'
import { buildIndex, vocabulary } from './evidence.mjs'
import { traceNumbers, labelProse, resolveAmbiguous, rowConsistency, makeLock, checkStale, saveJson } from './numbers.mjs'
import { findProcessClaims, classifyProcessClaims, processStatus } from './process.mjs'
import { proseSignificance, starChecks, multiplicity } from './compare.mjs'
import { scanPackage, defaultIdentity } from './leaks.mjs'
import { renderHtml, renderMd } from './report.mjs'

export function loadConfig(configPath) {
  const dir = path.dirname(path.resolve(configPath))
  const c = JSON.parse(fs.readFileSync(configPath, 'utf8'))
  const abs = (p) => (p ? path.resolve(dir, p) : p)
  return {
    ...c, dir,
    paper: abs(c.paper), bib: abs(c.bib),
    results: [].concat(c.results || []).map(abs),
    package: c.package ? abs(c.package) : null,
    out: abs(c.out || '.claim-ledger'),
  }
}

export async function runLedger(cfg, model, { only, log = () => {} } = {}) {
  const want = (k) => !only || only.includes(k)
  fs.mkdirSync(cfg.out, { recursive: true })
  const cacheDir = path.join(cfg.out, 'cache')
  const t0 = Date.now()
  const isPdf = /\.pdf$/i.test(cfg.paper)
  const paper = isPdf ? await readPdfPaper(cfg.paper, model) : readPaper(cfg.paper)
  const L = { tool: 'claim-ledger', version: '0.4.0', input: isPdf ? { kind: 'pdf', ...paper.pdf } : { kind: 'latex' }, created: new Date().toISOString(), paper: cfg.paper, files: paper.files, model: model?.backend === 'none' ? 'none' : [model?.backend, model?.provider, model?.model].filter(Boolean).join(':'), counts: {}, sections: {} }
  log(`读入稿件：${paper.sentences.length} 句（含表格行），${paper.files.length} 个文件`)
  // re-running only some checks keeps the other sections from the previous ledger
  const prevPath = path.join(cfg.out, 'ledger.json')
  if (only && fs.existsSync(prevPath)) {
    try { const prev = JSON.parse(fs.readFileSync(prevPath, 'utf8')); if (prev.paper === cfg.paper) { L.sections = prev.sections || {}; L.kept_from = prev.created } } catch { /* start fresh */ }
  }

  // 1. references: exist? metadata right?
  let refs = []
  if (isPdf) log(`PDF：引用格式 ${paper.pdf.style}，参考文献 ${paper.pdf.references} 条（${paper.pdf.parsed_by === 'model' ? '模型解析' : '规则解析'}）`)
  if (want('refs') && (cfg.bib || isPdf)) {
    const used = new Set(paper.sentences.flatMap((s) => s.cites))
    const entries = cfg.bib ? readBib(cfg.bib) : paper.bib
    refs = await checkBib(entries, used, { cacheDir, onProgress: (r) => log(`文献 ${r.key}: ${r.status}`) })
    const missing = [...used].filter((k) => !entries.some((e) => e.key === k))
    L.sections.refs = { items: refs, cited_but_missing: missing, uncited: refs.filter((r) => r.cited === false).map((r) => r.key) }
  }

  // 2. does each cited paper say what the sentence claims?
  if (!refs.length && L.sections.refs) refs = L.sections.refs.items
  if (want('support') && refs.length) {
    const byKey = Object.fromEntries(refs.map((r) => [r.key, r]))
    const pairs = paper.sentences.flatMap((s) => s.cites.map((k) => ({ sentence: s, key: k, source: { title: byKey[k]?.match?.title, abstract: byKey[k]?.match?.abstract, url: byKey[k]?.match?.url, arxiv: byKey[k]?.match?.source === 'arXiv' ? byKey[k].match.id : null, web: byKey[k]?.kind === 'web' ? byKey[k].match?.url : null } })))
    L.sections.support = { items: await checkSupport(pairs, model, { cacheDir, onProgress: (r) => log(`引用 ${r.key} @${r.sentence_id}: ${r.verdict}`) }) }
  }

  // 3. numbers -> result files; lock; stale check against an earlier lock
  if (want('numbers') && cfg.results.length) {
    const index = buildIndex(cfg.results, { maxBytes: cfg.maxResultBytes || 2_000_000 })
    log(`结果文件：${index.length} 个，${index.reduce((a, f) => a + f.items.length, 0)} 个数值`)
    const dims = vocabulary(index)
    await labelProse(paper, model, { dims, aliases: cfg.aliases || {} })
    const traces = traceNumbers(paper, index, { aliases: cfg.aliases || {}, dims })
    await resolveAmbiguous(traces, model, { aliases: cfg.aliases || {}, dims })
    rowConsistency(traces)
    const lockPath = path.join(cfg.out, 'numbers.lock.json')
    let stale = null
    if (fs.existsSync(lockPath)) stale = checkStale(JSON.parse(fs.readFileSync(lockPath, 'utf8')))
    const lock = makeLock(traces, cfg.paper)
    if (!fs.existsSync(lockPath) || cfg.updateLock) saveJson(lockPath, lock)
    L.sections.numbers = { results: cfg.results, index_files: index.map((f) => ({ file: f.file, hash: f.hash, values: f.items.length })), items: traces.map(({ candidates, ...t }) => ({ ...t, candidates: t.status === 'ambiguous' ? candidates : undefined })), stale }

    // 4. comparisons and significance
    if (want('compare')) {
      const sig = cfg.significance || {}
      L.sections.compare = { prose: proseSignificance(paper, traces, sig), stars: starChecks(traces, sig), multiplicity: multiplicity(paper, traces) }
    }
  }

  // 5. statements about how the work was done
  if (want('process')) {
    const claims = findProcessClaims(paper)
    await classifyProcessClaims(claims, model)
    L.sections.process = { items: processStatus(claims, cfg.records || {}) }
  }

  // 6. the package you will submit
  if (want('package') && cfg.package) {
    const identity = defaultIdentity()
    identity.strings.push(...(cfg.identity || []))
    L.sections.package = scanPackage(cfg.package, { identity })
  }

  L.counts = summarize(L)
  L.seconds = Math.round((Date.now() - t0) / 1000)
  L.model_calls = model?.calls ? { n: model.calls.length, cached: model.calls.filter((c) => c.cached).length, usd: +model.calls.reduce((a, c) => a + (c.usage?.cost_usd || 0), 0).toFixed(4) } : null
  // decisions exported from an earlier report (decisions.json in the output folder) carry over
  let decisions = {}
  const dp = cfg.decisions ? path.resolve(cfg.dir, cfg.decisions) : path.join(cfg.out, 'decisions.json')
  if (fs.existsSync(dp)) { try { decisions = JSON.parse(fs.readFileSync(dp, 'utf8')) } catch { /* ignore */ } }
  L.decisions = { file: fs.existsSync(dp) ? dp : null, n: Object.keys(decisions).length, by: Object.values(decisions).reduce((a, d) => ((a[d.decision || 'none'] = (a[d.decision || 'none'] || 0) + 1), a), {}) }
  saveJson(path.join(cfg.out, 'ledger.json'), L)
  fs.writeFileSync(path.join(cfg.out, 'report.html'), renderHtml(L, decisions))
  fs.writeFileSync(path.join(cfg.out, 'report.md'), renderMd(L))
  return L
}

export function summarize(L) {
  const c = {}
  const tally = (arr, key) => (arr || []).reduce((a, x) => ((a[x[key]] = (a[x[key]] || 0) + 1), a), {})
  if (L.sections.refs) c.refs = tally(L.sections.refs.items, 'status')
  if (L.sections.support) c.support = tally(L.sections.support.items, 'verdict')
  if (L.sections.numbers) { c.numbers = tally(L.sections.numbers.items, 'status'); if (L.sections.numbers.stale) c.stale = tally(L.sections.numbers.stale, 'status') }
  if (L.sections.compare) {
    c.compare = { ...tally(L.sections.compare.prose, 'status') }
    for (const [k, v] of Object.entries(tally(L.sections.compare.stars, 'status'))) c.compare[k === 'ok' ? 'stars_ok' : k] = (c.compare[k] || 0) + v
    if (L.sections.compare.multiplicity.status !== 'ok') c.compare.not_addressed = 1
  }
  if (L.sections.process) c.process = tally(L.sections.process.items, 'status')
  if (L.sections.package) {
    // count kinds of problems (as the workbench groups them), not every occurrence
    const groups = new Map()
    for (const f of L.sections.package.findings) groups.set(`${f.severity}|${f.kind}`, f.severity)
    c.package = [...groups.values()].reduce((a, sev) => ((a[sev] = (a[sev] || 0) + 1), a), {})
    c.package_occurrences = L.sections.package.findings.length
  }
  return c
}
