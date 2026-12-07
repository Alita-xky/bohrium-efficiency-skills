// A work snapshot: what one person has on one machine right now — beyond what git can see.
// Small JSON, no code or data inside; can travel by git, a shared folder, or a chat message.
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import crypto from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { git, head, branch, upstream, aheadBehind } from './git.mjs'
import { parseUnifiedZero, changedUnits, definitionsOf } from './hunks.mjs'

export const sha = (s) => crypto.createHash('sha256').update(s).digest('hex').slice(0, 16)

export function loadConfig(repo) {
  const p = path.join(repo, '.collab', 'config.json')
  const def = { results: ['results', 'outputs', 'runs'], data: ['data', 'datasets', 'checkpoints'], keyPackages: [], member: null, host: null }
  return fs.existsSync(p) ? { ...def, ...JSON.parse(fs.readFileSync(p, 'utf8')) } : def
}

export function whoami(repo, cfg, opts = {}) {
  const member = opts.as || process.env.COLLAB_MEMBER || cfg.member || git(repo, ['config', 'user.name'], { allowFail: true }) || os.userInfo().username
  const host = opts.host || process.env.COLLAB_HOST || cfg.host || os.hostname().replace(/\.local$/, '')
  return { member, host }
}

// Signatures of Python/JS functions whose definition line changed, and calls made in changed code,
// so interface drift between people can be found without sharing the code itself.
export function interfaceFacts(diffText) {
  const defsOld = {}, defsNew = {}, calls = []
  let file = null
  for (const l of diffText.split('\n')) {
    if (l.startsWith('diff --git ')) { file = (l.match(/ b\/(.+)$/) || [])[1]; continue }
    if (!file || !/\.(py|m?js|ts)$/.test(file)) continue
    const m = l.match(/^([+-])\s*(?:async\s+)?(?:def|function)\s+([A-Za-z_]\w*)\s*\(([^)]*)\)/)
    if (m) {
      const params = m[3].split(',').map((p) => p.trim()).filter((p) => p && p !== 'self' && p !== 'cls')
      const sig = { file, name: m[2], params: params.map((p) => p.split(/[:=]/)[0].trim()), required: params.filter((p) => !p.includes('=') && !p.startsWith('*')).length }
      ;(m[1] === '-' ? defsOld : defsNew)[`${file}::${m[2]}`] = sig
      continue
    }
    if (l.startsWith('+') && !l.startsWith('+++')) {
      for (const c of l.matchAll(/(?<![\w.])([A-Za-z_]\w*)\s*\(([^()]*)\)/g)) {
        if (/^(if|for|while|print|len|range|str|int|float|dict|list|set|tuple|return|super|isinstance|open|zip|enumerate|max|min|sorted|getattr|setattr|hasattr)$/.test(c[1])) continue
        const args = c[2].trim() ? c[2].split(',').length : 0
        calls.push({ file, name: c[1], args, kw: (c[2].match(/\w+\s*=/g) || []).map((x) => x.replace(/\s*=$/, '')) })
      }
    }
  }
  const changed = Object.keys(defsNew).filter((k) => defsOld[k] && JSON.stringify(defsOld[k].params) !== JSON.stringify(defsNew[k].params)).map((k) => ({ ...defsNew[k], oldParams: defsOld[k].params, oldRequired: defsOld[k].required }))
  return { signatureChanges: changed, calls: calls.slice(0, 2000) }
}

function fileText(repo, rel) { try { return fs.readFileSync(path.join(repo, rel), 'utf8') } catch { return null } }

function pythonPackages(names, repo) {
  if (!names.length) return {}
  // prefer the project's own environment
  const py = ['.venv/bin/python', 'venv/bin/python', '.venv/Scripts/python.exe'].map((p) => path.join(repo, p)).find((p) => fs.existsSync(p)) || 'python3'
  try {
    const code = `import importlib.metadata as m, json\nout={}\nfor n in ${JSON.stringify(names)}:\n  try: out[n]=m.version(n)\n  except Exception: out[n]=None\nprint(json.dumps(out))`
    return JSON.parse(execFileSync(py, ['-c', code], { encoding: 'utf8', timeout: 20000 }))
  } catch { return {} }
}

export function findRuns(repo, cfg) {
  const runs = []
  const seen = new Set()
  // a run whose output files are all gone or were overwritten by a later run (content differs) is retired
  const alive = (r) => r.outputs.some((o) => { const f = path.join(repo, o.path); if (!fs.existsSync(f)) return false; if (!o.hash) return true; try { return sha(fs.readFileSync(f)) === o.hash } catch { return false } })
  const push = (p) => { try { const r = JSON.parse(fs.readFileSync(p, 'utf8')); if (!seen.has(r.id)) { seen.add(r.id); if (r.outputs?.length) r.outputs_present = alive(r); runs.push(r) } } catch { /* skip */ } }
  const runsDir = path.join(repo, '.collab', 'runs')
  if (fs.existsSync(runsDir)) for (const f of fs.readdirSync(runsDir)) if (f.endsWith('.json')) push(path.join(runsDir, f))
  const walk = (d, depth) => {
    if (depth > 4 || !fs.existsSync(d)) return
    for (const f of fs.readdirSync(d, { withFileTypes: true })) {
      if (f.name.endsWith('.provenance.json')) push(path.join(d, f.name))
      else if (f.isDirectory() && !f.name.startsWith('.') && f.name !== 'node_modules') walk(path.join(d, f.name), depth + 1)
    }
  }
  for (const r of cfg.results) walk(path.join(repo, r), 0)
  return runs
}

// Fingerprint of data folders (usually not in git): relative path, size, and a hash of the first
// 64 KB plus the size for files up to 50 MB. No data leaves the machine.
export function dataManifest(repo, roots, limit = 3000) {
  const out = {}
  for (const r of roots) {
    const base = path.join(repo, r)
    if (!fs.existsSync(base) || !fs.statSync(base).isDirectory()) continue
    const files = []
    let truncated = false
    const walk = (d) => {
      for (const f of fs.readdirSync(d, { withFileTypes: true })) {
        if (f.name.startsWith('.')) continue
        const p = path.join(d, f.name)
        if (f.isDirectory()) { walk(p); continue }
        if (files.length >= limit) { truncated = true; return }
        const st = fs.statSync(p)
        let fp = null
        if (st.size <= 50e6) { const fd = fs.openSync(p, 'r'); const buf = Buffer.alloc(Math.min(65536, st.size)); fs.readSync(fd, buf, 0, buf.length, 0); fs.closeSync(fd); fp = sha(Buffer.concat([buf, Buffer.from(String(st.size))])) }
        files.push({ path: path.relative(base, p), bytes: st.size, fp })
      }
    }
    walk(base)
    files.sort((a, b) => a.path.localeCompare(b.path))
    out[r] = { files, count: files.length, bytes: files.reduce((a, f) => a + f.bytes, 0), truncated, digest: sha(JSON.stringify(files.map((f) => [f.path, f.bytes, f.fp]))) }
  }
  return out
}

export function readClaims(repo, member) {
  const p = path.join(repo, '.collab', 'claims', `${member}.json`)
  return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : []
}

export function takeSnapshot(repo, opts = {}) {
  const cfg = loadConfig(repo)
  const { member, host } = whoami(repo, cfg, opts)
  const h = head(repo), br = branch(repo), up = upstream(repo)
  const fetchHead = path.join(repo, '.git', 'FETCH_HEAD')
  // uncommitted (tracked) changes, at function level
  const dirtyDiff = git(repo, ['diff', '-U0', 'HEAD'], { allowFail: true }) || ''
  const parsed = parseUnifiedZero(dirtyDiff)
  const newText = {}, oldText = {}
  for (const f of Object.keys(parsed)) { newText[f] = fileText(repo, f); oldText[f] = git(repo, ['show', `HEAD:${f}`], { allowFail: true }) }
  const dirty = changedUnits(parsed, newText, oldText)
  const untracked = (git(repo, ['ls-files', '--others', '--exclude-standard'], { allowFail: true }) || '').split('\n').filter(Boolean)
    .filter((f) => !f.startsWith('.collab/') && !cfg.results.some((r) => f === r || f.startsWith(r.replace(/\/$/, '') + '/'))).slice(0, 300)
    .map((f) => { const st = fs.statSync(path.join(repo, f)); const code = st.size < 2e5 && /\.(py|m?js|ts|tex|md|R|jl|sh)$/.test(f); return { file: f, bytes: st.size, hash: st.size < 2e6 ? sha(fs.readFileSync(path.join(repo, f))) : null, defs: code ? definitionsOf(f, fs.readFileSync(path.join(repo, f), 'utf8')).map((d) => d.name) : [] } })
  // committed but not pushed
  let unpushed = [], unpushedUnits = [], ab = null
  if (up) {
    ab = aheadBehind(repo, 'HEAD', up)
    if (ab?.ahead) {
      const d = git(repo, ['diff', '-U0', `${up}...HEAD`], { allowFail: true }) || ''
      const p2 = parseUnifiedZero(d)
      const nt = {}, ot = {}
      for (const f of Object.keys(p2)) { nt[f] = git(repo, ['show', `HEAD:${f}`], { allowFail: true }); ot[f] = git(repo, ['show', `${up}:${f}`], { allowFail: true }) }
      unpushedUnits = changedUnits(p2, nt, ot)
      unpushed = (git(repo, ['log', '--format=%H%x1f%s', `${up}..HEAD`], { allowFail: true }) || '').split('\n').filter(Boolean).map((l) => { const [s, subj] = l.split('\x1f'); return { sha: s, subject: subj } })
    }
  }
  const unpushedDiff = up && ab?.ahead ? (git(repo, ['diff', `${up}...HEAD`], { allowFail: true }) || '') : ''
  const iface = interfaceFacts(git(repo, ['diff', 'HEAD'], { allowFail: true }) + '\n' + unpushedDiff)
  // signatures this person changed in their own recent commits (pushed or not): they are the one
  // who should hear that other code still calls the old way
  const author = git(repo, ['config', 'user.name'], { allowFail: true })
  if (author) {
    const mine = (git(repo, ['log', `--author=${author}`, '--since=30.days', '--format=%H', '-n', '40', 'HEAD'], { allowFail: true }) || '').split('\n').filter(Boolean)
    for (const c of mine) {
      for (const sig of interfaceFacts(git(repo, ['show', '--format=', c], { allowFail: true }) || '').signatureChanges) {
        if (!iface.signatureChanges.some((z) => z.file === sig.file && z.name === sig.name)) iface.signatureChanges.push({ ...sig, commit: c.slice(0, 7) })
      }
    }
  }
  const req = fs.existsSync(path.join(repo, 'requirements.txt')) ? fs.readFileSync(path.join(repo, 'requirements.txt'), 'utf8').split('\n').map((l) => l.split(/[<>=!~;\[ ]/)[0].trim()).filter((x) => x && !x.startsWith('#') && !x.startsWith('-')) : []
  const snap = {
    schema: 'team-ledger/snapshot@1', member, host, gitName: author || null, time: new Date().toISOString(),
    repo: { remote: (git(repo, ['remote', 'get-url', 'origin'], { allowFail: true }) || '').replace(/\/\/[^@/]+@/, '//'), branch: br, head: h, upstream: up, ahead: ab?.ahead ?? null, behind: ab?.behind ?? null, lastFetch: fs.existsSync(fetchHead) ? fs.statSync(fetchHead).mtime.toISOString() : null },
    dirty, untracked, unpushed, unpushedUnits,
    interface: iface,
    claims: readClaims(repo, member),
    // code travels in the certificates, not in snapshots: keep only the fact that it is there
    runs: findRuns(repo, cfg).map((r) => ({ ...r, patch: undefined, code: r.code && { ...r.code, patch: undefined, untracked_files: undefined, patch_embedded: !!r.code.patch } })),
    repros: (() => { const d = path.join(repo, '.collab', 'repro'); try { return fs.readdirSync(d).filter((f) => f.endsWith('.json')).map((f) => { const r = JSON.parse(fs.readFileSync(path.join(d, f), 'utf8')); return { run: r.run, of: r.of, by: r.by, host: r.host, time: r.time, with_patch: r.with_patch, status: r.status, outputs: r.outputs } }) } catch { return [] } })(),
    data: dataManifest(repo, cfg.data || []),
    env: { python: (() => { const py = ['.venv/bin/python', 'venv/bin/python'].map((p) => path.join(repo, p)).find((p) => fs.existsSync(p)) || 'python3'; try { return execFileSync(py, ['--version'], { encoding: 'utf8' }).trim() } catch { return null } })(), node: process.version, packages: pythonPackages([...new Set([...req, ...cfg.keyPackages])].slice(0, 40), repo) },
  }
  const dir = path.join(repo, '.collab', 'snapshots')
  fs.mkdirSync(dir, { recursive: true })
  const file = path.join(dir, `${member}@${host}.json`.replace(/[^\p{L}\p{N}_@.\-]/gu, '_'))
  fs.writeFileSync(file, JSON.stringify(snap, null, 1))
  return { file, snap }
}

// keep .collab/ out of the team's git status without editing tracked files
export function ensureExcluded(repo) {
  const ex = path.join(repo, '.git', 'info', 'exclude')
  try {
    const cur = fs.existsSync(ex) ? fs.readFileSync(ex, 'utf8') : ''
    if (!cur.split('\n').includes('.collab/')) fs.appendFileSync(ex, `${cur.endsWith('\n') || !cur ? '' : '\n'}.collab/\n`)
  } catch { /* not a normal repo layout */ }
}
