// Small git helpers (read-only unless a function says otherwise).
import { execFileSync } from 'node:child_process'

export function git(repo, args, { allowFail = false, input } = {}) {
  try {
    return execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, input, stdio: ['pipe', 'pipe', 'pipe'] }).trimEnd()
  } catch (e) {
    if (allowFail) return null
    throw new Error(`git ${args.join(' ')}: ${String(e.stderr || e.message).slice(0, 300)}`)
  }
}

export const root = (dir) => git(dir, ['rev-parse', '--show-toplevel'])
export const head = (repo) => git(repo, ['rev-parse', 'HEAD'], { allowFail: true })
export const branch = (repo) => git(repo, ['rev-parse', '--abbrev-ref', 'HEAD'], { allowFail: true })
export const upstream = (repo) => git(repo, ['rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}'], { allowFail: true })
export const hasCommit = (repo, sha) => !!sha && git(repo, ['cat-file', '-e', `${sha}^{commit}`], { allowFail: true }) !== null
export const showFile = (repo, rev, path) => git(repo, ['show', `${rev}:${path}`], { allowFail: true })

export function aheadBehind(repo, a, b) {
  const out = git(repo, ['rev-list', '--left-right', '--count', `${a}...${b}`], { allowFail: true })
  if (!out) return null
  const [ahead, behind] = out.split(/\s+/).map(Number)
  return { ahead, behind }
}

// commits in b that a does not have: [{sha, author, date, subject, files}]
export function missingCommits(repo, a, b, limit = 50) {
  const out = git(repo, ['log', '--format=%H%x1f%an%x1f%ad%x1f%s', '--date=iso-strict', '--name-only', `${a}..${b}`, `-n`, String(limit)], { allowFail: true })
  if (!out) return []
  const commits = []
  for (const block of out.split('\n\n')) {
    const lines = block.split('\n').filter(Boolean)
    const headLine = lines.find((l) => l.includes('\x1f'))
    if (!headLine) { if (commits.length) commits[commits.length - 1].files.push(...lines); continue }
    const [sha, author, date, subject] = headLine.split('\x1f')
    commits.push({ sha, author, date, subject, files: lines.filter((l) => !l.includes('\x1f')) })
  }
  return commits
}

export function remoteBranches(repo) {
  const out = git(repo, ['for-each-ref', '--format=%(refname:short)%1f%(objectname)%1f%(committerdate:iso-strict)%1f%(authorname)', 'refs/remotes'], { allowFail: true }) || ''
  return out.split('\n').filter(Boolean).map((l) => { const [name, sha, date, author] = l.split('\x1f'); return { name, sha, date, author } }).filter((b) => b.sha && b.name.includes('/') && !b.name.endsWith('/HEAD'))
}

export const mergeBase = (repo, a, b) => git(repo, ['merge-base', a, b], { allowFail: true })

// Predict merge conflicts without touching the working tree (git >= 2.38).
// `git merge-tree --write-tree` (the merge preview everything in "pieces that will not fit" is
// built on) arrived in git 2.38. On an older git it fails with a usage message, so check once and
// let the board say the check was skipped instead of silently reporting nothing.
let mergeTreeOk = null
export function mergeTreeSupport(repo) {
  if (mergeTreeOk === null) {
    const empty = git(repo, ['hash-object', '-t', 'tree', '/dev/null'], { allowFail: true })
    const probe = git(repo, ['merge-tree', '--write-tree', '--name-only', '--no-messages', 'HEAD', 'HEAD'], { allowFail: true })
    mergeTreeOk = probe !== null || !/unknown rev|usage:/.test(String(empty))
    if (probe === null) {
      try { execFileSync('git', ['-C', repo, 'merge-tree', '--write-tree', '--name-only', '--no-messages', 'HEAD', 'HEAD'], { encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] }); mergeTreeOk = true } catch (e) { mergeTreeOk = !/usage: git merge-tree|unknown rev/.test(String(e.stderr || '')) }
    }
  }
  return mergeTreeOk
}
export const gitVersion = (repo) => (git(repo, ['--version'], { allowFail: true }) || '').replace('git version ', '')

// null = could not be checked on this git; [] = merges cleanly; [files] = these files conflict
export function mergeTreeConflicts(repo, a, b) {
  if (!mergeTreeSupport(repo)) return null
  const out = git(repo, ['merge-tree', '--write-tree', '--name-only', '--no-messages', a, b], { allowFail: true })
  if (out === null) {
    // exit code 1 = conflicts; execFileSync throws, so rerun capturing stdout
    try { execFileSync('git', ['-C', repo, 'merge-tree', '--write-tree', '--name-only', '--no-messages', a, b], { encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] }); return [] } catch (e) {
      const lines = String(e.stdout || '').split('\n').filter(Boolean)
      return lines.slice(1) // first line is the tree id
    }
  }
  return []
}
