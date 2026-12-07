import os from 'node:os'
// The team board: one self-contained HTML page. Status of every person/machine, then the four
// kinds of trouble, each with evidence, a suggested action, and a field for who handles it.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

export const GROUPS = [
  ['dup', '重复劳动', ['duplicate_run', 'near_duplicate_run', 'claim_overlap', 'claim_vs_work', 'stale_claim']],
  ['par', '并行改动', ['parallel', 'merge_conflict']],
  ['ver', '版本没对齐', ['outdated_copy', 'behind', 'result_drift', 'unknown_version', 'unshared', 'stale_result', 'irreproducible']],
  ['fit', '拼不到一起', ['merge_break', 'interface_drift', 'env_mismatch', 'doc_inconsistency', 'language_drift', 'data_drift', 'duplicate_impl', 'check_unavailable']],
]
const SEV = { high: ['red', '需要处理'], medium: ['amber', '请看一眼'], info: ['grey', '提示'] }

// Replace real names (people, machines, personal branch names) with neutral labels, and home
// folders in paths (/Users/<name>/..., ~/...) with ~.
export function anonymize(obj, map) {
  const keys = Object.keys(map).sort((a, b) => b.length - a.length)
  const re = keys.length ? new RegExp(keys.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'g') : null
  const str = (v) => (re ? v.replace(re, (m) => map[m]) : v).replace(/\/(?:Users|home)\/[^/\s'"]+/g, '~')
  const walk = (v) => (typeof v === 'string' ? str(v) : Array.isArray(v) ? v.map(walk) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [walk(k), walk(x)])) : v)
  return walk(obj)
}

// Every person the board names: members, and commit authors that git history brings in
// (someone who never ran collab can still appear as the author of a commit or a file).
export function autoAnonymizeMap(board, extra = {}) {
  const map = { ...extra }
  let p = 0, h = 0
  const L = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
  // labels already on the board (a demo member called 成员A) are never handed out again
  const taken = new Set([...board.members.flatMap((m) => String(m.member).split('+')), ...Object.values(map)])
  const next = () => { let l; do { l = `成员${L[p] || p + 1}`; p++ } while (taken.has(l)); taken.add(l); return l }
  const label = (name) => { name = String(name).trim(); if (name.length >= 2 && !(name in map) && !Object.values(map).includes(name) && !/^(成员|模拟|机器)/.test(name)) map[name] = next() }
  for (const m of board.members) {
    for (const name of String(m.member).split('+')) label(name)
    if (!m.virtual && !(m.host in map)) map[m.host] = `机器${++h}`
  }
  // the local account name also turns up inside paths that are not under the home folder
  // (temp folders, merge messages such as "Merge branch 'x' of <tmp>")
  const me = (() => { try { return os.userInfo().username } catch { return '' } })()
  if (me.length >= 3 && !(me in map)) map[me] = 'user'
  for (const f of board.findings || []) {
    for (const w of f.who || []) for (const n of String(w).split('@')[0].split('+')) label(n)
    for (const c of f.evidence?.commits || []) if (c.author) label(c.author)
    for (const n of Array.isArray(f.evidence?.by) ? f.evidence.by : []) if (typeof n === 'string' && !n.includes('@')) label(n)
  }
  return map
}

function evidenceHtml(f) {
  const e = f.evidence || {}
  const parts = []
  if (e.commits) parts.push(`<div class="ev">缺的提交：<ul>${e.commits.map((c) => `<li><code>${esc(c.sha)}</code> ${esc(c.author || '')} ${esc(c.date || '')} — ${esc(c.subject)}${c.files?.length ? ` <span class="muted">(${esc(c.files.join(', '))})</span>` : ''}</li>`).join('')}</ul></div>`)
  if (e.drift) parts.push(`<div class="ev">数字差异：<ul>${e.drift.map((d) => `<li><code>${esc(d.file)}</code>：${[d.value && `${d.value} 个数值不同`, d.added && `新增 ${d.added} 个`, d.removed && `删去 ${d.removed} 个`, (d.precision + d.format) && `${d.precision + d.format} 个只差小数位/写法`].filter(Boolean).join('，')}${d.examples?.length ? `<div class="sub">例：${d.examples.slice(0, 4).map((x) => `第 ${x.line} 行 ${esc(x.yours)} → ${esc(x.theirs)}`).join('；')}</div>` : ''}</li>`).join('')}</ul></div>`)
  if (e.file && (e.units_a || e.units_b)) parts.push(`<div class="ev"><code>${esc(e.file)}</code><div class="sub">一方改动：${esc((e.units_a || []).join(', ') || '（整文件）')} · ${esc((e.where_a || []).join('/'))}</div><div class="sub">另一方改动：${esc((e.units_b || []).join(', ') || '（整文件）')} · ${esc((e.where_b || []).join('/'))}</div></div>`)
  if (e.files && !e.file) parts.push(`<div class="ev">文件：${e.files.map((x) => `<code>${esc(x)}</code>`).join(' ')}</div>`)
  if (e.dirty) parts.push(`<div class="ev">未提交：${e.dirty.slice(0, 12).map((x) => `<code>${esc(x)}</code>`).join(' ') || '无'}${e.unpushed?.length ? `<div class="sub">未推送：${esc(e.unpushed.join('；'))}</div>` : ''}${e.untracked?.length ? `<div class="sub">未入库：${esc(e.untracked.join(', '))}</div>` : ''}</div>`)
  if (e.runs) parts.push(`<div class="ev"><code>${esc(e.cmd)}</code><ul>${e.runs.map((r) => `<li>${esc(r.by)} · 代码 ${esc(r.code)}${r.dirty ? '（含未提交改动）' : ''} · ${esc(r.started)}</li>`).join('')}</ul></div>`)
  if (e.a && e.b) parts.push(`<div class="ev"><code>${esc(e.a)}</code><br><code>${esc(e.b)}</code><div class="sub">不同之处：${esc(e.differs.join(' '))}</div></div>`)
  if (f.type === 'duplicate_impl') parts.push(`<div class="ev">${e.function ? `函数 <code>${esc(e.function)}()</code>：` : ''}<code>${esc(e.fileA)}</code> 与 <code>${esc(e.fileB)}</code>${e.similarity != null ? `（文件名相似度 ${e.similarity}）` : ''}</div>`)
  if (f.type === 'data_drift') parts.push(`<div class="ev">数据目录 <code>${esc(e.root)}/</code>${e.differ?.length ? `<div class="sub">内容不同：${esc(e.differ.join('；'))}</div>` : ''}${e.onlyA?.length ? `<div class="sub">只在 ${esc(e.hostA)}：${esc(e.onlyA.join('，'))}</div>` : ''}${e.onlyB?.length ? `<div class="sub">只在 ${esc(e.hostB)}：${esc(e.onlyB.join('，'))}</div>` : ''}</div>`)
  if (f.type === 'interface_drift' && e.function) parts.push(`<div class="ev"><code>${esc(e.function)}</code> 参数 ${esc(e.old)} → ${esc(e.new)}<div class="sub">旧式调用：${esc(e.calls.join('；'))}</div></div>`)
  if (e.goal_similarity != null) parts.push(`<div class="ev">目标相似度 ${e.goal_similarity}${e.files?.length ? `；重叠文件：${esc(e.files.join(', '))}` : ''}</div>`)
  if (e.changed && e.run_code) parts.push(`<div class="ev">实验代码 <code>${esc(e.run_code)}</code>，现在 <code>${esc(e.latest)}</code>；之后改过：${esc(e.changed.join(', '))}</div>`)
  if (e.patch) parts.push(`<div class="ev">命令 <code>${esc(e.cmd)}</code><div class="sub">未提交改动：${esc((e.dirty_files || []).join(', '))}（补丁 <code>${esc(e.patch)}</code>）</div></div>`)
  if (e.places) parts.push(`<div class="ev"><ul>${e.places.map((x) => `<li>${esc(x)}</li>`).join('')}</ul><div class="sub">版本 ${esc(e.version)}</div></div>`)
  if (f.type === 'env_mismatch') parts.push(`<div class="ev">${Object.entries(e).map(([k, v]) => `${esc(k)} = <code>${esc(v)}</code>`).join('；')}</div>`)
  return parts.join('')
}

export function renderBoard(board, decisions = {}) {
  const items = (keys) => board.findings.filter((f) => keys.includes(f.type))
  const count = (keys, sev) => items(keys).filter((f) => f.severity === sev).length
  const first = (GROUPS.find(([, , k]) => count(k, 'high')) || GROUPS.find(([, , k]) => items(k).length) || GROUPS[0])[0]
  const todo = {}
  for (const f of board.findings) if (f.severity !== 'info') for (const w of f.who.slice(0, 1)) (todo[w.split('@')[0]] ||= []).push(f)
  const memberRows = board.members.map((m) => `<tr${m.virtual ? ' class="virt"' : ''}><td>${esc(m.member)}</td><td>${esc(m.host)}${m.virtual ? ' <span class="muted">（分支回溯）</span>' : ''}</td><td><code>${esc(m.branch)}</code> <code>${esc(m.head)}</code></td><td>${m.behind ? `<b class="r">落后 ${m.behind}</b>` : m.virtual ? '' : '最新'}${m.ahead ? ` · 领先 ${m.ahead}` : ''}</td><td>${m.virtual ? '' : `${m.dirty} 未提交 · ${m.unpushed} 未推送 · ${m.untracked} 未入库`}</td><td>${m.runs || ''}</td><td>${esc((m.claims || []).join('；'))}</td></tr>`).join('')
  const card = (f) => {
    const [lv, zh] = SEV[f.severity] || SEV.info
    return `<article class="item lv-${lv}" data-id="${esc(f.key || f.id)}" data-oldid="${esc(f.id)}" data-level="${lv}"><header><span class="chip ${lv}">${zh}</span><span>${esc(f.title)}</span></header>${evidenceHtml(f)}<div class="act">建议：${esc(f.action)}</div><footer><input class="owner" placeholder="谁来处理"><select class="decision"><option value="">未处理</option><option value="done">已处理</option><option value="ok">没问题（有意为之）</option><option value="wrong">看板判错了</option></select><input class="note" placeholder="怎么处理的"></footer></article>`
  }
  return `<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>协作台账 · ${esc(board.repo)}</title>
<style>
:root{--bg:#f6f6f3;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e3e1db;--red:#b42318;--redbg:#fdecea;--amber:#9a6700;--amberbg:#fff4d6;--grey:#57606a;--greybg:#eef0f2;--accent:#1f4e8c}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1d;--ink:#ecebe7;--muted:#a09f99;--line:#34332f;--red:#ff8a80;--redbg:#3a1714;--amber:#f0c14b;--amberbg:#3a2c0b;--grey:#b0b8c0;--greybg:#2a2c2f;--accent:#8ab4f8}}
*{box-sizing:border-box}a{color:var(--accent)}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"PingFang SC","Noto Sans CJK SC",sans-serif}
main{max-width:1080px;margin:0 auto;padding:20px 16px 80px}h1{font-size:20px;margin:0}h2{font-size:15px;margin:22px 0 8px}.meta,.muted{color:var(--muted);font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;cursor:pointer}.card b{font-size:22px}.r{color:var(--red)}.a{color:var(--amber)}
.tw{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}tr.virt td{color:var(--muted)}
nav{display:flex;gap:6px;flex-wrap:wrap;position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:2;border-bottom:1px solid var(--line)}nav button{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:4px 12px;cursor:pointer;font:inherit}nav button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
section{display:none}section.on{display:block}.item{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line);border-radius:8px;margin:8px 0;padding:10px 12px}.lv-red{border-left-color:var(--red)}.lv-amber{border-left-color:var(--amber)}
.item header{display:flex;gap:8px;align-items:flex-start}.chip{font-size:12px;border-radius:4px;padding:1px 6px;white-space:nowrap}.chip.red{background:var(--redbg);color:var(--red)}.chip.amber{background:var(--amberbg);color:var(--amber)}.chip.grey{background:var(--greybg);color:var(--grey)}
.ev{margin:6px 0}.ev ul{margin:2px 0;padding-left:18px}.sub{font-size:12px;color:var(--muted)}.act{margin-top:6px;padding:4px 8px;background:var(--bg);border-radius:4px}code{font:12px ui-monospace,Menlo,monospace;background:var(--bg);padding:0 3px;border-radius:3px;word-break:break-all}
.item footer{display:flex;gap:8px;margin-top:6px;flex-wrap:wrap}.item footer input,.item footer select{font:inherit;font-size:12px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink);padding:2px 6px}.item footer .note{flex:1;min-width:140px}.item.done{opacity:.55}
.todo{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px}.todo li{margin:2px 0}
.bar{position:fixed;bottom:0;left:0;right:0;background:var(--card);border-top:1px solid var(--line);padding:8px 16px;display:flex;gap:10px;justify-content:center;align-items:center;font-size:13px}.bar button{font:inherit;border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:6px;padding:3px 12px;cursor:pointer}
</style></head><body><main>
<h1>协作台账：${esc(board.repo)}</h1>
<div class="meta">${esc(board.time)} · ${board.members.filter((m) => !m.virtual).length} 份工作快照${board.members.some((m) => m.virtual) ? ` + ${board.members.filter((m) => m.virtual).length} 条分支回溯` : ''} · 红色=需要处理，黄色=请看一眼</div>
<div class="cards">${GROUPS.map(([k, name, keys]) => `<div class="card" data-go="${k}"><div>${name}</div><b>${items(keys).length}</b><div class="muted"><span class="r">需要处理 ${count(keys, 'high')}</span> · <span class="a">请看 ${count(keys, 'medium')}</span></div></div>`).join('')}</div>
<h2>全组现在的状态</h2><div class="tw"><table><tr><th>成员</th><th>机器</th><th>分支 / 版本</th><th>与远端</th><th>别人看不到的工作</th><th>盖章实验</th><th>认领的任务</th></tr>${memberRows}</table></div>
<h2>每人待办</h2><div class="todo"><ul>${Object.entries(todo).map(([m, fs]) => `<li><b>${esc(m)}</b>：${fs.slice(0, 4).map((f) => esc(f.action)).join('；')}${fs.length > 4 ? `；另 ${fs.length - 4} 条` : ''}</li>`).join('') || '<li>暂无</li>'}</ul></div>
<h2>问题清单</h2>
<nav>${GROUPS.map(([k, name]) => `<button data-go="${k}" class="${k === first ? 'on' : ''}">${name}（${items(GROUPS.find((g) => g[0] === k)[2]).length}）</button>`).join('')}</nav>
${GROUPS.map(([k, , keys]) => `<section id="s-${k}" class="${k === first ? 'on' : ''}">${items(keys).map(card).join('') || '<p class="muted">这一类没有发现问题。</p>'}</section>`).join('')}
</main><div class="bar"><span id="prog"></span><button id="export">导出处理记录</button></div>
<script>
const KEY='team-ledger:'+${JSON.stringify(board.repo)};const SAVED=${JSON.stringify(decisions).replace(/</g, '\\u003c')};
let D={};try{D=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}for(const k in SAVED){if(!D[k]||(SAVED[k].at||'')>(D[k].at||''))D[k]=SAVED[k]}
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(D))}catch(e){}};
const go=k=>{document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id==='s-'+k));document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.go===k))};
document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go));
const items=[...document.querySelectorAll('.item')];
function refresh(){let need=0,done=0;items.forEach(el=>{const d=D[el.dataset.id]||D[el.dataset.oldid]||{};el.classList.toggle('done',!!d.decision);if(el.dataset.level!=='grey'){need++;if(d.decision)done++}});document.getElementById('prog').textContent='已处理 '+done+' / '+need}
items.forEach(el=>{const d=D[el.dataset.id]||D[el.dataset.oldid]||{};const o=el.querySelector('.owner'),s=el.querySelector('.decision'),n=el.querySelector('.note');o.value=d.owner||'';s.value=d.decision||'';n.value=d.note||'';o.oninput=s.onchange=n.oninput=()=>{D[el.dataset.id]={owner:o.value,decision:s.value,note:n.value,at:new Date().toISOString()};save();refresh()}});
document.getElementById('export').onclick=()=>{const b=new Blob([JSON.stringify(D,null,1)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='team-decisions.json';a.click()};refresh();
</script></body></html>`
}
