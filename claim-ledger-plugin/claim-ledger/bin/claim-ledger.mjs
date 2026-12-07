#!/usr/bin/env node
// claim-ledger <config.json> [--only refs,support,numbers,compare,process,package] [--backend none|openai|claude-cli] [--model m] [--update-lock]
import path from 'node:path'
import { loadConfig, runLedger } from '../lib/ledger.mjs'
import { makeModel } from '../lib/llm.mjs'
const args = process.argv.slice(2)
const flag = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d }
const cfgPath = args.find((a) => a.endsWith('.json'))
if (!cfgPath) { console.error('usage: claim-ledger <claim-ledger.json> [--only refs,support,...] [--backend none|openai|claude-cli]'); process.exit(2) }
const cfg = loadConfig(cfgPath)
if (args.includes('--update-lock')) cfg.updateLock = true
const backend = flag('--backend', process.env.CLAIM_LEDGER_BACKEND || 'none')
const model = makeModel({ backend, model: flag('--model', process.env.CLAIM_LEDGER_MODEL || (backend === 'claude-cli' ? 'haiku' : undefined)), cacheDir: path.join(cfg.out, 'cache', 'llm'), logFile: path.join(cfg.out, 'model_calls.jsonl') })
const only = flag('--only') ? flag('--only').split(',') : undefined
const L = await runLedger(cfg, model, { only, log: (m) => process.stderr.write(m + '\n') })
console.log(JSON.stringify({ out: cfg.out, counts: L.counts, model_calls: L.model_calls, seconds: L.seconds }, null, 1))
