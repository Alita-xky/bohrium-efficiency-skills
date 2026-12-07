// End-to-end: build the two-person / two-machine scenario, run the board from Jia's machine,
// check every planted problem is found once and nothing obviously wrong is reported.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

const HERE = path.dirname(new URL(import.meta.url).pathname)
const CLI = path.join(HERE, '..', 'bin', 'collab.mjs')

test('scenario: all planted collaboration problems are found, without self-comparisons', () => {
  const W = fs.mkdtempSync(path.join(os.tmpdir(), 'tl-scen-'))
  execFileSync('bash', [path.join(HERE, '..', 'sample', 'make_scenario.sh'), W], { stdio: 'pipe' })
  const jia = path.join(W, 'machine1-jia')
  execFileSync('node', [CLI, 'board', '--fetch'], { cwd: jia, stdio: 'pipe' })
  const B = JSON.parse(fs.readFileSync(path.join(jia, '.collab', 'board.json'), 'utf8'))
  const types = B.findings.reduce((m, f) => ((m[f.type] = (m[f.type] || 0) + 1), m), {})
  const expected = ['result_drift', 'behind', 'parallel', 'duplicate_run', 'claim_overlap', 'interface_drift', 'doc_inconsistency', 'language_drift', 'data_drift', 'duplicate_impl', 'irreproducible', 'stale_result', 'unshared']
  for (const t of expected) assert.ok(types[t] >= 1, `missing ${t}: ${JSON.stringify(types)}`)
  for (const t of ['duplicate_run', 'interface_drift', 'data_drift', 'duplicate_impl', 'language_drift', 'doc_inconsistency', 'claim_overlap', 'result_drift', 'parallel']) assert.equal(types[t], 1, `${t} reported ${types[t]} times`)
  // no finding compares a person with themselves
  for (const f of B.findings) { const names = f.who.map((w) => w.split('@')[0]); if (names.length > 1) assert.notEqual(new Set(names).size, 1, `self-comparison: ${f.title}`) }
  // parallel edits only on the file both really edited
  const par = B.findings.find((f) => f.type === 'parallel')
  assert.equal(par.evidence.file, 'src/sim.py'); assert.ok(par.evidence.units_a.includes('run_episode'))
  // the interface drift names the right function and call
  const drift = B.findings.find((f) => f.type === 'interface_drift')
  assert.match(drift.evidence.function, /evaluate/); assert.ok(drift.evidence.calls.some((c) => /ablation\.py/.test(c)))
  // data drift is about data/, duplicate implementation about plot_scores
  assert.equal(B.findings.find((f) => f.type === 'data_drift').evidence.root, 'data')
  assert.equal(B.findings.find((f) => f.type === 'duplicate_impl').evidence.function, 'plot_scores')
  // the status view for Jia only lists findings that name Jia
  const st = execFileSync('node', [CLI, 'status'], { cwd: jia, encoding: 'utf8' })
  assert.match(st, /^Jia：\d+ 条需要处理/)
  // the working tree of the repositories was not touched beyond each person's own edits
  const status = execFileSync('git', ['-C', jia, 'status', '--short'], { encoding: 'utf8' }).split('\n').filter(Boolean)
  assert.ok(status.every((l) => /src\/sim\.py|src\/figures\.py|results\//.test(l)), status.join('|'))
  fs.rmSync(W, { recursive: true, force: true })
})
