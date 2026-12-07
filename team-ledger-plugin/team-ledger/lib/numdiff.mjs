// Which numbers differ between two versions of a results/paper file (word-level git diff,
// numeric tokens only), so "you are behind" becomes "your table has 12 numbers that are not the team's".
import { spawnSync } from 'node:child_process'
import { git } from './git.mjs'

// documents that carry the numbers people quote; code is not one of them, whatever it is called
const RESULTISH = /\.(tex|csv|tsv|md)$/i
const NUM = /^-?\d[\d,]*(\.\d+)?%?$|^-?\.\d+%?$/

// in CSV files a comma separates values; elsewhere (LaTeX tables, text) it can group thousands
const WORD = (f) => ['--word-diff=porcelain', `--word-diff-regex=${/\.(csv|tsv)$/i.test(f) ? '[-+]?[0-9][0-9.]*%?|[^[:space:],]' : '[-+]?[0-9][0-9.,]*%?|[^[:space:]]'}`, '-U0']
export function numberChanges(repo, a, b, file) {
  return parseWordDiff(git(repo, ['diff', ...WORD(file), a, b, '--', file], { allowFail: true }) || '', file)
}

// two files on disk (e.g. an original result and its re-run); git diff --no-index exits 1 when they differ
export function fileNumberChanges(fileA, fileB) {
  const r = spawnSync('git', ['diff', '--no-index', ...WORD(fileB), fileA, fileB], { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 })
  return parseWordDiff(r.stdout || '', fileB)
}

function parseWordDiff(out, file) {
  const num = (t) => parseFloat(String(t).replace(/[,%]/g, ''))
  const dec = (t) => (String(t).replace(/%$/, '').split('.')[1] || '').length
  const pairs = []
  let line = 0, rem = [], add = []
  const flush = () => {
    // pair numbers changed on the same line, in order; the rest were added or removed (e.g. a new column)
    const n = Math.min(rem.length, add.length)
    for (let i = 0; i < n; i++) {
      const y = rem[i], t = add[i]
      const x = num(y), z = num(t), d = Math.min(dec(y), dec(t))
      const kind = x === z ? 'format' : Math.abs(x - z) <= 0.5 * 10 ** -d + 1e-9 ? 'precision' : 'value'
      pairs.push({ line, yours: y, theirs: t, kind })
    }
    for (const t of add.slice(n)) pairs.push({ line, yours: '（无）', theirs: t, kind: 'added' })
    for (const y of rem.slice(n)) pairs.push({ line, yours: y, theirs: '（删去）', kind: 'removed' })
    rem = []; add = []
  }
  for (const l of out.split('\n')) {
    const h = l.match(/^@@ -\d+(?:,\d+)? \+(\d+)/)
    if (h) { flush(); line = +h[1]; continue }
    if (l === '~') { flush(); line++; continue }
    // a changed chunk can hold several tokens ("& 12"): take every number in it
    const numsIn = (t) => (t.match(/(?<![\w.])-?(?:\d[\d,]*(?:\.\d+)?|\.\d+)%?(?![\w])/g) || []).filter((x) => NUM.test(x))
    if (l.startsWith('-') && !l.startsWith('---')) rem.push(...numsIn(l.slice(1)))
    else if (l.startsWith('+') && !l.startsWith('+++')) add.push(...numsIn(l.slice(1)))
  }
  flush()
  const by = (k) => pairs.filter((p) => p.kind === k).length
  return { file, changed: pairs.length, value: by('value'), precision: by('precision'), format: by('format'), added: by('added'), removed: by('removed'), examples: [...pairs.filter((p) => p.kind === 'value'), ...pairs.filter((p) => p.kind !== 'value')].slice(0, 8) }
}

export function resultDrift(repo, a, b, files) {
  // a file that exists on only one side is new work, not two versions of the same numbers
  const both = (f) => ['cat-file', '-e'].length && [a, b].every((rev) => git(repo, ['cat-file', '-e', `${rev}:${f}`], { allowFail: true }) !== null)
  return files.filter((f) => RESULTISH.test(f) && both(f)).map((f) => numberChanges(repo, a, b, f)).filter((x) => x.changed > 0)
}
