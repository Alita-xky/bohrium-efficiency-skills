// The collision a second, independent session really hit on 2026-12-01: two people claimed the
// same piece of work 16 seconds apart, in Chinese, naming different scripts but the SAME output
// file. The board said nothing. These are the cases it has to catch now — and the ones it must
// still keep quiet about.
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { analyze } from '../lib/board.mjs'

const repo = (() => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'tl-claims-'))
  execFileSync('git', ['init', '-q', d])
  return d
})()

const snap = (member, claims, extra = {}) => ({
  schema: 'team-ledger/snapshot@1', member, host: member + '机', time: new Date().toISOString(),
  repo: { branch: 'main', head: null }, dirty: [], untracked: [], unpushed: [], unpushedUnits: [],
  runs: [], interface: { signatureChanges: [], calls: [] },
  claims: claims.map((c, i) => ({ id: `${member}${i}`, status: 'active', since: new Date().toISOString(), files: [], outputs: [], ...c })),
  ...extra,
})
const overlaps = (a, b) => analyze(repo, [a, b]).findings.filter((f) => f.type === 'claim_overlap')

test('two people writing the same result file is caught, whatever they call their scripts', () => {
  const a = snap('甲', [{ goal: '把 S2 结果整理成论文用的汇总表（成功率/团队收益/95%区间）', files: ['scripts/s2_summary.py'], outputs: ['results/s2_base_summary.csv'] }])
  const b = snap('乙', [{ goal: '把 S2 base 结果汇总成论文可用的表与报告，并做种子冗余检验', files: ['scripts/s2_summarize.py'], outputs: ['results/s2_base_summary.md', 'results/s2_base_summary.csv'] }])
  const f = overlaps(a, b)
  assert.equal(f.length, 1)
  assert.equal(f[0].severity, 'high')
  assert.deepEqual(f[0].evidence.outputs, ['results/s2_base_summary.csv'])
  assert.match(f[0].title, /同一个结果文件/)
})

test('goals written in Chinese are compared by their words, not as one lump', () => {
  // before: Chinese has no spaces, the whole goal was a single token and similarity was ~0.09
  const f = overlaps(snap('甲', [{ goal: '整理 S2 实验结果' }]), snap('乙', [{ goal: '把 S2 的实验结果整理一下' }]))
  assert.equal(f.length, 1)
  assert.ok(f[0].evidence.goal_similarity >= 0.25, String(f[0].evidence.goal_similarity))
})

test('work on different parts is left alone', () => {
  for (const [x, y] of [
    ['写 S3 的实验脚本', '写 S2 的实验脚本'],   // one character apart, different task
    ['跑 S2 多种子实验', '写 S2 结果段落'],
    ['整理 S2 附录表格', '修复渲染配置的颜色 bug'],
  ]) assert.deepEqual(overlaps(snap('甲', [{ goal: x }]), snap('乙', [{ goal: y }])), [], `${x} / ${y}`)
})

test('a new file someone else has claimed is reported, even before it is committed', () => {
  const a = snap('甲', [{ goal: '写 S2 汇总脚本', files: ['scripts/s2_summary.py'] }])
  const b = snap('乙', [], { untracked: [{ file: 'scripts/s2_summary.py', defs: ['main'] }] })
  const f = analyze(repo, [a, b]).findings.filter((x) => x.type === 'claim_vs_work')
  assert.equal(f.length, 1)
  assert.match(f[0].title, /已经在写：scripts\/s2_summary\.py/)
})

test('a finding keeps its key when the list around it changes', () => {
  const a = snap('甲', [{ goal: '写 S2 汇总脚本', files: ['scripts/x.py'] }])
  const b = snap('乙', [{ goal: '写 S2 汇总脚本', files: ['scripts/x.py'] }])
  const one = overlaps(a, b)[0]
  const c = snap('丙', [{ goal: '完全无关的事：修复渲染颜色' }])
  const again = analyze(repo, [c, a, b]).findings.filter((f) => f.type === 'claim_overlap')[0]
  assert.equal(one.key, again.key)
})
