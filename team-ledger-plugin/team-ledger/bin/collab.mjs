#!/usr/bin/env node
// collab — team ledger for shared research work. Run inside the shared git repo on any machine.
//   collab init [--as NAME] [--results dir1,dir2]
//   collab claim "goal" [--files a,b/*] [--outputs x]      collab claim --done <id>
//   collab snapshot                                         (what this machine has right now)
//   collab run -- <command ...>                             (run an experiment with a birth certificate)
//   collab sync [--via git|folder] [--folder PATH] [--push] (exchange snapshots; git uses branch collab-ledger)
//   collab reproduce <result>.provenance.json [--no-patch] [--python P] [--keep]  (re-make a result from its certificate)
//   collab import <snapshot.json>                           (a teammate's snapshot sent by chat/mail)
//   collab status [--fetch]                                 (only my to-do, in the terminal)
//   collab board [--history] [--anon] [--fetch]             (merge everything -> .collab/board.html)
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { root, git } from '../lib/git.mjs'
import { takeSnapshot, ensureExcluded, loadConfig, whoami } from '../lib/snapshot.mjs'
import { runStamped } from '../lib/stamp.mjs'
import { analyze, loadSnapshots, branchSnapshots, statusText } from '../lib/board.mjs'
import { renderBoard, anonymize, autoAnonymizeMap } from '../lib/render.mjs'
import { syncSnapshots, importSnapshot } from '../lib/sync.mjs'
import { reproduce, reproText } from '../lib/reproduce.mjs'

const argv = process.argv.slice(2)
const sep = argv.indexOf('--')
const args = sep >= 0 ? argv.slice(0, sep) : argv
const rest = sep >= 0 ? argv.slice(sep + 1) : []
const cmd = args[0]
const flag = (k, d) => { const i = args.indexOf(k); return i >= 0 && args[i + 1] && !args[i + 1].startsWith('--') ? args[i + 1] : d }
const has = (k) => args.includes(k)
const repo = root(process.cwd())
const C = path.join(repo, '.collab')
const opts = { as: flag('--as'), host: flag('--host') }

// decisions recorded on the board (.collab/team-decisions.json): an item somebody has handled
// should stop being counted, or the ledger turns into noise nobody reads
const decisionsOf = () => { try { return JSON.parse(fs.readFileSync(path.join(C, 'team-decisions.json'), 'utf8')) } catch { return {} } }
const splitHandled = (board, dec) => {
  const done = (f) => (dec[f.key] || dec[f.id] || {}).decision
  const handled = board.findings.filter(done)
  return { open: { ...board, findings: board.findings.filter((f) => !done(f)) }, handled }
}

function saveConfig(cfg) { fs.mkdirSync(C, { recursive: true }); fs.writeFileSync(path.join(C, 'config.json'), JSON.stringify(cfg, null, 2)) }

const mine = () => { const cfg = loadConfig(repo); const { member, host } = whoami(repo, cfg, opts); return { member, host, file: path.join(C, 'snapshots', `${member}@${host}.json`.replace(/[^\p{L}\p{N}_@.\-]/gu, '_')) } }

if (cmd === 'init') {
  const cfg = loadConfig(repo)
  if (opts.as) cfg.member = opts.as
  if (opts.host) cfg.host = opts.host
  if (flag('--results')) cfg.results = flag('--results').split(',')
  saveConfig(cfg)
  ensureExcluded(repo)
  console.log(`已在 ${repo}/.collab 建好配置（.collab/ 只在本机，已加入 .git/info/exclude，不会进入团队仓库）。成员：${whoami(repo, cfg, opts).member}`)
} else if (cmd === 'claim') {
  const { member } = mine()
  const p = path.join(C, 'claims', `${member}.json`)
  fs.mkdirSync(path.dirname(p), { recursive: true })
  const list = fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : []
  if (flag('--done')) { const c = list.find((x) => x.id === flag('--done')); if (c) { c.status = 'done'; c.done = new Date().toISOString() } }
  else {
    const goal = args.slice(1).find((a) => !a.startsWith('--') && a !== flag('--files') && a !== flag('--outputs'))
    if (!goal) { console.error('用法：collab claim "要做的事" --files 路径1,路径2/* --outputs 结果路径'); process.exit(2) }
    list.push({ id: crypto.randomBytes(3).toString('hex'), goal, files: (flag('--files') || '').split(',').filter(Boolean), outputs: (flag('--outputs') || '').split(',').filter(Boolean), status: 'active', since: new Date().toISOString() })
  }
  fs.writeFileSync(p, JSON.stringify(list, null, 1))
  console.log(list.filter((c) => c.status === 'active').map((c) => `[${c.id}] ${c.goal}  ${c.files.join(', ')}`).join('\n') || '没有进行中的任务')
} else if (cmd === 'snapshot') {
  const { file, snap } = takeSnapshot(repo, opts)
  console.log(`快照：${file}\n分支 ${snap.repo.branch} @ ${snap.repo.head?.slice(0, 7)}，落后 ${snap.repo.behind ?? '?'} / 领先 ${snap.repo.ahead ?? '?'}；未提交 ${snap.dirty.length} 个文件，未推送 ${snap.unpushed.length} 次提交，未入库 ${snap.untracked.length} 个文件，盖章实验 ${snap.runs.length} 个，进行中任务 ${snap.claims.filter((c) => c.status !== 'done').length} 个。\n这个文件不含代码和数据，可以用 collab sync 交换，也可以直接发给队友，对方用 collab import 导入。`)
} else if (cmd === 'run') {
  if (!rest.length) { console.error('用法：collab run -- python train.py --config x.yaml --out results/run1'); process.exit(2) }
  const st = runStamped(repo, rest, opts)
  console.error(`\n[collab] 实验 ${st.id} 结束（退出码 ${st.exit}，${st.seconds}s）；出生证明：${st.cert || `.collab/runs/${st.id}.json`}${st.code.dirty ? '；注意：用了未提交的代码，补丁已存在 ' + st.code.patch_file : ''}`)
  process.exit(st.exit ?? 1)
} else if (cmd === 'reproduce') {
  if (!args[1]) { console.error('用法：collab reproduce results/x.csv.provenance.json [--no-patch] [--python 路径] [--keep]'); process.exit(2) }
  const rec = reproduce(repo, path.resolve(args[1]), { ...opts, noPatch: has('--no-patch'), python: flag('--python'), keep: has('--keep'), quiet: has('--quiet') })
  console.log(reproText(rec))
  process.exit(rec.status === 'reproduced' ? 0 : 1)
} else if (cmd === 'import') {
  const r = importSnapshot(repo, args[1])
  console.log(`已导入 ${r.member}@${r.host} 的快照（${r.time}）`)
} else if (cmd === 'sync') {
  const { file } = mine()
  takeSnapshot(repo, opts) // always share the current state, never an old snapshot
  const r = syncSnapshots(repo, file, { via: flag('--via', flag('--folder') ? 'folder' : 'git'), folder: flag('--folder'), push: has('--push') })
  console.log(r.via === 'folder' ? `已放入共享文件夹：${r.shared}；取回队友快照 ${r.received.length} 份` : `${r.pushed ? `已推送到 origin/collab-ledger（${r.commit}）` : `已写入本地分支 collab-ledger（${r.commit}）；加 --push 才会推送到团队仓库`}；取回队友快照 ${r.received.length} 份`)
} else if (cmd === 'status') {
  const cfg = loadConfig(repo)
  const { snap } = takeSnapshot(repo, opts)
  if (has('--fetch')) git(repo, ['fetch', '-q', '--all'], { allowFail: true })
  const { open, handled } = splitHandled(analyze(repo, loadSnapshots(repo), { aliases: cfg.aliases || {} }), decisionsOf())
  console.log(statusText(open, snap.member, snap.host) + (handled.length ? `\n（另有 ${handled.length} 条已在看板上标过处理，不再计入）` : ''))
} else if (cmd === 'board') {
  if (has('--fetch')) git(repo, ['fetch', '-q', '--all'], { allowFail: true })
  const cfg = loadConfig(repo)
  const snaps = [...loadSnapshots(repo), ...(has('--history') ? branchSnapshots(repo, flag('--base', 'origin/main')) : [])]
  let board = analyze(repo, snaps, { aliases: cfg.aliases || {} })
  const decP = path.join(C, 'team-decisions.json')
  const decisions = fs.existsSync(decP) ? JSON.parse(fs.readFileSync(decP, 'utf8')) : {}
  let out = path.join(C, 'board.html')
  if (has('--anon')) { board = anonymize(board, autoAnonymizeMap(board, cfg.anonymize || {})); out = path.join(C, 'board.anon.html') }
  fs.writeFileSync(out, renderBoard(board, decisions))
  fs.writeFileSync(out.replace(/\.html$/, '.json'), JSON.stringify(board, null, 1))
  const { open, handled } = splitHandled(board, decisions)
  const c = open.findings.reduce((m, f) => ((m[f.severity] = (m[f.severity] || 0) + 1), m), {})
  console.log(`看板：${out}\n${board.members.length} 份工作（${board.members.filter((m) => !m.virtual).length} 份快照）；需要处理 ${c.high || 0}，请看 ${c.medium || 0}${handled.length ? `，已处理 ${handled.length}` : ''}`)
  for (const f of open.findings.filter((f) => f.severity === 'high').slice(0, 12)) console.log(` - ${f.title}`)
} else {
  console.log(fs.readFileSync(new URL(import.meta.url), 'utf8').split('\n').filter((l) => l.startsWith('//')).map((l) => l.slice(3)).join('\n'))
}
