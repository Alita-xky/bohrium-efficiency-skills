// Exchange snapshots between machines that share no server:
//   git    - a side branch `collab-ledger` written with plumbing (no checkout, working tree untouched)
//   folder - any shared folder (network drive, synced cloud folder, USB stick)
//   file   - send the snapshot JSON by chat/mail; the receiver imports it
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { execFileSync } from 'node:child_process'
import { git } from './git.mjs'

export function publishToBranch(repo, files, branch = 'collab-ledger', message = 'collab snapshot') {
  const idx = path.join(os.tmpdir(), `collab-index-${process.pid}-${Date.now()}`)
  const env = { ...process.env, GIT_INDEX_FILE: idx }
  const run = (a, input) => execFileSync('git', ['-C', repo, ...a], { env, encoding: 'utf8', input }).trim()
  const parent = git(repo, ['rev-parse', '--verify', '-q', `refs/remotes/origin/${branch}`], { allowFail: true }) || git(repo, ['rev-parse', '--verify', '-q', `refs/heads/${branch}`], { allowFail: true })
  run(parent ? ['read-tree', parent] : ['read-tree', '--empty'])
  for (const [p, content] of Object.entries(files)) {
    const blob = run(['hash-object', '-w', '--stdin'], content)
    run(['update-index', '--add', '--cacheinfo', `100644,${blob},${p}`])
  }
  const tree = run(['write-tree'])
  const commit = run(['commit-tree', tree, ...(parent ? ['-p', parent] : []), '-m', message])
  run(['update-ref', `refs/heads/${branch}`, commit])
  fs.rmSync(idx, { force: true })
  return commit
}

export function importSnapshot(repo, file) {
  const s = JSON.parse(fs.readFileSync(file, 'utf8'))
  if (s.schema !== 'team-ledger/snapshot@1') throw new Error('不是工作快照文件')
  const dest = path.join(repo, '.collab', 'snapshots', `${s.member}@${s.host}.json`.replace(/[^\p{L}\p{N}_@.\-]/gu, '_'))
  fs.mkdirSync(path.dirname(dest), { recursive: true })
  fs.copyFileSync(file, dest)
  return { member: s.member, host: s.host, time: s.time, dest }
}

export function syncSnapshots(repo, ownFile, { via = 'git', folder, push = false } = {}) {
  const snapDir = path.join(repo, '.collab', 'snapshots')
  const base = path.basename(ownFile)
  if (via === 'folder') {
    fs.mkdirSync(folder, { recursive: true })
    fs.copyFileSync(ownFile, path.join(folder, base))
    const got = []
    for (const f of fs.readdirSync(folder)) if (f.endsWith('.json') && f !== base) { fs.copyFileSync(path.join(folder, f), path.join(snapDir, f)); got.push(f) }
    return { via, shared: path.join(folder, base), received: got }
  }
  git(repo, ['fetch', '-q', 'origin', 'collab-ledger:refs/remotes/origin/collab-ledger'], { allowFail: true })
  const s = JSON.parse(fs.readFileSync(ownFile, 'utf8'))
  const commit = publishToBranch(repo, { [`snapshots/${base}`]: fs.readFileSync(ownFile, 'utf8') }, 'collab-ledger', `snapshot ${s.member}@${s.host}`)
  let pushed = false
  if (push) { git(repo, ['push', '-q', 'origin', 'collab-ledger']); pushed = true }
  const ref = git(repo, ['rev-parse', '--verify', '-q', 'refs/remotes/origin/collab-ledger'], { allowFail: true }) ? 'origin/collab-ledger' : 'collab-ledger'
  const list = (git(repo, ['ls-tree', '-r', '--name-only', ref, 'snapshots/'], { allowFail: true }) || '').split('\n').filter((x) => x.endsWith('.json'))
  const got = []
  for (const p of list) { if (path.basename(p) === base) continue; const txt = git(repo, ['show', `${ref}:${p}`], { allowFail: true }); if (txt) { fs.writeFileSync(path.join(snapDir, path.basename(p)), txt); got.push(path.basename(p)) } }
  return { via, commit: commit.slice(0, 7), pushed, received: got }
}
