// DeepSeek Harness plugin: "论断台账 / Claim Ledger".
// Registers tools that check a paper draft's claims against their evidence, and a
// bundled skill that tells the agent how to run the check and walk the author through it.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { loadConfig, runLedger } from '../lib/ledger.mjs'
import { makeModel } from '../lib/llm.mjs'
import { checkStale } from '../lib/numbers.mjs'
import { scanPackage, defaultIdentity } from '../lib/leaks.mjs'
import { readPaper } from '../lib/tex.mjs'
import { readPdfPaper } from '../lib/pdf.mjs'

export const name = 'claim-ledger'
export const inject = ['tools'] // llm and skills are optional: looked up with ctx.get() where used

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SKILL_DIR = path.join(HERE, '..', 'skill', 'claim-ledger')

const text = (v) => [{ type: 'text', text: v }]
const out = { schema: { type: 'string' }, render: (_a, v) => text(v) }

function findMainTex(dir) {
  const tex = fs.readdirSync(dir).filter((f) => f.endsWith('.tex'))
  return tex.find((f) => /\\begin\{document\}/.test(fs.readFileSync(path.join(dir, f), 'utf8'))) || tex[0]
}

function topItems(L, n = 20) {
  const red = []
  const S = L.sections
  for (const r of S.refs?.items || []) if (r.status === 'error') red.push(`[文献] ${r.key}: ${r.issues.map((i) => i.msg).join('；')}`)
  for (const r of S.support?.items || []) if (['contradicted', 'quote_not_in_source'].includes(r.verdict)) red.push(`[引用] ${r.sentence_id} [${r.key}] ${r.why}`)
  for (const r of S.support?.items || []) if (r.verdict === 'partly') red.push(`[引用·部分] ${r.sentence_id} [${r.key}] ${r.why}`)
  for (const s of S.numbers?.stale || []) if (s.status !== 'ok' && s.status !== 'ok_file_changed') red.push(`[过期] ${s.id} 写 ${s.shown}，出处现在 ${s.now?.value}（${path.basename(s.evidence.file)}::${s.evidence.addr}）`)
  for (const t of S.numbers?.items || []) if (t.status === 'mismatch') red.push(`[数对不上] ${t.id} 写 ${t.shown}，${path.basename(t.near.file)}::${t.near.addr} 应印成 ${t.near.prints}`)
  for (const t of S.numbers?.items || []) if (t.status === 'no_source') red.push(`[无出处] ${t.id} ${t.shown} ${t.label || `${t.row || ''} ${t.col || ''}`}`.trim())
  for (const c of S.compare?.prose || []) red.push(`[显著性] ${c.sentence_id} ${c.msg}`)
  for (const c of S.compare?.stars || []) if (c.status !== 'ok') red.push(`[星号] ${c.row}/${c.col}=${c.shown}: ${c.msg}`)
  for (const c of S.process?.items || []) if (c.status === 'needs_record' || c.status === 'review') red.push(`[过程] ${c.sentence_id} ${c.cues.join('、')} → ${c.actor}；需要：${c.record_needed || '记录'}`)
  const pk = {}
  for (const f of S.package?.findings || []) if (f.severity !== 'review') pk[f.kind] = (pk[f.kind] || 0) + 1
  for (const [k, v] of Object.entries(pk)) red.push(`[投稿包] ${k} ×${v}`)
  return red.slice(0, n).join('\n') + (red.length > n ? `\n… 另有 ${red.length - n} 条，见 report.html` : '')
}

// Every tool call is appended to <ledger out>/tool_calls.jsonl (and to $CLAIM_LEDGER_TRACE when set),
// so a run inside DSH leaves a record of what was asked and what came back.
function traceCall(name, args, result, ms, error) {
  const rec = { ts: new Date().toISOString(), tool: name, args, ms, ok: !error, result: error ? String(error.message || error) : String(result).slice(0, 20000) }
  const targets = []
  try { if (args.config) targets.push(path.join(loadConfig(args.config).out, 'tool_calls.jsonl')) } catch { /* no config yet */ }
  if (process.env.CLAIM_LEDGER_TRACE) targets.push(process.env.CLAIM_LEDGER_TRACE)
  for (const t of targets) { try { fs.mkdirSync(path.dirname(t), { recursive: true }); fs.appendFileSync(t, JSON.stringify(rec) + '\n') } catch { /* tracing never breaks a tool */ } }
}

function traced(def) {
  const run = def.execute
  return { ...def, async execute(args, exec) {
    const t0 = Date.now()
    try { const r = await run(args, exec); traceCall(def.name, args, r, Date.now() - t0); return r } catch (e) { traceCall(def.name, args, null, Date.now() - t0, e); throw e }
  } }
}

export function apply(ctx, config = {}) {
  const provider = config.provider || 'deepseek-official'
  const modelId = config.model || 'deepseek-flash'

  ctx.tools.register(defineTool(traced({
    name: 'claim_ledger_init',
    description: 'Create claim-ledger.json for a LaTeX paper: which main .tex, .bib, result folders (where the numbers came from) and the folder or zip to be submitted. Run once per paper before claim_ledger_run.',
    parameters: {
      paper_dir: { type: 'string', required: true, description: 'Absolute folder that holds the paper .tex files, or the absolute path of a .pdf when only the PDF is available' },
      results: { type: 'string', description: 'Comma-separated folders or files with the result statistics (json/csv/md), absolute or relative to paper_dir' },
      package: { type: 'string', description: 'Folder, .zip or .pdf that will be submitted (for the leak scan); default: paper_dir' },
      aliases: { type: 'string', description: 'Optional JSON object mapping table labels to result-file keys, e.g. {"Summ.":"S","Pin+":"S+PinHard"}' },
      test_field: { type: 'string', description: 'Optional: where the significance test of a table cell lives, as a template over the cell value\'s JSON address split at dots ({0},{1},...; {parent}, {metric}). Example: cell value at "llama2-7b.rag.acc", test at "tests.llama2-7b.rag_vs_closed_book" -> "tests.{0}.{1}_vs_closed_book". Enables the table-star check.' },
    },
    output: out,
    async execute(args) {
      const target = path.resolve(args.paper_dir)
      const isPdf = /\.pdf$/i.test(target) && fs.statSync(target).isFile()
      const dir = isPdf ? path.dirname(target) : target
      const main = isPdf ? path.basename(target) : findMainTex(dir)
      if (!main) throw new Error(`no .tex file in ${dir} (pass a .pdf file path to check a PDF)`)
      const bib = isPdf ? undefined : fs.readdirSync(dir).find((f) => f.endsWith('.bib'))
      const cfgPath = path.join(dir, 'claim-ledger.json')
      const prev = fs.existsSync(cfgPath) ? JSON.parse(fs.readFileSync(cfgPath, 'utf8')) : {}
      const cfg = { ...prev, paper: main, bib: bib || prev.bib, results: args.results ? args.results.split(',').map((s) => s.trim()).filter(Boolean) : prev.results || [], package: args.package || prev.package || '.', out: prev.out || '.claim-ledger', aliases: args.aliases ? JSON.parse(args.aliases) : prev.aliases || {}, significance: args.test_field ? { alpha: 0.05, testAddr: args.test_field } : prev.significance }
      fs.writeFileSync(cfgPath, JSON.stringify(cfg, null, 2))
      const P = isPdf ? await readPdfPaper(target, null) : readPaper(path.join(dir, main))
      return `已写入 ${cfgPath}\n主文件 ${main}（${P.sentences.length} 句${isPdf ? '' : '/表格行'}，${P.sentences.reduce((a, s) => a + s.numbers.length, 0)} 个数字，${new Set(P.sentences.flatMap((s) => s.cites)).size} 个引用键${isPdf ? `；PDF 参考文献 ${P.pdf.references} 条，${P.pdf.style} 格式` : ''}）\n文献库 ${bib || (isPdf ? '从 PDF 参考文献列表解析' : '无')}；结果文件夹 ${cfg.results.join(', ') || '未指定（数字溯源会跳过）'}；投稿包 ${cfg.package}`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'claim_ledger_run',
    description: 'Check a paper against its evidence and write the ledger (ledger.json, numbers.lock.json, report.html workbench). Checks: refs (do cited papers exist, metadata right), support (does the cited paper say it; verbatim quote verified by code), numbers (each printed number -> result-file value), compare (significance words and table stars vs tests), process (who did reading/annotation work), package (names, paths, keys, metadata in the submission). Returns counts and the items that need the author.',
    parameters: {
      config: { type: 'string', required: true, description: 'Absolute path to claim-ledger.json' },
      only: { type: 'string', description: 'Comma-separated subset: refs,support,numbers,compare,process,package' },
      use_model: { type: 'boolean', description: 'Use the configured model for judgement steps (default true). false = rules only, items needing judgement are marked for the author.' },
      update_lock: { type: 'boolean', description: 'Overwrite numbers.lock.json with the current bindings (after the author accepted the changes)' },
    },
    output: out,
    async execute(args, exec) {
      const cfg = loadConfig(args.config)
      if (args.update_lock) cfg.updateLock = true
      const llm = ctx.get('llm')
      const useModel = args.use_model !== false && llm
      const model = makeModel({ backend: useModel ? 'dsh' : 'none', ctx: { llm }, provider, model: modelId, signal: exec?.signal, cacheDir: path.join(cfg.out, 'cache', 'llm'), logFile: path.join(cfg.out, 'model_calls.jsonl') })
      const L = await runLedger(cfg, model, { only: args.only ? args.only.split(',').map((s) => s.trim()) : undefined })
      return `台账已更新：${path.join(cfg.out, 'report.html')}\n用时 ${L.seconds}s；模型 ${L.model}${L.model_calls ? `，${L.model_calls.n} 次调用（缓存 ${L.model_calls.cached}）` : ''}\n统计：${JSON.stringify(L.counts)}\n\n需要作者处理或确认的条目：\n${topItems(L) || '（无）'}`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'claim_ledger_show',
    description: 'Show the full record of ledger items (sentence, evidence, quote, candidates) for one section, optionally filtered by sentence id or text, so you can explain an item to the author or propose a fix.',
    parameters: {
      config: { type: 'string', required: true, description: 'Absolute path to claim-ledger.json' },
      section: { type: 'string', required: true, description: 'refs | support | numbers | compare | process | package' },
      filter: { type: 'string', description: 'Sentence id (e.g. S096), citation key, or a word to match' },
    },
    output: out,
    async execute(args) {
      const cfg = loadConfig(args.config)
      const L = JSON.parse(fs.readFileSync(path.join(cfg.out, 'ledger.json'), 'utf8'))
      const sec = L.sections[args.section]
      if (!sec) return `没有 ${args.section} 这一部分（先运行 claim_ledger_run）`
      let items = sec.items || sec.findings || [...(sec.prose || []), ...(sec.stars || [])]
      if (args.filter) items = items.filter((x) => JSON.stringify(x).toLowerCase().includes(args.filter.toLowerCase()))
      return JSON.stringify(items.slice(0, 15), (k, v) => (k === 'abstract' || k === 'candidates' ? undefined : v), 1).slice(0, 12000)
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'claim_ledger_stale',
    description: 'Fast check without a model: re-read every value recorded in numbers.lock.json and list printed numbers whose result file changed so the paper is now wrong.',
    parameters: { config: { type: 'string', required: true, description: 'Absolute path to claim-ledger.json' } },
    output: out,
    async execute(args) {
      const cfg = loadConfig(args.config)
      const lockPath = path.join(cfg.out, 'numbers.lock.json')
      if (!fs.existsSync(lockPath)) return '还没有 numbers.lock.json：先运行 claim_ledger_run（numbers）。'
      const S = checkStale(JSON.parse(fs.readFileSync(lockPath, 'utf8')))
      const bad = S.filter((s) => !['ok', 'ok_file_changed'].includes(s.status))
      return `检查 ${S.length} 个已绑定的数字：${bad.length} 个需要改。\n` + bad.map((s) => `${s.id}: 稿子写 ${s.shown}；${path.basename(s.evidence.file)}::${s.evidence.addr} 现在 ${s.now?.value ?? '（' + s.status + '）'}${s.should_print != null ? `，应写 ${s.should_print}` : ''}\n   「${s.sentence.slice(0, 120)}」`).join('\n')
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'claim_ledger_scan_package',
    description: 'Scan a folder, .zip or .pdf you are about to submit for anything that breaks anonymity or leaks secrets: names, user names, emails, home paths, API keys, non-anonymous links, acknowledgments, PDF/media metadata, build files.',
    parameters: {
      path: { type: 'string', required: true, description: 'Absolute path of the folder, .zip or .pdf' },
      identity: { type: 'string', description: 'Comma-separated names, emails, institutions or handles to look for (in addition to the OS user name and git identity)' },
    },
    output: out,
    async execute(args) {
      const identity = defaultIdentity()
      if (args.identity) identity.strings.push(...args.identity.split(',').map((s) => s.trim()).filter(Boolean))
      const r = scanPackage(args.path, { identity })
      const g = {}
      for (const f of r.findings) (g[`${f.severity} | ${f.kind}`] ||= []).push(f)
      return `检查 ${r.files} 个文件，${r.findings.length} 处发现。\n` + Object.entries(g).map(([k, v]) => `${k} ×${v.length}\n` + v.slice(0, 4).map((f) => `   ${f.where}${f.line ? ':' + f.line : ''}  ${f.match}`).join('\n')).join('\n')
    },
  })))

  // Bundled skill: how to run the check and go through it with the author.
  const skills = ctx.get('skills')
  if (skills?.registerProvider) {
    const read = () => {
      const raw = fs.readFileSync(path.join(SKILL_DIR, 'SKILL.md'), 'utf8')
      const fm = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(raw)
      const description = (fm?.[1].match(/^description:\s*(.+)$/m) || [])[1]?.replace(/^["']|["']$/g, '') || 'Check a paper draft against its evidence'
      return { description, content: raw.slice(fm ? fm[0].length : 0).trim() }
    }
    skills.registerProvider(() => ({
      name: 'claim-ledger',
      async list() {
        const s = read()
        return { complete: true, candidates: [{ name: 'claim-ledger', description: s.description, invocation: { modelInvocable: true, userInvocable: true }, provider: 'claim-ledger', source: 'bundled', rank: 100, resourceBase: { kind: 'directory', path: SKILL_DIR.split(path.sep).join('/') }, locator: path.join(SKILL_DIR, 'SKILL.md') }] }
      },
      async get(candidate) {
        const { rank: _r, locator: _l, ...summary } = candidate
        return { ...summary, content: read().content }
      },
    }))
  }
}
