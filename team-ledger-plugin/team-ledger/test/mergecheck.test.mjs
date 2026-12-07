// Two lines of work that git merges without a conflict but that no longer fit together:
// one side renames a function and a LaTeX label (and fixes its own uses), the other side adds new
// uses of the old names. Each side alone is fine; the merged version breaks.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { mergeBreaks } from '../lib/mergecheck.mjs'
import { anonymize, autoAnonymizeMap } from '../lib/render.mjs'

const sh = (cwd, ...a) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@t', ...a], { cwd, encoding: 'utf8' }).trim()
const w = (d, f, t) => { fs.mkdirSync(path.dirname(path.join(d, f)), { recursive: true }); fs.writeFileSync(path.join(d, f), t) }

test('merge preview: renamed function and label are caught, untouched names are not', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'tl-mb-'))
  sh(d, 'init', '-q', '-b', 'main')
  w(d, 'lib/proto.py', 'def source_snapshot():\n    return 1\n\ndef keep_me():\n    return 2\n')
  w(d, 'scripts/old.py', 'from lib.proto import source_snapshot, keep_me\nprint(source_snapshot(), keep_me())\n')
  w(d, 'paper/main.tex', '\\section{A}\nSee Table~\\ref{tab:robust}.\n\n\n\n\n\n\n\\begin{table}\\label{tab:robust}\\end{table}\n\\section{B}\nEnd.\n')
  sh(d, 'add', '.'); sh(d, 'commit', '-qm', 'base')
  sh(d, 'checkout', '-qb', 'rename')
  w(d, 'lib/proto.py', 'def code_snapshot():\n    return 1\n\ndef keep_me():\n    return 2\n')
  w(d, 'scripts/old.py', 'from lib.proto import code_snapshot, keep_me\nprint(code_snapshot(), keep_me())\n')
  w(d, 'paper/main.tex', '\\section{A}\nSee Table~\\ref{tab:robustness}.\n\n\n\n\n\n\n\\begin{table}\\label{tab:robustness}\\end{table}\n\\section{B}\nEnd.\n')
  sh(d, 'commit', '-qam', 'rename'); const R = sh(d, 'rev-parse', 'HEAD')
  sh(d, 'checkout', '-q', 'main')
  w(d, 'scripts/new.py', 'from lib.proto import source_snapshot, keep_me\nprint(source_snapshot(), keep_me())\n')
  w(d, 'paper/main.tex', '\\section{A}\nSee Table~\\ref{tab:robust}.\n\n\n\n\n\n\n\\begin{table}\\label{tab:robust}\\end{table}\n\\section{B}\nAs Table~\\ref{tab:robust} shows.\n')
  sh(d, 'add', '.'); sh(d, 'commit', '-qm', 'new uses'); const A = sh(d, 'rev-parse', 'HEAD')
  const out = mergeBreaks(d, A, R)
  const keys = out.map((x) => `${x.file}:${x.key}`).sort()
  assert.deepEqual(keys, ['paper/main.tex:tab:robust', 'scripts/new.py:source_snapshot'])
  assert.ok(out.every((x) => x.user === 'a' && x.dropper === 'b'))
  assert.deepEqual(out.find((x) => x.kind === 'import').hint.renamed_to, ['code_snapshot'])
  assert.deepEqual(out.find((x) => x.kind === 'label').hint.renamed_to, ['tab:robustness'])
  // a line of work that already contains the other has nothing new to fit
  assert.deepEqual(mergeBreaks(d, sh(d, 'rev-parse', 'HEAD~1'), A), [])
})

test('anonymised board: commit authors and home folders are replaced, demo labels kept', () => {
  const board = { members: [{ member: '成员A', host: 'Mac' }], findings: [{ who: ['成员A@Mac', 'Real Person'], title: 'x', evidence: { cmd: '/Users/someone/proj/.venv/bin/python a.py', commits: [{ author: 'Other Name' }] } }] }
  const t = JSON.stringify(anonymize(board, autoAnonymizeMap(board)))
  assert.ok(!/Real Person|Other Name|someone/.test(t), t)
  assert.ok(t.includes('成员A@机器1') && t.includes('~/proj'))
  const map = autoAnonymizeMap(board)
  assert.notEqual(map['Real Person'], '成员A')
})
