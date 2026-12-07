// Put everyone's snapshots side by side and find what goes wrong in shared research work:
// duplicated work, parallel edits, versions out of step, and pieces that will not fit.
import fs from 'node:fs'
import path from 'node:path'
import { git, hasCommit, missingCommits, mergeBase, mergeTreeConflicts, remoteBranches, gitVersion } from './git.mjs'
import { parseUnifiedZero, changedUnits } from './hunks.mjs'
import { resultDrift } from './numdiff.mjs'
import { interfaceFacts } from './snapshot.mjs'
import { docInconsistencies, languageDrift } from './docs.mjs'
import { mergeBreaks } from './mergecheck.mjs'
import { argSettings } from './stamp.mjs'

export function loadSnapshots(repo) {
  const dir = path.join(repo, '.collab', 'snapshots')
  if (!fs.existsSync(dir)) return []
  return fs.readdirSync(dir).filter((f) => f.endsWith('.json')).map((f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')))
}

const who = (s) => `${s.member}@${s.host}`
const short = (x) => (x ? x.slice(0, 7) : '—')

export function unitsBetween(repo, a, b) {
  const d = git(repo, ['diff', '-U0', a, b], { allowFail: true }) || ''
  const parsed = parseUnifiedZero(d)
  const nt = {}, ot = {}
  for (const f of Object.keys(parsed)) { nt[f] = git(repo, ['show', `${b}:${f}`], { allowFail: true }); ot[f] = git(repo, ['show', `${a}:${f}`], { allowFail: true }) }
  return changedUnits(parsed, nt, ot)
}

// Everything a person has changed that the other has not seen: uncommitted + unpushed + the
// commits on their head since the point where the two lines of work split (merge base of the heads).
function workOf(repo, s, other, aliases = {}) {
  const units = [...(s.dirty || []).map((u) => ({ ...u, where: '未提交' })), ...(s.unpushedUnits || []).map((u) => ({ ...u, where: '未推送' }))]
  if (other && s.repo.head && other.repo.head && s.repo.head !== other.repo.head && hasCommit(repo, s.repo.head) && hasCommit(repo, other.repo.head)) {
    const base = mergeBase(repo, s.repo.head, other.repo.head)
    // commits someone else wrote and this person only pulled are not this person's work
    const me = new Set([...people(s), s.gitName].filter(Boolean).flatMap((n) => [n, aliases[n]]).filter(Boolean))
    const authors = (f) => (git(repo, ['log', '--format=%an', `${base}..${s.repo.head}`, '--', f], { allowFail: true }) || '').split('\n').filter(Boolean)
    if (base && base !== s.repo.head) for (const u of unitsBetween(repo, base, s.repo.head)) if (s.virtual || authors(u.file).some((a) => me.has(a) || me.has(aliases[a]))) units.push({ ...u, where: s.virtual ? `分支 ${s.repo.branch} 分叉后` : '已提交、对方没有' })
  }
  return units
}

// people behind a snapshot (a branch can carry several authors: "A+B")
const people = (s) => new Set(String(s.member).split('+'))
export function samePerson(a, b, aliases = {}) {
  const canon = (n) => aliases[n] || n
  const A = new Set([...people(a)].map(canon)), B = [...people(b)].map(canon)
  return B.some((x) => A.has(x))
}

// Chinese has no spaces, so a whole goal would be one token and two different goals would never
// look alike: CJK runs are cut into character pairs, latin text into words.
function words(t) {
  const out = new Set()
  for (const m of String(t || '').toLowerCase().match(/[a-z0-9]{2,}/g) || []) out.add(m)
  for (const run of String(t || '').match(/[\u3400-\u9fff\u3040-\u30ff]+/g) || []) {
    if (run.length === 1) out.add(run)
    for (let i = 0; i + 1 < run.length; i++) out.add(run.slice(i, i + 2))
  }
  return out
}
// tokens carrying a digit (s2, s3+, gpt4) name which part of the work a goal is about: when both
// goals carry such a token and they share none, the two are about different things however alike
// the rest of the sentence reads ("write the S2 script" / "write the S3 script")
const idToks = (t) => new Set(String(t || '').toLowerCase().match(/[a-z]*\d+[a-z+]*/g) || [])
function jaccard(a, b) {
  const A = words(a), B = words(b)
  if (!A.size || !B.size) return 0
  let i = 0
  for (const x of A) if (B.has(x)) i++
  const base = i / (A.size + B.size - i)
  const IA = idToks(a), IB = idToks(b)
  return IA.size && IB.size && ![...IA].some((x) => IB.has(x)) ? base * 0.3 : base
}
const globHit = (pattern, file) => { const re = new RegExp('^' + pattern.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*\*/g, '\u0000').replace(/\*/g, '[^/]*').replace(/\u0000/g, '.*') + '$'); return re.test(file) || file.startsWith(pattern.replace(/\/?\*.*$/, '') + '/') || file === pattern }

const when = (t) => String(t || '').slice(5, 16).replace('T', ' ')

export function analyze(repo, snaps, opts = {}) {
  const aliases = opts.aliases || {}
  const F = []
  // the id used to be the position in the list, so a decision recorded on it moved to another
  // item as soon as the list changed; `key` is derived from what the finding says instead
  const fnv = (t) => { let h = 0x811c9dc5; for (let i = 0; i < t.length; i++) { h ^= t.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0 } return h.toString(36) }
  const add = (f) => F.push({ id: `${f.type}:${F.length + 1}`, key: `${f.type}:${fnv(f.type + '|' + f.title + '|' + [...(f.who || [])].sort().join(','))}`, ...f })
  const pairs = []
  for (let i = 0; i < snaps.length; i++) for (let j = i + 1; j < snaps.length; j++) pairs.push([snaps[i], snaps[j]])

  // --- versions out of step ---------------------------------------------------------------
  const upstreamMissing = new Map() // commits already reported as "behind the remote" for each snapshot
  for (const s of snaps) {
    if (s.virtual) continue
    if (s.repo.behind > 0) {
      const commits = s.repo.upstream ? missingCommits(repo, s.repo.head, s.repo.upstream) : []
      upstreamMissing.set(s, new Set(commits.map((c) => c.sha)))
      const drift = s.repo.upstream && hasCommit(repo, s.repo.head) ? resultDrift(repo, s.repo.head, s.repo.upstream, [...new Set(commits.flatMap((c) => c.files))]) : []
      if (drift.length) add({ type: 'result_drift', severity: drift.some((d) => d.value > 0) ? 'high' : 'medium', who: [who(s)], title: `${who(s)} 手里的结果/论文文件和团队最新版不一致：${drift.slice().sort((p, q) => ((/paper|table|\.tex$|\.csv$/.test(q.file) ? 1e6 : 0) + q.value * 10 + q.added) - ((/paper|table|\.tex$|\.csv$/.test(p.file) ? 1e6 : 0) + p.value * 10 + p.added)).slice(0, 4).map((d) => `${d.file}（${[d.value && `${d.value} 个数值不同`, d.added && `新增 ${d.added} 个`, d.removed && `删去 ${d.removed} 个`, (d.precision + d.format) && `${d.precision + d.format} 个只是小数位或写法不同`]
.filter(Boolean).join('，')}）`).join('；')}${drift.length > 4 ? ` 等 ${drift.length} 个文件` : ''}`, evidence: { drift, by: [...new Set(commits.map((c) => c.author))] }, action: `${s.member} 先拉取再引用这些数；如果正在写论文，以团队最新版为准` })
      add({ type: 'behind', severity: commits.some((c) => c.files.some((f) => /paper|result|table|numbers/i.test(f))) ? 'high' : 'medium', who: [who(s)], title: `${who(s)} 落后远端 ${s.repo.upstream} ${s.repo.behind} 次提交`, evidence: { commits: commits.slice(0, 10).map((c) => ({ sha: short(c.sha), author: c.author, date: c.date.slice(0, 10), subject: c.subject, files: c.files.slice(0, 8) })) }, action: `${s.member} 先拉取 ${s.repo.upstream}${commits.length ? `（含 ${[...new Set(commits.map((c) => c.author))].join('、')} 的更新）` : ''}，再继续改动或写结果` })
    }
    const lastFetchDays = s.repo.lastFetch ? (Date.parse(s.time) - Date.parse(s.repo.lastFetch)) / 864e5 : null
    if (lastFetchDays != null && lastFetchDays > 3) add({ type: 'behind', severity: 'medium', who: [who(s)], title: `${who(s)} 已经 ${Math.round(lastFetchDays)} 天没有拉取远端`, evidence: { lastFetch: s.repo.lastFetch }, action: '落后多少看不到：先 git fetch 再生成快照' })
    const unshared = [...(s.dirty || []), ...(s.unpushedUnits || [])]
    if (unshared.length || s.untracked?.length) add({ type: 'unshared', severity: 'medium', who: [who(s)], title: `${who(s)} 手上有别人看不到的工作：${(s.dirty || []).length} 个文件未提交，${(s.unpushed || []).length} 次提交未推送，${(s.untracked || []).length} 个新文件未入库`, evidence: { dirty: (s.dirty || []).map((u) => `${u.file}${u.units.length ? ` :: ${u.units.join(', ')}` : ''}`), unpushed: (s.unpushed || []).map((c) => c.subject), untracked: (s.untracked || []).map((u) => u.file).slice(0, 20) }, action: `确认后提交并推送；别人基于旧版本工作的风险在这里${(() => { const kept = (s.runs || []).filter((r) => r.code?.patch_embedded && (s.dirty || []).some((u) => (r.code.dirty_files || []).includes(u.file))); return kept.length ? `。未提交的改动随实验 ${kept.map((r) => r.id).join('、')} 的出生证明保存过，这台机器没了也能用 collab reproduce --keep 取回` : '' })()}` })
  }
  const verSeen = new Map()
  for (const [a, b] of pairs) {
    if (a.virtual || b.virtual || !a.repo.head || !b.repo.head || a.repo.head === b.repo.head) continue
    for (const [x, y] of [[a, b], [b, a]]) {
      // someone else on the same pair of versions: name them on the entry already made
      const vk = `${x.repo.head}|${y.repo.head}`
      if (verSeen.has(vk)) { const e = verSeen.get(vk); if (!e.xs.includes(who(x))) e.xs.push(who(x)); for (const f of e.fs) { for (const w of [who(x), who(y)]) if (!f.who.includes(w)) f.who.push(w); f.title = f.title.replace(e.label, e.xs.join('、')) } e.label = e.xs.join('、'); continue }
      const before = F.length
      if (!hasCommit(repo, y.repo.head)) { add({ type: 'unknown_version', severity: 'medium', who: [who(x), who(y)], title: `${who(y)} 的代码版本 ${short(y.repo.head)} 在这里查不到`, evidence: { branch: y.repo.branch }, action: `${y.member} 推送，或你先拉取，否则无法比较两边差异` }); verSeen.set(vk, { xs: [who(x)], label: who(x), fs: [] }); continue }
      const reported = upstreamMissing.get(x) || new Set()
      const miss = missingCommits(repo, x.repo.head, y.repo.head).filter((c) => !reported.has(c.sha))
      const drift = miss.length ? resultDrift(repo, x.repo.head, y.repo.head, [...new Set(miss.flatMap((c) => c.files))]) : []
      const by = [...new Set(miss.map((c) => c.author))]
      const src = `${y.repo.branch} 上${by.length ? `（${by.join('、')}）` : ''}`
      if (drift.length) add({ type: 'result_drift', severity: drift.some((d) => d.value + d.added + d.removed > 0) ? 'high' : 'medium', who: [who(x), who(y)], title: `${who(x)} 手里的结果/论文文件和 ${src}的版本不一致：${drift.map((d) => `${d.file}（${[d.value && `${d.value} 个数值不同`, d.added && `新增 ${d.added} 个`, d.removed && `删去 ${d.removed} 个`, (d.precision + d.format) && `${d.precision + d.format} 个只是小数位或写法不同`].filter(Boolean).join('，')}）`).join('；')}`, evidence: { drift, by }, action: `合并 ${y.repo.branch} 的更新后再引用这些数` })
      const overlap = miss.flatMap((c) => c.files).filter((f) => (x.dirty || []).some((u) => u.file === f))
      if (miss.length) add({ type: 'behind', severity: overlap.length ? 'high' : 'medium', who: [who(x), who(y)], title: `${who(x)} 没有 ${src}的 ${miss.length} 次提交`, evidence: { commits: miss.slice(0, 8).map((c) => ({ sha: short(c.sha), author: c.author, subject: c.subject, files: c.files.slice(0, 6) })), overlapsYourEdits: overlap }, action: `合并 ${y.repo.branch} 的这些提交${overlap.length ? '，其中有你正在改的文件，先合并再继续' : ''}` })
      verSeen.set(vk, { xs: [who(x)], label: who(x), fs: F.slice(before) })
    }
  }

  // --- parallel edits ---------------------------------------------------------------------
  const mergeSeen = new Map()
  let mergeUnavailable = false
  for (const [a, b] of pairs) {
    const self = samePerson(a, b, aliases)
    if (self && (a.virtual || b.virtual || a.host === b.host)) continue // one person's own lines of work
    const wa = workOf(repo, a, b, aliases), wb = workOf(repo, b, a, aliases)
    const byFile = (w) => w.reduce((m, u) => ((m[u.file] ||= []).push(u), m), {})
    const fa = byFile(wa), fb = byFile(wb)
    for (const file of Object.keys(fa)) {
      if (!fb[file]) continue
      const ua = new Set(fa[file].flatMap((u) => u.units)), ub = new Set(fb[file].flatMap((u) => u.units))
      const same = [...ua].filter((u) => ub.has(u))
      const pair = self ? `${a.member} 在 ${a.host} 和 ${b.host} 两台机器上` : `${a.member} 和 ${b.member}`
      add({ type: 'parallel', severity: same.length ? 'high' : 'medium', who: [who(a), who(b)], title: same.length ? `${pair}在改同一处：${file} :: ${same.join(', ')}` : `${pair}都在改 ${file}（不同位置）`, evidence: { file, units_a: [...ua], units_b: [...ub], where_a: [...new Set(fa[file].map((u) => u.where))], where_b: [...new Set(fb[file].map((u) => u.where))] }, action: same.length ? `先商量由谁改 ${same.join(', ')}，另一人等合并后再动` : '合并时注意这个文件；尽量先合并其中一人的改动' })
    }
    if (a.repo.head && b.repo.head && a.repo.head !== b.repo.head && hasCommit(repo, a.repo.head) && hasCommit(repo, b.repo.head)) {
      // several people on the same version: one merge preview per pair of versions, everyone named on it
      const pk = [a.repo.head, b.repo.head].sort().join('|')
      if (mergeSeen.has(pk)) { for (const f of mergeSeen.get(pk)) for (const w of [who(a), who(b)]) if (!f.who.includes(w)) f.who.push(w); continue }
      const before = F.length
      const conflicts = mergeTreeConflicts(repo, a.repo.head, b.repo.head)
      if (conflicts === null) { mergeUnavailable = true; mergeSeen.set(pk, { xs: [], label: '', fs: [] }); continue }
      if (conflicts.length) add({ type: 'merge_conflict', severity: 'high', who: [who(a), who(b)], title: `${a.repo.branch} 与 ${b.repo.branch} 现在合并会冲突：${conflicts.length} 个文件`, evidence: { files: conflicts.slice(0, 30) }, action: '预演合并（未改动任何文件）已确认冲突；约定一人先合并、另一人基于合并结果继续' })
      // what merges cleanly can still not fit: a name one side renamed, the other side still uses
      const mb = conflicts.length > 20 ? [] : mergeBreaks(repo, a.repo.head, b.repo.head)
      if (mb.length) {
        const S = { a, b }
        const what = (x) => x.kind === 'import' ? `${x.file} 从 ${x.module} 导入 ${x.key}()` : x.kind === 'label' ? `${x.file} 引用 \\ref{${x.key}}` : x.kind === 'cite' ? `${x.file} 引用文献 ${x.key}` : `${x.file} 插入文件 ${x.key}`
        const gone = (x) => x.kind === 'import' ? `${S[x.dropper].member} 的版本里 ${x.hint?.where || x.module} 已经没有 ${x.key}` : x.kind === 'label' ? `${S[x.dropper].member} 的版本里已经没有这个标签，合并后论文里会显示 ??` : x.kind === 'cite' ? `${S[x.dropper].member} 的 .bib 里已经没有这条` : `${S[x.dropper].member} 的版本里没有这个文件`
        const users = [...new Set(mb.map((x) => S[x.user].member))], droppers = [...new Set(mb.map((x) => S[x.dropper].member))]
        add({ type: 'merge_break', severity: 'high', who: [...new Set(mb.map((x) => who(S[x.user])).concat(mb.map((x) => who(S[x.dropper]))))], title: `${a.repo.branch} 与 ${b.repo.branch} git 能直接合并，但合并后有 ${mb.length} 处接不上：${[...new Set(mb.map((x) => x.key))].slice(0, 4).join('、')}`, evidence: { places: mb.slice(0, 12).map((x) => `${what(x)}，但${gone(x)}${x.hint?.renamed_to?.length ? `（可能改名为 ${x.hint.renamed_to.join(' / ')}）` : ''}`), checked: '在预演合并出的版本上检查导入、\\ref、\\cite、\\input/\\includegraphics；只看已提交的内容' }, action: `${users.join('、')} 改用新名字，或 ${droppers.join('、')} 保留旧名作为别名；谁先合并，谁在合并后跑一次导入检查、编译一次论文` })
      }
      mergeSeen.set(pk, F.slice(before))
    }
  }

  if (mergeUnavailable) add({ type: 'check_unavailable', severity: 'medium', who: snaps.filter((s) => !s.virtual).map((s) => who(s)), title: `这台机器的 git 版本太旧（${gitVersion(repo)}），合并预演没法做，“会不会冲突”“合并后接不上”这两类检查已跳过`, evidence: { needs: 'git 2.38+（git merge-tree --write-tree）', affects: ['merge_conflict', 'merge_break'] }, action: '升级 git 到 2.38 以上，或在 git 较新的机器上生成看板；其余检查不受影响' })

  // --- duplicated work --------------------------------------------------------------------
  // a run can turn up on several machines: its own, and wherever its results were copied together
  // with the certificate (scp, a shared drive). Copies are held by someone else than the run's maker.
  const allRuns = snaps.flatMap((s) => (s.runs || []).map((r) => ({ ...r, _by: who(s), _holder: s, _copy: r.host !== s.host || r.member !== s.member })))
  // the latest run on its own machine that wrote each output path
  const owner = new Map()
  for (const r of allRuns.filter((r) => !r._copy).sort((a, b) => String(a.started).localeCompare(String(b.started)))) for (const o of r.outputs || []) owner.set(`${r.host}:${o.path}`, r)
  // copies of a result whose maker has since re-made it at the same path: the copy is out of date
  const outdated = new Set()
  for (const c of allRuns.filter((r) => r._copy && r.outputs_present !== false)) {
    const newer = (c.outputs || []).map((o) => ({ o, y: owner.get(`${c.host}:${o.path}`) })).filter(({ o, y }) => y && y.id !== c.id && String(y.started) > String(c.started) && !((y.outputs || []).find((q) => q.path === o.path)?.hash === o.hash && o.hash))
    if (!newer.length) continue
    outdated.add(c.id)
    const y = newer[0].y
    const sa = argSettings(c.cmd), sb = argSettings(y.cmd)
    const changed = [...new Set([...Object.keys(sa), ...Object.keys(sb)])].filter((k) => sa[k] !== sb[k]).map((k) => `${k} ${sa[k] ?? '（无）'} → ${sb[k] ?? '（无）'}`)
    if (short(c.code?.head) !== short(y.code?.head)) changed.push(`代码 ${short(c.code?.head)} → ${short(y.code?.head)}`)
    const h = c._holder
    add({ type: 'outdated_copy', severity: 'high', who: [who(h), `${c.member}@${c.host}`], title: `${h.member}@${h.host} 手里的 ${newer.map((x) => x.o.path).join('、')} 是 ${c.member} ${when(c.started)} 那次的结果；${c.member} ${when(y.started)} 在同一路径重跑过，内容已经不同${changed.length ? `（${changed.slice(0, 2).join('，')}）` : ''}`, evidence: { copy: { run: c.id, cmd: c.cmd.join(' '), code: short(c.code?.head), started: c.started }, latest: { run: y.id, cmd: y.cmd.join(' '), code: short(y.code?.head), started: y.started }, changed_args: changed.slice(0, 8) }, action: `${h.member} 重新拷贝（连同 .provenance.json），用到这份结果的数字和图一起更新；${c.member} 以后覆盖结果前说一声，或换一个输出路径` })
  }
  // one entry per run; outputs deleted, overwritten by a later run, or out-of-date copies are retired
  const runs = []
  {
    const seenId = new Set()
    for (const r of [...allRuns.filter((r) => !r._copy), ...allRuns.filter((r) => r._copy)]) {
      if (r.outputs_present === false || outdated.has(r.id) || seenId.has(r.id)) continue
      if (r.outputs?.length && r.outputs.every((o) => { const w = owner.get(`${r.host}:${o.path}`); return w && w.id !== r.id && String(w.started) > String(r.started) })) continue
      seenId.add(r.id)
      runs.push(r)
    }
  }
  const byKey = runs.reduce((m, r) => ((m[r.key] ||= []).push(r), m), {})
  for (const group of Object.values(byKey)) {
    const owners = [...new Set(group.map((r) => `${r.member}@${r.host}`))]
    const codes = [...new Set(group.map((r) => `${short(r.code?.head)}${r.code?.dirty ? '+' + (r.code.patch_hash || 'dirty') : ''}`))]
    if (owners.length > 1) add({ type: 'duplicate_run', severity: 'high', who: owners, title: `同一组实验跑了 ${group.length} 遍（${owners.join('、')}）${codes.length > 1 ? '，而且用的代码不一样，两份结果不能直接比较' : ''}`, evidence: { cmd: group[0].cmd.join(' '), runs: group.map((r) => ({ id: r.id, by: `${r.member}@${r.host}`, code: short(r.code?.head), dirty: r.code?.dirty, started: r.started, exit: r.exit })) }, action: '保留一份结果，另一台机器的算力挪给别的实验；以后开跑前先看看板' })
  }
  const script = (r) => r.cmd.slice(0, 2).join(' ')
  for (let i = 0; i < runs.length; i++) for (let j = i + 1; j < runs.length; j++) {
    const x = runs[i], y = runs[j]
    if (x.key === y.key || script(x) !== script(y) || `${x.member}@${x.host}` === `${y.member}@${y.host}`) continue
    const ax = argSettings(x.cmd), ay = argSettings(y.cmd)
    const diff = [...new Set([...Object.keys(ax), ...Object.keys(ay)])].filter((k) => ax[k] !== ay[k]).map((k) => `${k.startsWith('#') ? '位置参数' : k}：${ax[k] ?? '（无）'} → ${ay[k] ?? '（无）'}`)
    const codeDiff = (x.code?.dirty || y.code?.dirty) ? `；${[x, y].filter((r) => r.code?.dirty).map((r) => r.member).join('、')} 还用了未提交的改动（${[...new Set([x, y].flatMap((r) => r.code?.dirty ? r.code.dirty_files || [] : []))].join(', ')}）` : ''
    if (diff.length && diff.length <= 3) add({ type: 'near_duplicate_run', severity: 'medium', who: [x._by, y._by], title: `${x.member} 和 ${y.member} 跑了几乎相同的实验，只差 ${diff.join('；')}${codeDiff}`, evidence: { a: x.cmd.join(' '), b: y.cmd.join(' '), differs: diff }, action: '确认是有意的对照还是重复；如果是对照，把变量写进实验记录，两份结果放在一起比较' })
  }
  const claims = snaps.flatMap((s) => (s.claims || []).filter((c) => c.status !== 'done').map((c) => ({ ...c, _by: who(s), _member: s.member })))
  for (let i = 0; i < claims.length; i++) for (let j = i + 1; j < claims.length; j++) {
    const x = claims[i], y = claims[j]
    if (x._member === y._member) continue
    const over = (A, B) => (A || []).filter((p) => (B || []).some((q) => globHit(p, q) || globHit(q, p) || p === q))
    const filesOverlap = over(x.files, y.files)
    // the worst case: two people meaning to write the same result file, each with different content
    const outputsOverlap = over(x.outputs, y.outputs)
    const sim = jaccard(x.goal, y.goal)
    if (filesOverlap.length || outputsOverlap.length || sim >= 0.25) add({ type: 'claim_overlap', severity: outputsOverlap.length || sim >= 0.45 ? 'high' : 'medium', who: [x._by, y._by], title: `${outputsOverlap.length ? `两个人都要写同一个结果文件 ${outputsOverlap.join('、')}：` : '认领的任务可能重复：'}「${x.goal}」与「${y.goal}」`, evidence: { files: filesOverlap, outputs: outputsOverlap, goal_similarity: +sim.toFixed(2) }, action: outputsOverlap.length ? `先说清这个文件归谁写，或各写各的路径——两边先后写同一个文件，后写的会盖掉前一个，而且谁也不知道` : '当面对一下分工：合并成一个任务，或写清各自的边界' })
  }
  for (const c of claims) for (const s of snaps) {
    if (s.member === c._member) continue
    // new files are the commonest shape of this: someone writes scripts/x.py that you have claimed
    const hit = [...(s.dirty || []), ...(s.unpushedUnits || []), ...(s.branchUnits || []), ...(s.untracked || [])].filter((u) => [...(c.files || []), ...(c.outputs || [])].some((p) => globHit(p, u.file)))
    if (hit.length) add({ type: 'claim_vs_work', severity: 'medium', who: [c._by, who(s)], title: `${c._member} 认领的「${c.goal}」要动的文件，${s.member} 已经在写：${[...new Set(hit.map((u) => u.file))].slice(0, 3).join('、')}`, evidence: { files: [...new Set(hit.map((u) => u.file))] }, action: `${c._member} 开工前先和 ${s.member} 对一下` })
  }  // claims nobody is visibly working on: the task looks taken, so everyone else keeps away from it
  const staleDays = opts.claimStaleDays ?? 7
  for (const s of snaps) {
    if (s.virtual) continue
    for (const c of (s.claims || []).filter((c) => c.status !== 'done' && c.since)) {
      const days = (Date.parse(s.time) - Date.parse(c.since)) / 864e5
      if (!(days >= staleDays)) continue
      const files = c.files || []
      const touches = (f) => !files.length || files.some((p) => p === f || globHit(p, f))
      if ([...(s.dirty || []), ...(s.unpushedUnits || []), ...(s.untracked || [])].some((u) => touches(u.file))) continue
      const recent = git(repo, ['log', '-1', '--format=%h', `--since=${c.since}`, `--author=${s.member}`, '--all', ...(files.length ? ['--', ...files.map((p) => `:(glob)${p}`)] : [])], { allowFail: true })
      if (recent) continue
      add({ type: 'stale_claim', severity: 'medium', who: [who(s)], title: `${s.member} 认领「${c.goal}」已经 ${Math.floor(days)} 天，还看不到相关改动`, evidence: { claim: c.id, since: c.since.slice(0, 10), files }, action: `${s.member} 还在做就说一声进度；不做了就 collab claim --done ${c.id}，让别人接手` })
    }
  }


  // --- pieces that will not fit -----------------------------------------------------------
  for (const s of snaps) for (const t of snaps) {
    if (s === t) continue
    for (const sig of s.interface?.signatureChanges || []) {
      const bad = (t.interface?.calls || []).filter((c) => c.name === sig.name && (c.args < sig.required || c.kw.some((k) => !sig.params.includes(k))))
      if (bad.length) add({ type: 'interface_drift', severity: 'high', who: [who(s), who(t)], title: `${s.member} 改了 ${sig.name}() 的参数，${t.member} 新写的代码还按旧参数调用`, evidence: { function: `${sig.file} :: ${sig.name}`, old: `(${sig.oldParams.join(', ')})`, new: `(${sig.params.join(', ')})`, calls: bad.slice(0, 5).map((c) => `${c.file}: ${c.name}(${c.args} 个参数${c.kw.length ? `, ${c.kw.join(', ')}=` : ''})`) }, action: `${s.member} 和 ${t.member} 对齐 ${sig.name}() 的参数；合并后跑一遍调用处` })
    }
  }
  for (const [a, b] of pairs) {
    if (!a.repo.head || !b.repo.head || a.repo.head === b.repo.head || !hasCommit(repo, a.repo.head) || !hasCommit(repo, b.repo.head)) continue
    const base = mergeBase(repo, a.repo.head, b.repo.head)
    if (!base) continue
    for (const [x, y] of [[a, b], [b, a]]) {
      const ySide = interfaceFacts(git(repo, ['diff', base, y.repo.head], { allowFail: true }) || '')
      const xCalls = [...(x.interface?.calls || []), ...interfaceFacts(git(repo, ['diff', base, x.repo.head], { allowFail: true }) || '').calls]
      for (const sig of ySide.signatureChanges) {
        if ((y.interface?.signatureChanges || []).some((z) => z.name === sig.name)) continue // already reported from the snapshot
        const bad = xCalls.filter((c) => c.name === sig.name && (c.args < sig.required || c.kw.some((k) => !sig.params.includes(k))))
        if (bad.length) add({ type: 'interface_drift', severity: 'high', who: [who(y), who(x)], title: `${y.member} 改了 ${sig.name}() 的参数，${x.member} 的代码还按旧参数调用`, evidence: { function: `${sig.file} :: ${sig.name}`, old: `(${sig.oldParams.join(', ')})`, new: `(${sig.params.join(', ')})`, calls: [...new Set(bad.map((c) => `${c.file}: ${c.name}(${c.args} 个参数${c.kw.length ? `, ${c.kw.join(', ')}=` : ''})`))].slice(0, 5) }, action: `合并前对齐 ${sig.name}() 的参数，并改掉 ${x.member} 那边的调用` })
      }
    }
  }
  // documents written by several people: the same quantity stated differently (after merging everyone's version)
  const docFiles = (opts.docs || []).length ? opts.docs : (git(repo, ['ls-files', '*.tex'], { allowFail: true }) || '').split('\n').filter((f) => f && !/(^|\/)(README|CHANGELOG|LICENSE)/i.test(f)).slice(0, 80)
  const revs = [...new Set(snaps.filter((s) => s.repo.head && hasCommit(repo, s.repo.head)).map((s) => s.repo.head))]
  const seenDoc = new Set()
  for (const rev of revs.length ? revs : [null]) {
    for (const d of docInconsistencies(repo, rev, docFiles)) {
      const key = `${d.noun}:${d.values.sort().join('/')}`
      if (seenDoc.has(key)) continue
      seenDoc.add(key)
      const authors = [...new Set(d.places.map((p) => p.author).filter(Boolean))]
      add({ type: 'doc_inconsistency', severity: authors.length > 1 ? 'high' : 'medium', who: authors.length ? authors : ['（未知）'], title: `文档里「${d.noun}」的数量前后不一：${d.values.join(' / ')}${authors.length > 1 ? `（${authors.join('、')} 各写了一处）` : ''}`, evidence: { places: d.places.slice(0, 8).map((p) => `${p.file}:${p.line}（${p.author || '?'}）${p.value} — ${p.text}`), version: rev ? rev.slice(0, 7) : '工作区' }, action: '核对哪一个是现在的实验设置，统一全文；以后改设置的人顺手改正文' })
    }
  }
  const seenLang = new Set()
  for (const rev of revs.length ? revs : [null]) {
    for (const d of languageDrift(repo, rev, (git(repo, ['ls-files'], { allowFail: true }) || '').split('\n').filter((f) => /\.(tex|md)$/.test(f)))) {
      const key = `${d.a}|${d.onlyA.map((x) => x.v).join(',')}|${d.onlyB.map((x) => x.v).join(',')}`
      if (seenLang.has(key)) continue
      seenLang.add(key)
      const last = (f) => (git(repo, ['log', '-1', '--format=%an', rev || 'HEAD', '--', f], { allowFail: true }) || '?')
      add({ type: 'language_drift', severity: /table|result|number/i.test(d.a) ? 'high' : 'medium', who: [...new Set([last(d.a), last(d.b)])], title: `${d.a} 与 ${d.b} 两个语言版本的数字对不上：${[d.onlyA.length && `只在 ${d.a.split('/').pop()} 里 ${d.onlyA.map((x) => x.v).join('、')}`, d.onlyB.length && `只在 ${d.b.split('/').pop()} 里 ${d.onlyB.map((x) => x.v).join('、')}`].filter(Boolean).join('；')}`, evidence: { places: [...d.onlyA.map((x) => `${d.a}：${x.v} — …${x.ctx}…`), ...d.onlyB.map((x) => `${d.b}：${x.v} — …${x.ctx}…`)].slice(0, 8), version: rev ? rev.slice(0, 7) : '工作区' }, action: '对照两版补齐或改正；以后改一版时同步另一版' })
    }
  }
  // --- data folders that differ between machines (not in git) ---------------------------
  for (const [a, b] of pairs) {
    if (a.virtual || b.virtual) continue
    for (const root of Object.keys(a.data || {})) {
      const A = a.data[root], B = (b.data || {})[root]
      if (!B || A.digest === B.digest) continue
      const ma = Object.fromEntries(A.files.map((f) => [f.path, f])), mb = Object.fromEntries(B.files.map((f) => [f.path, f]))
      const onlyA = Object.keys(ma).filter((p) => !mb[p]), onlyB = Object.keys(mb).filter((p) => !ma[p])
      const differ = Object.keys(ma).filter((p) => mb[p] && (ma[p].bytes !== mb[p].bytes || ma[p].fp !== mb[p].fp))
      if (!onlyA.length && !onlyB.length && !differ.length) continue
      add({ type: 'data_drift', severity: 'high', who: [who(a), who(b)], title: `${a.member}@${a.host} 和 ${b.member}@${b.host} 的 ${root}/ 不一样：${[differ.length && `${differ.length} 个文件内容不同`, onlyA.length && `${onlyA.length} 个只在 ${a.host}`, onlyB.length && `${onlyB.length} 个只在 ${b.host}`].filter(Boolean).join('，')}`, evidence: { root, differ: differ.slice(0, 10).map((p) => `${p}（${ma[p].bytes} vs ${mb[p].bytes} 字节）`), onlyA: onlyA.slice(0, 10), onlyB: onlyB.slice(0, 10), hostA: a.host, hostB: b.host }, action: `确认以哪台机器的 ${root}/ 为准，同步后再比较两边的结果；数据版本写进实验记录` })
    }
  }

  // --- the same thing written twice (new functions / new files in unshared work) ----------
  const newWork = (s, other) => {
    const units = workOf(repo, s, other, aliases)
    const fnames = new Map()
    for (const u of units) for (const n of u.newUnits || []) if (/^[A-Za-z_]\w*$/.test(n)) fnames.set(n, u.file)
    for (const u of s.untracked || []) for (const n of u.defs || []) if (/^[A-Za-z_]\w*$/.test(n)) fnames.set(n, u.file)
    const files = new Set([...(s.untracked || []).map((u) => u.file), ...units.filter((u) => u.newFile).map((u) => u.file)])
    return { fnames, files }
  }
  const toks = (f) => new Set(path.basename(f).replace(/\.[^.]+$/, '').toLowerCase().split(/[^a-z0-9]+/).filter((t) => t.length > 1))
  // only current, unshared work (real snapshots): long-lived branches naturally share names
  const GENERIC_FN = /^(main|run|setup|init|build|load|save|parse|update|get|set|reset|step|act|observe|evaluate|validate|prepare|summarize|forward|train|test|apply|render|close|call|helper|plot|show|process|compute|execute|start|stop)$/i
  const distinctive = (n) => !GENERIC_FN.test(n) && !n.startsWith('_') && !n.startsWith('test_') && (/_/.test(n) || /[a-z][A-Z]/.test(n)) && n.length >= 6
  const GENERIC_FILE = /^(readme|__init__|requirements|setup|config|index|main|utils?|license|changelog|conftest)$/i
  const codeFile = (f) => /\.(py|m?js|ts|R|jl|ipynb|sh)$/.test(f) && !GENERIC_FILE.test(path.basename(f).replace(/\.[^.]+$/, ''))
  for (const [a, b] of pairs) {
    if (a.virtual || b.virtual) continue
    if (samePerson(a, b, aliases) && a.host === b.host) continue
    const na = newWork(a, b), nb = newWork(b, a)
    for (const [fn, fa] of na.fnames) {
      const fb = nb.fnames.get(fn)
      if (fb && fb !== fa && distinctive(fn)) add({ type: 'duplicate_impl', severity: 'medium', who: [who(a), who(b)], title: `${a.member} 和 ${b.member} 可能各写了同一个东西：都写了 ${fn}()（${fa} 与 ${fb}）`, evidence: { function: fn, fileA: fa, fileB: fb }, action: '对一下是不是同一功能；保留一份，另一人改为调用' })
    }
    for (const x of na.files) for (const y of nb.files) {
      if (x === y || !codeFile(x) || !codeFile(y) || path.extname(x) !== path.extname(y)) continue
      const A = toks(x), B = toks(y)
      let i = 0; for (const t of A) if (B.has(t)) i++
      const sim = A.size && B.size ? i / (A.size + B.size - i) : 0
      if (sim >= 0.6) add({ type: 'duplicate_impl', severity: 'medium', who: [who(a), who(b)], title: `${a.member} 和 ${b.member} 都新建了很像的文件：${x} 与 ${y}`, evidence: { fileA: x, fileB: y, similarity: +sim.toFixed(2) }, action: '确认是否在做同一件事，合并成一个' })
    }
  }

  // existing code elsewhere in the repository that still calls a changed function the old way
  const sigs = []
  // check call sites in the changer's own version when it is available here (they may have fixed some already)
  for (const s of snaps) for (const sig of s.interface?.signatureChanges || []) sigs.push({ sig, by: s, rev: s.repo.head && hasCommit(repo, s.repo.head) ? s.repo.head : undefined })
  for (const [a, b] of pairs) {
    if (!a.repo.head || !b.repo.head || !hasCommit(repo, a.repo.head) || !hasCommit(repo, b.repo.head)) continue
    const base = mergeBase(repo, a.repo.head, b.repo.head)
    if (!base) continue
    for (const x of [a, b]) for (const sig of interfaceFacts(git(repo, ['diff', base, x.repo.head], { allowFail: true }) || '').signatureChanges) if (!sigs.some((z) => z.sig.name === sig.name && z.by === x)) sigs.push({ sig, by: x, rev: x.repo.head })
  }
  // each person's own changes since their line split from the main branch: the person who changed a
  // signature is the one who should hear that existing code will break, even before anyone else pulls
  const mainRef = opts.base || ['origin/main', 'origin/master'].find((r) => git(repo, ['rev-parse', '--verify', '-q', r], { allowFail: true })) || git(repo, ['rev-parse', '--abbrev-ref', 'origin/HEAD'], { allowFail: true }) || 'origin/main'
  for (const x of snaps) {
    if (x.virtual || !x.repo.head || !hasCommit(repo, x.repo.head)) continue
    const base = mergeBase(repo, x.repo.head, mainRef)
    if (!base || base === x.repo.head) continue
    for (const sig of interfaceFacts(git(repo, ['diff', base, x.repo.head], { allowFail: true }) || '').signatureChanges) if (!sigs.some((z) => z.sig.name === sig.name && z.sig.file === sig.file)) sigs.push({ sig, by: x, rev: x.repo.head })
  }
  const seenSig = new Set()
  for (let { sig, by, rev } of sigs) {
    const key = `${sig.file}::${sig.name}`
    if (seenSig.has(key)) continue
    seenSig.add(key)
    const at = rev || 'HEAD'
    // the signature as it is now in that version: a later default value may already keep old calls working
    const cur = git(repo, ['show', `${at}:${sig.file}`], { allowFail: true }) || ''
    const defLine = (cur.match(new RegExp(`^\\s*(?:async\\s+)?def\\s+${sig.name}\\s*\\(([^)]*)\\)`, 'm')) || [])[1]
    if (defLine != null) {
      const ps = defLine.split(',').map((x) => x.trim()).filter((x) => x && x !== 'self' && x !== 'cls')
      sig = { ...sig, params: ps.map((x) => x.split(/[:=]/)[0].trim()), required: ps.filter((x) => !x.includes('=') && !x.startsWith('*')).length }
      if (sig.required <= sig.oldRequired) continue
    }
    const hits = (git(repo, ['grep', '-n', '-E', `(^|[^.A-Za-z0-9_])${sig.name}\\(`, at, '--', '*.py'], { allowFail: true }) || '').split('\n').filter(Boolean)
    const broken = []
    for (const h of hits) {
      const m = h.match(/^[^:]+:([^:]+):(\d+):(.*)$/)
      if (!m || m[1] === sig.file && /^\s*(async\s+)?def\s/.test(m[3])) continue
      if (/^\s*(async\s+)?def\s/.test(m[3])) continue // another function with the same name
      const text = git(repo, ['show', `${at}:${m[1]}`], { allowFail: true }) || ''
      const lines = text.split('\n').slice(+m[2] - 1, +m[2] + 8).join(' ')
      const mm = new RegExp(`(^|[^.A-Za-z0-9_])(${sig.name})\\(`).exec(lines)
      if (!mm) continue
      // start at the call's own parenthesis, not an enclosing one like rows.append(
      let depth = 0, j = mm.index + mm[1].length + sig.name.length, args = ''
      for (; j < lines.length; j++) { const c = lines[j]; if (c === '(') depth++; else if (c === ')') { depth--; if (!depth) break } if (depth >= 1 && !(depth === 1 && c === '(')) args += c }
      const parts = args.trim() ? args.split(/,(?![^()]*\))/).map((x) => x.trim()).filter(Boolean) : []
      const kw = parts.filter((x) => /^\w+\s*=/.test(x)).map((x) => x.split('=')[0].trim())
      // only calls that reach this very function: same file, or a file importing it from that module
      const mod = sig.file.replace(/\.py$/, '').split('/').pop()
      const imported = new RegExp(`from\\s+[\\w.]*\\b${mod}\\s+import[^\\n]*\\b${sig.name}\\b`).test(text)
      const ownDef = new RegExp(`^\\s*(async\\s+)?def\\s+${sig.name}\\(`, 'm').test(text)
      if (m[1] !== sig.file && (!imported || ownDef)) continue
      if (parts.length - kw.length < sig.required && !kw.some((k) => sig.params.includes(k) && sig.params.indexOf(k) >= parts.length - kw.length)) broken.push(`${m[1]}:${m[2]}（${parts.length} 个参数）`)
    }
    // calls already reported as someone's new code are not repeated here
    const reported = new Set(F.filter((f) => f.type === 'interface_drift' && f.evidence?.function === `${sig.file} :: ${sig.name}`).flatMap((f) => (f.evidence.calls || []).map((c) => c.split(':')[0])))
    const fresh = broken.filter((b) => !reported.has(b.split(':')[0]))
    broken.length = 0; broken.push(...fresh)
    if (broken.length) add({ type: 'interface_drift', severity: 'high', who: [who(by)], title: `${by.member} 改了 ${sig.name}() 的参数后，仓库里现有的 ${broken.length} 处调用会出错`, evidence: { function: `${sig.file} :: ${sig.name}`, old: `(${sig.oldParams.join(', ')})`, new: `(${sig.params.join(', ')})`, calls: broken.slice(0, 8) }, action: `${by.member} 一起改掉这些调用，或给新参数加默认值；合并前跑一遍相关脚本` })
  }
  const pk = {}
  for (const s of snaps) for (const [n, v] of Object.entries(s.env?.packages || {})) if (v) (pk[n] ||= {})[who(s)] = v
  for (const [n, m] of Object.entries(pk)) if (new Set(Object.values(m)).size > 1) add({ type: 'env_mismatch', severity: 'medium', who: Object.keys(m), title: `${n} 版本不一致：${Object.entries(m).map(([k, v]) => `${k}=${v}`).join('，')}`, evidence: m, action: '在 requirements 里固定版本，或在结果里注明' })
  // results made from code that others cannot reproduce, or from code that has since changed
  const repros = snaps.flatMap((s) => s.repros || [])
  const heads = snaps.map((s) => s.repo.head).filter((h) => h && hasCommit(repo, h))
  const latest = heads.length ? heads.reduce((a, b) => (git(repo, ['merge-base', '--is-ancestor', a, b], { allowFail: true }) !== null ? b : a)) : null
  for (const r of runs) {
    const rp = repros.filter((x) => x.run === r.id && x.with_patch)
    const ok = rp.find((x) => x.status === 'reproduced'), bad = rp.find((x) => x.status === 'differs')
    if (bad) add({ type: 'irreproducible', severity: 'high', who: [`${r.member}@${r.host}`, `${bad.by}@${bad.host}`], title: `${bad.by}@${bad.host} 按出生证明重跑实验 ${r.id}，结果和原来不同`, evidence: { cmd: r.cmd.join(' '), outputs: (bad.outputs || []).filter((o) => !o.same).map((o) => `${o.path}${o.values_differ != null ? `（${o.values_differ} 个数值不同）` : ''}`) }, action: '对一下环境、数据和随机种子；弄清之前不要引用这份结果' })
    else if (r.code?.dirty) add({ type: 'irreproducible', severity: ok ? 'info' : 'medium', who: [r._by], title: ok ? `实验 ${r.id} 用的是未提交的代码，但 ${ok.by}@${ok.host} 已经按出生证明里的补丁复现一致` : `实验 ${r.id} 是用未提交的代码跑的`, evidence: { cmd: r.cmd.join(' '), head: short(r.code.head), dirty_files: r.code.dirty_files, patch: r.code.patch_embedded ? '随出生证明保存' : r.code.patch_file, reproduced: ok ? `${ok.by}@${ok.host} ${String(ok.time).slice(0, 16)}` : undefined }, action: ok ? '结果可信；这份代码改动最好还是提交推送' : r.code.patch_embedded ? '补丁已随出生证明（.provenance.json）保存，任何一台机器都能用 collab reproduce <证明文件> 复现；最好还是提交推送' : '把改动提交推送（补丁只存在本机），否则别人复现不出这个结果' })
    const ownerSnap = snaps.find((s) => s.member === r.member && s.host === r.host)
    const script = (r.cmd[1] || '').replace(/^\.\//, '')
    const editedAfter = ownerSnap && (ownerSnap.dirty || []).find((u) => u.file === script)
    if (editedAfter && !(r.code?.dirty_files || []).includes(script)) add({ type: 'stale_result', severity: 'medium', who: [r._by], title: `实验 ${r.id} 跑完以后，${r.member} 又改了 ${script}（未提交）`, evidence: { run_code: short(r.code?.head), latest: '工作区', changed: [`${script} :: ${editedAfter.units.join(', ')}`] }, action: '结果对应的是改动前的代码；改动定下来后重跑，或在记录里注明' })
    if (latest && r.code?.head && hasCommit(repo, r.code.head) && r.code.head !== latest && git(repo, ['merge-base', '--is-ancestor', r.code.head, latest], { allowFail: true }) !== null) {
      const changed = (git(repo, ['diff', '--name-only', r.code.head, latest], { allowFail: true }) || '').split('\n').filter(Boolean)
      const deps = [r.cmd[1], ...(r.inputs || []).map((x) => x.path)].filter(Boolean).map((p) => p.replace(/^\.\//, ''))
      const hit = changed.filter((f) => deps.some((d) => d === f || d.endsWith('/' + f) || f.endsWith('/' + d)))
      if (hit.length) add({ type: 'stale_result', severity: 'high', who: [r._by], title: `实验 ${r.id} 的结果用的是旧代码：之后 ${hit.join('、')} 又改过`, evidence: { run_code: short(r.code.head), latest: short(latest), changed: hit }, action: '确认改动是否影响结果；影响就重跑，不影响就在记录里注明' })
    }
  }
  const order = { high: 0, medium: 1, info: 2 }
  F.sort((x, y) => order[x.severity] - order[y.severity])
  return { repo: path.basename(repo), time: new Date().toISOString(), members: snaps.map((s) => ({ who: who(s), member: s.member, host: s.host, virtual: !!s.virtual, time: s.time, branch: s.repo.branch, head: short(s.repo.head), ahead: s.repo.ahead, behind: s.repo.behind, lastFetch: s.repo.lastFetch, dirty: (s.dirty || []).length, unpushed: (s.unpushed || []).length, untracked: (s.untracked || []).length, runs: (s.runs || []).length, claims: (s.claims || []).filter((c) => c.status !== 'done').map((c) => c.goal) })), findings: F }
}

// Retrospective mode: every remote branch becomes a virtual member (its main author), with the
// work it carries relative to the base branch. Shows what collided in the team's real history.
export function branchSnapshots(repo, base = 'origin/main') {
  const out = []
  for (const b of remoteBranches(repo)) {
    if (b.name === base) continue
    const mb = mergeBase(repo, base, b.name)
    if (!mb || mb === b.sha) continue
    const authors = (git(repo, ['log', '--format=%an', `${mb}..${b.name}`], { allowFail: true }) || '').split('\n').filter(Boolean)
    const top = Object.entries(authors.reduce((m, a) => ((m[a] = (m[a] || 0) + 1), m), {})).sort((x, y) => y[1] - x[1])
    out.push({ schema: 'team-ledger/snapshot@1', virtual: true, member: top.map(([a]) => a).join('+') || b.author, host: b.name, time: b.date, repo: { branch: b.name, head: b.sha }, branchUnits: unitsBetween(repo, mb, b.name), dirty: [], unpushed: [], unpushedUnits: [], untracked: [], runs: [], claims: [], interface: { signatureChanges: [], calls: [] } })
  }
  return out
}

// The findings that concern one person (they are named in `who`), most urgent first.
export function mine(board, member) {
  const me = (w) => String(w).split('@')[0].split('+').includes(member)
  return board.findings.filter((f) => f.who.some(me))
}

export function statusText(board, member, host) {
  const F = mine(board, member)
  // another machine of my own is someone else's view of this work too: only my own machine is "me"
  const others = board.members.filter((m) => !m.virtual && !(m.member === member && (host == null || m.host === host)))
  const head = `${member}：${F.filter((f) => f.severity === 'high').length} 条需要处理，${F.filter((f) => f.severity === 'medium').length} 条请看一眼（参与比较的其他机器/队友快照 ${others.length} 份：${others.map((m) => `${m.member}@${m.host} ${m.time.slice(0, 16).replace('T', ' ')}`).join('，') || '无，先 collab sync 或 collab import'}）`
  const lines = F.slice(0, 20).map((f) => `${f.severity === 'high' ? '[需要处理]' : f.severity === 'info' ? '[提示]' : '[请看]'} ${f.title}\n    → ${f.action}`)
  return [head, ...lines, F.length > 20 ? `…另有 ${F.length - 20} 条，见 collab board` : ''].filter(Boolean).join('\n')
}
