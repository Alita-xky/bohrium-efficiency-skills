// Load the DSH plugin with a stand-in context and call each tool directly (no model, no DSH needed
// beyond the @deepseek-ai/dsh-tools package). Usage: node test/plugin_smoke.mjs [paper.pdf]
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
let plugin
try { plugin = await import('../plugin/index.js') } catch (e) { console.log('skip: DSH tools package not resolvable here —', e.message.slice(0, 80)); process.exit(0) }
const tools = {}
plugin.apply({ tools: { register: (t) => { tools[t.name] = t } }, get: () => null }, {})
console.log('registered:', Object.keys(tools).join(', '))
const exec = { signal: new AbortController().signal }
const call = async (name, args) => { const t = tools[name]; const run = t.execute || t.definition?.execute; return run.call(t, args, exec) }
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cl-smoke-'))
for (const f of ['main.tex', 'refs.bib']) fs.copyFileSync(new URL(`../sample/${f}`, import.meta.url), path.join(tmp, f))
fs.cpSync(new URL('../sample/results', import.meta.url), path.join(tmp, 'results'), { recursive: true })
console.log((await call('claim_ledger_init', { paper_dir: tmp, results: 'results' })).split('\n')[0])
const out = await call('claim_ledger_run', { config: path.join(tmp, 'claim-ledger.json'), only: 'numbers,compare,process', use_model: false })
console.log(out.split('\n').slice(0, 3).join(' | '))
console.log((await call('claim_ledger_stale', { config: path.join(tmp, 'claim-ledger.json') })).split('\n')[0])
console.log((await call('claim_ledger_show', { config: path.join(tmp, 'claim-ledger.json'), section: 'numbers', filter: '56.7' })).slice(0, 120).replace(/\n/g, ' '))
console.log((await call('claim_ledger_scan_package', { path: fileURLToPathSafe('../sample/package') })).split('\n')[0])
if (process.argv[2]) console.log((await call('claim_ledger_init', { paper_dir: path.resolve(process.argv[2]) })).split('\n').slice(0, 2).join(' | '))
fs.rmSync(tmp, { recursive: true, force: true })
function fileURLToPathSafe(rel) { return new URL(rel, import.meta.url).pathname }
