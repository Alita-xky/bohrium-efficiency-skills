// DeepSeek Harness plugin: "协作台账 / Team Ledger" for shared research work across machines.
// Tools: init, claim, snapshot, sync, import, board, show. Experiments are run with
// `node <plugin>/bin/collab.mjs run -- <command>` from the shell so long jobs stay in the terminal.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import crypto from 'node:crypto'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { root } from '../lib/git.mjs'
import { takeSnapshot, ensureExcluded, loadConfig, whoami } from '../lib/snapshot.mjs'
import { analyze, loadSnapshots, branchSnapshots, statusText } from '../lib/board.mjs'
import { renderBoard, anonymize, autoAnonymizeMap, GROUPS } from '../lib/render.mjs'
import { syncSnapshots, importSnapshot } from '../lib/sync.mjs'
import { reproduce, reproText } from '../lib/reproduce.mjs'

export const name = 'team-ledger'
export const inject = ['tools']

const HERE = path.dirname(fileURLToPath(import.meta.url))
const SKILL_DIR = path.join(HERE, '..', 'skill', 'team-ledger')
const CLI = path.join(HERE, '..', 'bin', 'collab.mjs')
const out = { schema: { type: 'string' }, render: (_a, v) => [{ type: 'text', text: v }] }

function traced(def) {
  const run = def.execute
  return { ...def, async execute(args, exec) {
    const t0 = Date.now()
    let result, error
    try { result = await run(args, exec); return result } catch (e) { error = e; throw e } finally {
      try {
        const repo = args.repo ? root(args.repo) : null
        const rec = { ts: new Date().toISOString(), tool: def.name, args, ms: Date.now() - t0, ok: !error, result: error ? String(error.message) : String(result).slice(0, 20000) }
        for (const t of [repo && path.join(repo, '.collab', 'tool_calls.jsonl'), process.env.TEAM_LEDGER_TRACE].filter(Boolean)) { fs.mkdirSync(path.dirname(t), { recursive: true }); fs.appendFileSync(t, JSON.stringify(rec) + '\n') }
      } catch { /* tracing never breaks a tool */ }
    }
  } }
}

const repoParam = { type: 'string', required: true, description: 'Absolute path inside the shared git repository on this machine' }

function boardSummary(board, file) {
  const groups = GROUPS.map(([, name, keys]) => { const f = board.findings.filter((x) => keys.includes(x.type)); return `${name} ${f.length}（需要处理 ${f.filter((x) => x.severity === 'high').length}）` }).join('；')
  const todo = {}
  for (const f of board.findings) if (f.severity !== 'info') (todo[f.who[0].split('@')[0]] ||= []).push(f)
  return `看板：${file}\n成员与机器：${board.members.map((m) => `${m.member}@${m.host}${m.virtual ? '（分支回溯）' : m.behind ? `（落后 ${m.behind}）` : ''}`).join('，')}\n${groups}\n\n需要处理：\n${board.findings.filter((f) => f.severity === 'high').slice(0, 15).map((f) => `- [${f.id}] ${f.title}\n  建议：${f.action}`).join('\n') || '（无）'}\n\n每人待办：\n${Object.entries(todo).map(([m, fs]) => `- ${m}：${fs.slice(0, 3).map((f) => f.action).join('；')}`).join('\n')}`
}

export function apply(ctx) {
  ctx.tools.register(defineTool(traced({
    name: 'team_init',
    description: 'Set up the team ledger in a shared git repository on this machine: who you are (member name), a label for this machine, and where experiment results are written. Keeps .collab/ out of the team repo (local exclude).',
    parameters: { repo: repoParam, member: { type: 'string', description: 'Your name as teammates know it (default: git user.name)' }, host: { type: 'string', description: 'Short label for this machine, e.g. laptop, npu-server' }, results: { type: 'string', description: 'Comma-separated result folders (default results,outputs,runs)' } },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const cfg = loadConfig(repo)
      if (a.member) cfg.member = a.member
      if (a.host) cfg.host = a.host
      if (a.results) cfg.results = a.results.split(',').map((s) => s.trim())
      fs.mkdirSync(path.join(repo, '.collab'), { recursive: true })
      fs.writeFileSync(path.join(repo, '.collab', 'config.json'), JSON.stringify(cfg, null, 2))
      ensureExcluded(repo)
      const w = whoami(repo, cfg, {})
      return `已设置：${repo}，成员 ${w.member}，机器 ${w.host}。实验用 \`node ${CLI} run -- <原命令>\` 运行即可自动盖章。`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_claim',
    description: 'Declare (or finish) a task before starting it: the goal and the files/folders it will touch. Other members see it in their board, and overlaps with their claims or ongoing edits are flagged.',
    parameters: { repo: repoParam, goal: { type: 'string', description: 'What you will do, one line' }, files: { type: 'string', description: 'Comma-separated files or globs you expect to change, e.g. paper/results.tex,scripts/s3_*.py' }, outputs: { type: 'string', description: 'Comma-separated outputs you will produce' }, done: { type: 'string', description: 'Id of a claim to mark finished instead of adding one' } },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const { member } = whoami(repo, loadConfig(repo), {})
      const p = path.join(repo, '.collab', 'claims', `${member}.json`)
      fs.mkdirSync(path.dirname(p), { recursive: true })
      const list = fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : []
      if (a.done) { const c = list.find((x) => x.id === a.done); if (c) { c.status = 'done'; c.done = new Date().toISOString() } }
      else if (a.goal) list.push({ id: crypto.randomBytes(3).toString('hex'), goal: a.goal, files: (a.files || '').split(',').map((s) => s.trim()).filter(Boolean), outputs: (a.outputs || '').split(',').map((s) => s.trim()).filter(Boolean), status: 'active', since: new Date().toISOString() })
      fs.writeFileSync(p, JSON.stringify(list, null, 1))
      takeSnapshot(repo, {})
      return `${member} 进行中的任务：\n${list.filter((c) => c.status === 'active').map((c) => `[${c.id}] ${c.goal}  ${c.files.join(', ')}`).join('\n') || '（无）'}\n（已更新本机快照；用 team_sync 让队友看到）`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_snapshot',
    description: 'Record what this machine has right now beyond git: branch/version and how far behind or ahead, uncommitted edits at function level, unpushed commits, new files not in git, stamped experiments, open claims, key package versions. Small JSON, no code or data.',
    parameters: { repo: repoParam },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const { file, snap } = takeSnapshot(repo, {})
      return `快照：${file}\n分支 ${snap.repo.branch} @ ${snap.repo.head?.slice(0, 7)}（落后 ${snap.repo.behind ?? '?'}，领先 ${snap.repo.ahead ?? '?'}，上次拉取 ${snap.repo.lastFetch || '未知'}）\n未提交：${snap.dirty.map((u) => `${u.file}${u.units.length ? ` :: ${u.units.join(', ')}` : ''}`).join('；') || '无'}\n未推送提交 ${snap.unpushed.length} 次；未入库新文件 ${snap.untracked.length} 个；盖章实验 ${snap.runs.length} 个；进行中任务 ${snap.claims.filter((c) => c.status !== 'done').length} 个`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_sync',
    description: 'Exchange snapshots with teammates on other machines. via=git writes to the side branch collab-ledger (push only when push=true, ask the user first); via=folder uses a shared folder. Always refreshes this machine\'s snapshot first.',
    parameters: { repo: repoParam, via: { type: 'string', description: 'git (default) or folder' }, folder: { type: 'string', description: 'Shared folder path when via=folder' }, push: { type: 'boolean', description: 'Push the collab-ledger branch to origin (default false; confirm with the user)' } },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const { file } = takeSnapshot(repo, {})
      const r = syncSnapshots(repo, file, { via: a.via || (a.folder ? 'folder' : 'git'), folder: a.folder, push: !!a.push })
      return r.via === 'folder' ? `已放入共享文件夹 ${r.shared}；取回队友快照 ${r.received.length} 份：${r.received.join(', ')}` : `${r.pushed ? `已推送 origin/collab-ledger（${r.commit}）` : `已写入本地分支 collab-ledger（${r.commit}），未推送`}；取回队友快照 ${r.received.length} 份：${r.received.join(', ') || '无'}`
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_import',
    description: 'Import a teammate\'s snapshot JSON that arrived by chat or mail (for machines with no shared server or repo access).',
    parameters: { repo: repoParam, file: { type: 'string', required: true, description: 'Absolute path of the received snapshot .json' } },
    output: out,
    async execute(a) { const r = importSnapshot(root(a.repo), a.file); return `已导入 ${r.member}@${r.host}（${r.time}）的快照` },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_reproduce',
    description: 'Re-make a result from its birth certificate (<result>.provenance.json) alone, e.g. after the machine that made it is gone: takes the code version from git and the uncommitted change and new scripts from the certificate, runs the same command in a scratch copy outside the repository, and compares every output with the original fingerprints. With noPatch, shows what the result would be without the uncommitted change. The outcome is shared with the team through the next snapshot.',
    parameters: { repo: repoParam, certificate: { type: 'string', required: true, description: 'Path of the .provenance.json next to the result' }, noPatch: { type: 'boolean', description: 'Leave out the uncommitted change recorded in the certificate' }, python: { type: 'string', description: 'Interpreter to use when the original path does not exist here' } },
    output: out,
    async execute(a) { const r = reproduce(root(a.repo), path.resolve(a.certificate), { noPatch: !!a.noPatch, python: a.python, quiet: true }); return reproText(r) },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_board',
    description: 'Merge all snapshots (and optionally every remote branch as a past line of work) and report: duplicated work, parallel edits incl. uncommitted ones and predicted merge conflicts, versions out of step incl. result/paper numbers that differ from a teammate\'s version, copies of results that their maker has since re-made, and pieces that will not fit (lines of work that git merges cleanly but break once merged because one side renamed a function/label/bib key/figure, changed function signatures still called the old way, documents stating the same setting differently, package versions). Writes .collab/board.html.',
    parameters: { repo: repoParam, history: { type: 'boolean', description: 'Also treat every remote branch as a line of work (retrospective view)' }, anon: { type: 'boolean', description: 'Replace people and machine names with neutral labels (for sharing outside the team)' }, fetch: { type: 'boolean', description: 'git fetch --all first (read-only for the working tree)' } },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const cfg = loadConfig(repo)
      if (a.fetch) { const { git } = await import('../lib/git.mjs'); git(repo, ['fetch', '-q', '--all'], { allowFail: true }) }
      const snaps = [...loadSnapshots(repo), ...(a.history ? branchSnapshots(repo, cfg.base || 'origin/main') : [])]
      let board = analyze(repo, snaps, { aliases: cfg.aliases || {} })
      const decP = path.join(repo, '.collab', 'team-decisions.json')
      const decisions = fs.existsSync(decP) ? JSON.parse(fs.readFileSync(decP, 'utf8')) : {}
      let file = path.join(repo, '.collab', 'board.html')
      if (a.anon) { board = anonymize(board, autoAnonymizeMap(board, cfg.anonymize || {})); file = path.join(repo, '.collab', 'board.anon.html') }
      fs.writeFileSync(file, renderBoard(board, decisions))
      fs.writeFileSync(file.replace(/\.html$/, '.json'), JSON.stringify(board, null, 1))
      return boardSummary(board, file)
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_status',
    description: 'Short to-do list for the current user only: refreshes this machine\'s snapshot, compares with the teammates\' snapshots already here, and lists the problems that involve the user with the suggested action. No files written besides the snapshot.',
    parameters: { repo: repoParam },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const cfg = loadConfig(repo)
      const { snap } = takeSnapshot(repo, {})
      return statusText(analyze(repo, loadSnapshots(repo), { aliases: cfg.aliases || {} }), snap.member, snap.host)
    },
  })))

  ctx.tools.register(defineTool(traced({
    name: 'team_show',
    description: 'Show the full evidence of board findings (by id, type, or a word), to explain a problem to the user or plan the fix.',
    parameters: { repo: repoParam, filter: { type: 'string', description: 'Finding id (e.g. parallel:3), type (merge_conflict, result_drift, ...), or a word' } },
    output: out,
    async execute(a) {
      const repo = root(a.repo)
      const p = fs.existsSync(path.join(repo, '.collab', 'board.json')) ? path.join(repo, '.collab', 'board.json') : path.join(repo, '.collab', 'board.anon.json')
      if (!fs.existsSync(p)) return '还没有看板：先运行 team_board'
      const B = JSON.parse(fs.readFileSync(p, 'utf8'))
      const f = a.filter ? B.findings.filter((x) => x.id === a.filter || x.type === a.filter || JSON.stringify(x).toLowerCase().includes(a.filter.toLowerCase())) : B.findings
      return JSON.stringify(f.slice(0, 12), null, 1).slice(0, 14000)
    },
  })))

  const skills = ctx.get('skills')
  if (skills?.registerProvider) {
    const read = () => {
      const raw = fs.readFileSync(path.join(SKILL_DIR, 'SKILL.md'), 'utf8')
      const fm = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(raw)
      return { description: (fm?.[1].match(/^description:\s*(.+)$/m) || [])[1] || 'Team ledger for shared research work', content: raw.slice(fm ? fm[0].length : 0).trim().replaceAll('<CLI>', CLI) }
    }
    skills.registerProvider(() => ({
      name: 'team-ledger',
      async list() { const s = read(); return { complete: true, candidates: [{ name: 'team-ledger', description: s.description, invocation: { modelInvocable: true, userInvocable: true }, provider: 'team-ledger', source: 'bundled', rank: 100, resourceBase: { kind: 'directory', path: SKILL_DIR.split(path.sep).join('/') }, locator: path.join(SKILL_DIR, 'SKILL.md') }] } },
      async get(candidate) { const { rank: _r, locator: _l, ...summary } = candidate; return { ...summary, content: read().content } },
    }))
  }
}
