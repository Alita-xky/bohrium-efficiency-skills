// node --test test/   (no network, no model)
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { definitionsOf, parseUnifiedZero, changedUnits } from '../lib/hunks.mjs'
import { numberChanges } from '../lib/numdiff.mjs'
import { quantityMentions, docInconsistencies, languageDrift, bodyNumbers } from '../lib/docs.mjs'
import { interfaceFacts } from '../lib/snapshot.mjs'
import { experimentKey } from '../lib/stamp.mjs'

const repo = () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'tl-unit-'))
  const g = (...a) => execFileSync('git', ['-C', d, ...a], { encoding: 'utf8' })
  g('init', '-q'); g('config', 'user.name', 'T'); g('config', 'user.email', 't@example.org')
  return { d, g, w: (f, t) => { fs.mkdirSync(path.dirname(path.join(d, f)), { recursive: true }); fs.writeFileSync(path.join(d, f), t) } }
}

test('hunks: changed lines map to functions and sections; new definitions are recognised', () => {
  const py = 'import x\n\ndef a():\n    return 1\n\nclass B:\n    def m(self):\n        return 2\n'
  assert.deepEqual(definitionsOf('f.py', py).map((d) => d.name), ['a', 'B', 'm'])
  assert.deepEqual(definitionsOf('p.tex', '\\section{Intro}\ntext\n\\subsection{Setup}\n').map((d) => d.name), ['Intro', 'Setup'])
  const diff = 'diff --git a/f.py b/f.py\n@@ -4 +4 @@\n-    return 1\n+    return 3\n@@ -8,0 +9,2 @@\n+def c():\n+    pass\n'
  const after = py.replace('return 1', 'return 3') + 'def c():\n    pass\n'
  const [u] = changedUnits(parseUnifiedZero(diff), { 'f.py': after }, { 'f.py': py })
  assert.ok(u.units.includes('a')); assert.ok(u.newUnits.includes('c')); assert.ok(!u.newUnits.includes('a'))
})

test('numdiff: real value changes vs precision-only vs new numbers', () => {
  const { d, g, w } = repo()
  w('t.tex', 'A & 98 & 50 \\\\\nB & 61.5 & 10 \\\\\n'); g('add', '-A'); g('commit', '-qm', '1')
  w('t.tex', 'A & 97.5 & 50 & 12 \\\\\nB & 63.0 & 10 & 9 \\\\\n'); g('commit', '-qam', '2')
  const r = numberChanges(d, 'HEAD~1', 'HEAD', 't.tex')
  assert.equal(r.precision, 1) // 98 -> 97.5
  assert.equal(r.value, 1) // 61.5 -> 63.0
  assert.equal(r.added, 2) // new column
})

test('docs: a setting stated differently in text and table; language versions; multi-digit only', () => {
  const { d, g, w } = repo()
  w('paper/method.tex', 'We evaluate over 10 seeds with 6 participants.\n')
  w('paper/table.tex', 'Method & Score & Seeds \\\\\nOurs & 63.0 & 20 \\\\\n')
  w('paper/r_en.tex', '\\begin{document}Accuracy 61.5\\% with 95\\% intervals, 1{,}800 items.\\end{document}')
  w('paper/r_zh.tex', '\\begin{document}准确率 61.5\\%，共 1800 道题，两个版本。\\end{document}')
  g('add', '-A'); g('commit', '-qm', 'x')
  const m = quantityMentions(d, null, ['paper/method.tex', 'paper/table.tex'])
  assert.ok(m.some((x) => x.noun === 'seed' && x.value === '10') && m.some((x) => x.noun === 'seed' && x.value === '20'))
  const inc = docInconsistencies(d, null, ['paper/method.tex', 'paper/table.tex'])
  assert.equal(inc.length, 1); assert.deepEqual(inc[0].values.sort(), ['10', '20'])
  const lang = languageDrift(d, null, ['paper/r_en.tex', 'paper/r_zh.tex'])
  assert.equal(lang.length, 1); assert.deepEqual(lang[0].onlyA.map((x) => x.v), ['95']); assert.deepEqual(lang[0].onlyB, [])
  assert.ok(!bodyNumbers('\\begin{document}two versions, 第1次, 3 cases\\end{document}').length)
})

test('interface facts: signature change and old-style calls; experiment identity ignores output paths', () => {
  const diff = 'diff --git a/s.py b/s.py\n-def evaluate(n_seeds, horizon=20):\n+def evaluate(n_seeds, horizon, discount):\ndiff --git a/a.py b/a.py\n+print(evaluate(5))\n'
  const f = interfaceFacts(diff)
  assert.equal(f.signatureChanges[0].name, 'evaluate'); assert.equal(f.signatureChanges[0].required, 3)
  assert.ok(f.calls.some((c) => c.name === 'evaluate' && c.args === 1))
  assert.equal(experimentKey(['python3', 'x.py', '--seeds', '20', '--out', 'a'], []), experimentKey(['python3', 'x.py', '--seeds', '20', '--out', 'b'], []))
  assert.notEqual(experimentKey(['python3', 'x.py', '--seeds', '20'], []), experimentKey(['python3', 'x.py', '--seeds', '10'], []))
})
