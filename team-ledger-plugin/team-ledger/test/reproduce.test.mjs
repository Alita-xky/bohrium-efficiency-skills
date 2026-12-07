// A result made with uncommitted code can be re-made elsewhere from its birth certificate alone,
// after the change is gone from the working copy; without the saved change it comes out different.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync, spawnSync } from 'node:child_process'

const CLI = path.join(path.dirname(new URL(import.meta.url).pathname), '..', 'bin', 'collab.mjs')
const sh = (cwd, ...a) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@t', ...a], { cwd, encoding: 'utf8' }).trim()

test('reproduce: certificate carries the uncommitted change; without it the numbers differ', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'tl-rep-'))
  sh(d, 'init', '-q', '-b', 'main')
  fs.writeFileSync(path.join(d, 'cost.py'), 'COST = 0.0\n')
  fs.writeFileSync(path.join(d, 'exp.py'), 'import sys\nfrom cost import COST\nopen(sys.argv[sys.argv.index("--csv") + 1], "w").write("seed,value\\n" + "".join(f"{s},{1 - COST * s:.3f}\\n" for s in range(5)))\n')
  sh(d, 'add', '.'); sh(d, 'commit', '-qm', 'base')
  execFileSync('node', [CLI, 'init', '--as', 'x', '--host', 'h'], { cwd: d })
  fs.writeFileSync(path.join(d, 'cost.py'), 'COST = 0.05\n') // uncommitted
  fs.mkdirSync(path.join(d, 'results'))
  execFileSync('node', [CLI, 'run', '--', 'python3', 'exp.py', '--csv', 'results/r.csv'], { cwd: d, stdio: 'pipe', env: { ...process.env, PYTHONPATH: '.' } })
  const cert = path.join(d, 'results', 'r.csv.provenance.json')
  const st = JSON.parse(fs.readFileSync(cert, 'utf8'))
  assert.ok(st.code.dirty && st.code.patch.endsWith('\n') && st.env.PYTHONPATH === '.')
  assert.ok(!JSON.stringify(st.inputs).includes(d), 'inputs are stored relative to the repository')
  sh(d, 'checkout', '-q', '--', 'cost.py') // the change is gone (machine wiped, or reverted)
  const ok = spawnSync('node', [CLI, 'reproduce', cert, '--quiet'], { cwd: d, encoding: 'utf8' })
  assert.equal(ok.status, 0, ok.stdout + ok.stderr)
  assert.match(ok.stdout, /复现一致/)
  const no = spawnSync('node', [CLI, 'reproduce', cert, '--quiet', '--no-patch'], { cwd: d, encoding: 'utf8' })
  assert.equal(no.status, 1)
  assert.match(no.stdout, /4 个数值不同/)
  assert.equal(sh(d, 'status', '--porcelain', '--untracked-files=no'), '', 'tracked files are untouched')
})
