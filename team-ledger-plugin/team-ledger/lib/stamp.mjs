// Run an experiment through `collab run -- <command>` and leave a birth certificate
// (.provenance.json) in its output folder: who, where, which code (and any uncommitted
// change, saved as a patch), arguments, input files, environment, time, exit code.
// The certificate travels with the results when they are copied to another machine.
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { git, head, branch } from './git.mjs'
import { loadConfig, whoami, sha } from './snapshot.mjs'

const ENV_KEEP = /^(PYTHONPATH|PYTHONHASHSEED|CUDA_VISIBLE_DEVICES|OMP_NUM_THREADS|MKL_NUM_THREADS|CUBLAS_WORKSPACE_CONFIG|HF_HUB_OFFLINE|TRANSFORMERS_OFFLINE|TOKENIZERS_PARALLELISM)$/
const OUT_FLAGS = /^--?(out|output|outdir|out_dir|output_dir|save_dir|save-dir|log_dir|logdir|exp_dir|o|csv|json|jsonl|log|out_file|output_file|save|save_path|results)$/

function fileFingerprint(p) {
  const st = fs.statSync(p)
  if (st.isDirectory()) return { path: p, dir: true }
  if (st.size <= 50e6) return { path: p, bytes: st.size, hash: sha(fs.readFileSync(p)) }
  return { path: p, bytes: st.size, mtime: st.mtime.toISOString() }
}

export function outputDirFromArgs(args) {
  for (let i = 0; i < args.length; i++) {
    const [flag, val] = args[i].includes('=') ? args[i].split(/=(.*)/s) : [args[i], args[i + 1]]
    if (OUT_FLAGS.test(flag) && val) return val
  }
  return process.env.COLLAB_OUT || null
}

// arguments as {flag: value} without output paths, to say exactly which settings two runs differ in
export function argSettings(cmd) {
  const out = {}
  const a = cmd.slice(2)
  for (let i = 0; i < a.length; i++) {
    const [f, v] = a[i].includes('=') && a[i].startsWith('-') ? a[i].split(/=(.*)/s) : [a[i], a[i + 1] && !a[i + 1].startsWith('-') ? a[i + 1] : '']
    if (!f.startsWith('-')) { out[`#${i}`] = f; continue }
    if (!a[i].includes('=') && v) i++
    if (!OUT_FLAGS.test(f)) out[f] = v
  }
  return out
}

// normalized identity of an experiment: script + arguments without output paths, so the same
// experiment run twice (anywhere) gets the same key
export function experimentKey(cmd, inputs) {
  const args = []
  for (let i = 0; i < cmd.length; i++) {
    const a = cmd[i]
    const flag = a.split('=')[0]
    if (OUT_FLAGS.test(flag)) { if (!a.includes('=')) i++; continue }
    args.push(a)
  }
  // the experiment is the command and its arguments; code differences are reported separately
  return sha(JSON.stringify({ args }))
}

export function runStamped(repo, cmd, opts = {}) {
  const cfg = loadConfig(repo)
  const { member, host } = whoami(repo, cfg, opts)
  const started = new Date()
  const id = `${started.toISOString().replace(/[-:T]/g, '').slice(0, 14)}-${member}-${crypto.randomBytes(2).toString('hex')}`.replace(/[^\p{L}\p{N}_\-]/gu, '_')
  // git() trims output; a patch needs its final newline or git apply calls it corrupt
  const patch = (git(repo, ['diff', '--binary', 'HEAD'], { allowFail: true }) || '').replace(/\n?$/, (m) => (m || '\n')).replace(/^\n$/, '')
  const untracked = (git(repo, ['ls-files', '--others', '--exclude-standard'], { allowFail: true }) || '').split('\n').filter((f) => f && !f.startsWith('.collab/'))
  const runsDir = path.join(repo, '.collab', 'runs')
  fs.mkdirSync(runsDir, { recursive: true })
  if (patch) fs.writeFileSync(path.join(runsDir, `${id}.patch`), patch)
  const inputs = cmd.slice(1).filter((a) => !a.startsWith('-')).map((a) => path.resolve(opts.cwd || repo, a)).filter((p) => fs.existsSync(p) && !path.relative(repo, p).startsWith('..')).map(fileFingerprint).map((f) => ({ ...f, path: path.relative(repo, f.path) }))
  const outDir = outputDirFromArgs(cmd)
  const stamp = {
    schema: 'team-ledger/run@1', id, member, host,
    cmd, cwd: path.relative(repo, path.resolve(opts.cwd || repo)) || '.',
    code: { head: head(repo), branch: branch(repo), dirty: !!patch, patch_hash: patch ? sha(patch) : null, patch_file: patch ? `.collab/runs/${id}.patch` : null, dirty_files: patch ? (git(repo, ['diff', '--name-only', 'HEAD'], { allowFail: true }) || '').split('\n').filter(Boolean) : [], untracked_scripts: untracked.filter((f) => /\.(py|sh|js|mjs|ipynb|yaml|yml|json)$/.test(f)).slice(0, 50) },
    // settings that change what a run does but are not in its arguments
    env: Object.fromEntries(Object.entries(process.env).filter(([k]) => ENV_KEEP.test(k)).map(([k, v]) => [k, v.split(repo).join('${REPO}')])),
    inputs, key: experimentKey(cmd, inputs), out_dir: outDir,
    started: started.toISOString(),
  }
  // the certificate carries the uncommitted change and new scripts themselves, so the result can be
  // re-made from the certificate alone even after this machine is gone (collab reproduce)
  if (patch && patch.length <= 512 * 1024) stamp.code.patch = patch
  const extra = {}
  // only the script being run and the new files it could reach: a certificate should not carry
  // every unrelated draft lying around the working copy
  const main = (cmd[1] || '').replace(/^\.\//, '')
  let mainText = ''
  try { mainText = fs.readFileSync(path.join(repo, main), 'utf8') } catch {}
  const named = new Set(cmd.map((a) => a.replace(/^\.\//, '')))
  const used = (f) => {
    if (f === main || named.has(f)) return true
    const mod = path.basename(f).replace(/\.[^.]+$/, '')
    return !!mainText && new RegExp(`(^|[^\\w.])(import|from|require\\s*\\(|source\\s)[^\\n]*\\b${mod}\\b`, 'm').test(mainText)
  }
  for (const f of stamp.code.untracked_scripts.filter(used)) { try { const t = fs.readFileSync(path.join(repo, f), 'utf8'); if (t.length <= 100 * 1024 && Object.keys(extra).length < 20) extra[f] = t } catch {} }
  if (Object.keys(extra).length) stamp.code.untracked_files = extra
  const res = spawnSync(cmd[0], cmd.slice(1), { cwd: opts.cwd || repo, stdio: opts.quiet ? 'pipe' : 'inherit', env: { ...process.env, COLLAB_RUN_ID: id } })
  stamp.ended = new Date().toISOString()
  stamp.seconds = Math.round((Date.now() - started) / 100) / 10
  stamp.exit = res.status ?? (res.error ? -1 : null)
  if (res.error) stamp.error = String(res.error.message).slice(0, 200)
  if (outDir && fs.existsSync(path.resolve(opts.cwd || repo, outDir))) {
    const od = path.resolve(opts.cwd || repo, outDir)
    const files = []
    const isFile = fs.statSync(od).isFile()
    const walk = (d) => { for (const f of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, f.name); if (f.isDirectory()) walk(p); else if (!f.name.endsWith('.provenance.json') && files.length < 500) files.push(fileFingerprint(p)) } }
    if (isFile) files.push(fileFingerprint(od)); else walk(od)
    stamp.outputs = files.map((f) => ({ ...f, path: path.relative(repo, f.path) }))
    // a folder gets .provenance.json inside it; a single output file gets <file>.provenance.json beside it
    const certPath = isFile ? `${od}.provenance.json` : path.join(od, '.provenance.json')
    stamp.cert = path.relative(repo, certPath) // relative: no local folder names in a file that travels
    fs.writeFileSync(certPath, JSON.stringify(stamp, null, 1))
  }
  fs.writeFileSync(path.join(runsDir, `${id}.json`), JSON.stringify(stamp, null, 1))
  return stamp
}
