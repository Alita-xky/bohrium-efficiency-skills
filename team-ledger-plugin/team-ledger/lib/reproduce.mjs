// Re-make a result from its birth certificate alone, on any machine: the code version from git, the
// uncommitted change and new scripts from the certificate itself, the same command and settings.
// Runs in a scratch copy outside the repository (git archive; the working copy is never touched),
// then compares every output file with the fingerprints in the certificate. The outcome is kept in
// .collab/repro/ and travels with this machine's snapshot, so the board can say "reproduced by X".
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { hasCommit } from './git.mjs'
import { loadConfig, whoami, sha } from './snapshot.mjs'
import { fileNumberChanges } from './numdiff.mjs'

export function reproduce(repo, certPath, opts = {}) {
  const st = JSON.parse(fs.readFileSync(certPath, 'utf8'))
  const cfg = loadConfig(repo)
  const me = whoami(repo, cfg, opts)
  const withPatch = !opts.noPatch
  const tag = `${st.id}${withPatch ? '' : '.nopatch'}`
  const rec = { schema: 'team-ledger/repro@1', run: st.id, of: `${st.member}@${st.host}`, by: me.member, host: me.host, time: new Date().toISOString(), cmd: st.cmd, code: st.code?.head, with_patch: withPatch }
  const save = () => { const d = path.join(repo, '.collab', 'repro'); fs.mkdirSync(d, { recursive: true }); fs.writeFileSync(path.join(d, `${tag}.json`), JSON.stringify(rec, null, 1)); return rec }
  const fail = (why) => { rec.status = 'failed'; rec.why = why; return save() }

  if (!st.code?.head || !hasCommit(repo, st.code.head)) return fail(`代码版本 ${String(st.code?.head).slice(0, 7)} 在这里查不到：先 git fetch，或请 ${st.member} 推送`)
  if (withPatch && st.code.dirty && !st.code.patch) return fail('这次实验用了未提交的代码，但出生证明里没有补丁（旧版 collab 生成），无法完整复现')
  const dir = opts.workdir || path.join(os.tmpdir(), 'collab-repro', tag)
  fs.rmSync(dir, { recursive: true, force: true })
  fs.mkdirSync(dir, { recursive: true })
  const ar = spawnSync('bash', ['-c', 'git -C "$1" archive "$2" | tar -x -C "$3"', '_', repo, st.code.head, dir], { encoding: 'utf8' })
  if (ar.status) return fail(`取出代码失败：${ar.stderr.slice(0, 200)}`)
  if (withPatch && st.code.patch) {
    const r = spawnSync('git', ['apply', '--whitespace=nowarn', '-'], { cwd: dir, input: st.code.patch, encoding: 'utf8', env: { ...process.env, GIT_CEILING_DIRECTORIES: path.dirname(dir) } })
    if (r.status) return fail(`未提交改动的补丁打不上：${r.stderr.slice(0, 200)}`)
  }
  if (withPatch) for (const [f, t] of Object.entries(st.code.untracked_files || {})) { fs.mkdirSync(path.dirname(path.join(dir, f)), { recursive: true }); fs.writeFileSync(path.join(dir, f), t) }
  // data folders are not in git: use this machine's copy, and say when an input differs from the original
  for (const r of cfg.data || []) if (fs.existsSync(path.join(repo, r)) && !fs.existsSync(path.join(dir, r))) fs.symlinkSync(path.join(repo, r), path.join(dir, r))
  rec.input_mismatch = (st.inputs || []).filter((i) => i.hash).filter((i) => { const f = path.join(dir, i.path); try { return sha(fs.readFileSync(f)) !== i.hash } catch { return true } }).map((i) => i.path)
  // the interpreter path of another machine usually does not exist here
  // the interpreter of the original machine is usually not here: an absolute path that does not
  // exist, or a path inside the repository (.venv/bin/python) that the scratch copy has no copy of
  const cmd = [...st.cmd]
  const runCwd = path.join(dir, st.cwd || '.')
  const given = path.isAbsolute(cmd[0]) ? cmd[0] : cmd[0].includes(path.sep) ? path.resolve(runCwd, cmd[0]) : null
  if (given && !fs.existsSync(given)) {
    const here = ['.venv/bin/python', 'venv/bin/python'].map((p) => path.join(repo, p)).find((p) => fs.existsSync(p))
    cmd[0] = /python/.test(path.basename(cmd[0])) ? (opts.python || here || 'python3') : path.basename(cmd[0])
    rec.interpreter = `${st.cmd[0]} → ${cmd[0]}`
  }
  if (opts.python) cmd[0] = opts.python
  const env = { ...process.env, COLLAB_REPRO_OF: st.id }
  for (const [k, v] of Object.entries(st.env || {})) env[k] = v.split('${REPO}').join(dir)
  // output folders are usually not in git: create them as the original run had them
  for (const o of st.outputs || []) fs.mkdirSync(path.dirname(path.join(dir, o.path)), { recursive: true })
  const t0 = Date.now()
  const run = spawnSync(cmd[0], cmd.slice(1), { cwd: runCwd, env, stdio: opts.quiet ? 'pipe' : 'inherit', encoding: 'utf8' })
  rec.seconds = Math.round((Date.now() - t0) / 100) / 10
  rec.exit = run.status
  if (run.status !== st.exit) return fail(`退出码 ${run.status}，原实验是 ${st.exit}${run.stderr ? `：${String(run.stderr).trim().split('\n').pop().slice(0, 200)}` : ''}`)
  // the original files, when they sit next to the certificate, give a number-by-number comparison
  const certDir = path.dirname(path.resolve(certPath))
  const original = (o) => {
    const cands = [certPath.replace(/\.provenance\.json$/, ''), path.join(certDir, path.relative(st.out_dir || '.', o.path)), path.join(repo, o.path)]
    return cands.find((c) => { try { return fs.statSync(c).isFile() && (!o.hash || sha(fs.readFileSync(c)) === o.hash) } catch { return false } })
  }
  rec.outputs = (st.outputs || []).map((o) => {
    const f = path.join(dir, o.path)
    if (!fs.existsSync(f)) return { path: o.path, same: false, missing: true }
    const same = o.hash ? sha(fs.readFileSync(f)) === o.hash : fs.statSync(f).size === o.bytes
    if (same) return { path: o.path, same }
    const orig = original(o)
    const d = orig ? fileNumberChanges(orig, f) : null
    return { path: o.path, same, values_differ: d?.value ?? null, examples: d?.examples?.slice(0, 3) }
  })
  rec.status = rec.outputs.length && rec.outputs.every((o) => o.same) ? 'reproduced' : 'differs'
  rec.workdir = opts.keep ? dir : undefined
  if (!opts.keep) fs.rmSync(dir, { recursive: true, force: true })
  return save()
}

export function reproText(rec) {
  if (rec.status === 'failed') return `无法复现 ${rec.run}：${rec.why}`
  const lines = rec.outputs.map((o) => `  ${o.same ? '一致' : o.missing ? '没有生成' : `不一致${o.values_differ != null ? `（${o.values_differ} 个数值不同${o.examples?.length ? `，例：${o.examples.map((e) => `${e.yours} → ${e.theirs}`).join('；')}` : ''}）` : ''}`}  ${o.path}`)
  return `${rec.status === 'reproduced' ? '复现一致' : '复现结果不同'}：${rec.of} 的实验 ${rec.run}（代码 ${String(rec.code).slice(0, 7)}${rec.with_patch ? '，含出生证明里的未提交改动' : '，不含未提交改动'}，${rec.seconds}s）\n${lines.join('\n')}${rec.interpreter ? `\n  解释器：${rec.interpreter}` : ''}${rec.input_mismatch?.length ? `\n  注意：这些输入文件和原实验不同：${rec.input_mismatch.join(', ')}` : ''}`
}
