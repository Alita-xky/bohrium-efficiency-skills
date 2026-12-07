// The workbench: one self-contained HTML page per run. Every item shows where it is in
// the paper, what was checked, and the evidence; the author marks each one
// (fixed / keep + reason) and exports those decisions as JSON for the next run.
import path from 'node:path'

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const loc = (file, line) => (file ? `${esc(path.basename(file))}:${line ?? ''}` : '')

const LEVEL = {
  red: ['error', 'mismatch', 'contradicted', 'quote_not_in_source', 'stale', 'source_missing', 'address_gone', 'needs_record', 'secret', 'identity', 'claim_not_significant', 'star_not_significant', 'missing_star', 'test_missing'],
  amber: ['warn', 'partly', 'not_found', 'ambiguous', 'no_source', 'review', 'no_text', 'unchecked', 'significant_without_test', 'not_addressed', 'ok_file_changed'],
  green: ['ok', 'supported', 'bound', 'recorded', 'model_disclosed'],
}
const level = (s) => (LEVEL.red.includes(s) ? 'red' : LEVEL.amber.includes(s) ? 'amber' : LEVEL.green.includes(s) ? 'green' : 'grey')

const ZH = {
  ok: '通过', error: '错误', warn: '有出入', info: '提示', supported: '支持', partly: '部分支持', not_found: '原文未提及', contradicted: '与原文相反',
  quote_not_in_source: '引文对不上原文', no_text: '无原文', unchecked: '未核对', bound: '已对上出处', ambiguous: '待确认', no_source: '无出处', design: '设计参数',
  reference: '编号', mismatch: '数对不上', stale: '已过期', ok_file_changed: '文件变了但数没变', source_missing: '出处文件不见了', address_gone: '出处字段不见了', needs_record: '缺记录',
  recorded: '有记录', model_disclosed: '已写明由模型完成', review: '请人看', secret: '密钥', identity: '身份信息', claim_not_significant: '不显著却当差异',
  significant_without_test: '说显著无检验', star_not_significant: '星号不成立', missing_star: '漏标星号', test_missing: '找不到检验', not_addressed: '多重比较未讨论', stars_ok: '星号一致', error_: '出错',
}
const chip = (s) => `<span class="chip ${level(s)}">${esc(ZH[s] || s)}</span>`

function item(id, status, head, body) {
  return `<article class="item lv-${level(status)}" data-id="${esc(id)}" data-level="${level(status)}">
<header>${chip(status)}<span class="where">${head}</span></header>
<div class="body">${body}</div>
<footer><select class="decision"><option value="">未处理</option><option value="accept">采纳，待改</option><option value="fixed">已修改</option><option value="keep">保留不改</option><option value="wrong">工具判错了</option></select>
<input class="note" placeholder="备注：怎么改的 / 为什么不改"></footer></article>`
}

function refsSection(sec) {
  return sec.items.map((r) => item(`ref:${r.key}`, r.status, `${esc(r.key)} <small>bib 第 ${r.line} 行${r.cited === false ? ' · 正文未引用' : ''}</small>`,
    `<div class="t">${esc(r.title)}</div>
${r.match ? `<div class="ev">查到：<a href="${esc(r.match.url)}" target="_blank">${esc(r.match.source)} ${esc(r.match.id || '')}</a> ${esc(r.match.title || '')}${r.match.year ? ` (${r.match.year})` : ''}</div>` : ''}
${r.published ? `<div class="ev">正式发表：${esc(r.published.venue)} ${esc(r.published.year || '')}</div>` : ''}
${r.issues.map((i) => `<div class="iss ${esc(i.level)}">${chip(i.level)} ${esc(i.msg)}${i.bib && i.found && i.level !== 'info' ? `<div class="diff"><div>文献：${esc(i.bib)}</div><div>原文：${esc(i.found)}</div></div>` : ''}</div>`).join('')}`)).join('') +
    (sec.cited_but_missing?.length ? item('ref:missing', 'error', '正文引用了、文献库里没有', esc(sec.cited_but_missing.join(', '))) : '')
}

function supportSection(sec) {
  return sec.items.map((r) => item(`sup:${r.key}:${r.sentence_id}`, r.verdict, `${loc(r.file, r.line)} · [${esc(r.key)}] <small>${esc(r.scope === 'abstract+fulltext' ? '摘要+全文段落' : r.scope === 'webpage' ? '网页正文' : '仅摘要')}</small>`,
    `<blockquote>${esc(r.sentence)}</blockquote>
${r.claim ? `<div class="ev">本句说原文：${esc(r.claim)}</div>` : ''}
${r.quote ? `<div class="quote">原文：“${esc(r.quote)}” <a href="${esc(r.source_url)}" target="_blank">打开原文</a></div>` : r.model_quote ? `<div class="quote bad">模型给的引文（原文里找不到）：“${esc(r.model_quote)}”</div>` : ''}
<div class="why">${esc(r.why)}</div>`)).join('')
}

function numbersSection(sec) {
  const shown = sec.items.filter((t) => !['reference', 'design'].includes(t.status))
  const hidden = sec.items.length - shown.length
  const stale = (sec.stale || []).filter((s) => s.status !== 'ok').map((s) => item(`stale:${s.id}`, s.status, `过期检查 · ${esc(s.id)}`,
    `<blockquote>${esc(s.sentence)}</blockquote><div class="ev">稿子写 <b>${esc(s.shown)}</b>；出处 ${esc(path.basename(s.evidence.file))} :: ${esc(s.evidence.addr)} 原来是 ${esc(s.evidence.value)}，现在是 <b>${esc(s.now?.value ?? '—')}</b>${s.should_print != null ? `，应写成 <b>${esc(s.should_print)}</b>` : ''}</div>`)).join('')
  return stale + shown.map((t) => item(`num:${t.id}`, t.status, `${loc(t.file, t.line)} · <b>${esc(t.shown)}</b> <small>${esc(t.kind === 'table-row' ? `${t.row || ''} / ${t.col || ''}${t.part ? ` / ${t.part}` : ''}` : t.label || '')}</small>`,
    `${t.kind === 'prose' ? `<blockquote>${esc(t.sentence)}</blockquote>` : ''}
${t.evidence ? `<div class="ev">出处：${esc(path.basename(t.evidence.file))}${t.evidence.mtime ? `<small>（${esc(String(t.evidence.mtime).slice(0, 10))}）</small>` : ''} :: <code>${esc(t.evidence.addr)}</code> = ${esc(t.evidence.value)}${t.evidence.how === '×100' ? '（×100）' : ''} <small>${t.by === 'model' ? '模型从候选中选定，程序已核对取整' : '规则匹配'}</small>${t.also ? `<div class="sub">同值也见：${esc(t.also.join('；'))}</div>` : ''}</div>` : ''}
${t.status === 'ambiguous' && t.candidates ? `<div class="ev">候选：${t.candidates.slice(0, 5).map((c) => `<code>${esc(path.basename(c.file))}::${esc(c.addr)}=${esc(c.value)}</code>`).join(' ')}</div>` : ''}
${t.status === 'mismatch' ? `<div class="why">最可能的出处 ${esc(path.basename(t.near.file))} :: <code>${esc(t.near.addr)}</code> = ${esc(t.near.value)}，应印成 <b>${esc(t.near.prints)}</b>，稿子写 ${esc(t.shown)}</div>` : ''}
${t.status === 'no_source' ? `<div class="why">结果文件里没有能印成 ${esc(t.shown)} 且含义对得上的值${t.n_coincidences ? `（仅有 ${t.n_coincidences} 处数字巧合）` : ''}。请补存产生它的统计文件，或注明来源。</div>` : ''}
${t.why ? `<div class="why">${esc(t.why)}</div>` : ''}`)).join('') + (hidden ? `<p class="muted">另有 ${hidden} 个数是设计参数或图表编号，不需要出处（见 ledger.json）。</p>` : '')
}

function compareSection(sec) {
  const m = sec.multiplicity
  return sec.prose.map((p) => item(`cmp:${p.sentence_id}`, p.status, loc(p.file, p.line), `<blockquote>${esc(p.sentence)}</blockquote><div class="why">${esc(p.msg)}</div>`)).join('') +
    sec.stars.filter((s) => s.status !== 'ok').map((s) => item(`cmp:${s.id}`, s.status, `表格 ${esc(s.row)} / ${esc(s.col)} = ${esc(s.shown)}`, `<div class="why">${esc(s.msg)}</div>${s.addr ? `<div class="ev"><code>${esc(s.addr)}</code></div>` : ''}`)).join('') +
    `<p class="muted">星号核对：${sec.stars.filter((s) => s.status === 'ok').length} 个单元格的星号与检验一致，${sec.stars.filter((s) => s.status !== 'ok').length} 个不一致。${esc(m.msg)}（共 ${m.p_values_reported} 个 p 值）</p>`
}

function processSection(sec) {
  return sec.items.map((c) => item(`proc:${c.sentence_id}`, c.status, `${loc(c.file, c.line)} · ${esc((c.cues || []).join('、'))}`,
    `<blockquote>${esc(c.sentence)}</blockquote><div class="ev">谁做的：<b>${esc({ human: '人', model: '模型', both: '人和模型', unclear: '没写清', unchecked: '未判断' }[c.actor] || c.actor)}</b>${c.task ? ` · ${esc(c.task)}` : ''}${c.scale ? ` · ${esc(c.scale)}` : ''}</div>
${c.record ? `<div class="ev">记录：${esc(c.record)}</div>` : c.record_needed ? `<div class="why">需要的记录：${esc(c.record_needed)}</div>` : ''}`)).join('')
}

function packageSection(sec) {
  const groups = {}
  for (const f of sec.findings) (groups[`${f.severity}|${f.kind}`] ||= []).push(f)
  return Object.entries(groups).map(([k, fs], i) => {
    const [sev, kind] = k.split('|')
    return item(`pkg:${sev}:${kind}`, sev, `${esc(kind)} <small>${fs.length} 处</small>`,
      `<ul class="hits">${fs.slice(0, 12).map((f) => `<li><code>${esc(f.where)}${f.line ? `:${f.line}` : ''}</code> ${esc(f.match)}${f.context ? ` <span class="muted">— ${esc(f.context)}</span>` : ''}</li>`).join('')}${fs.length > 12 ? `<li class="muted">… 另有 ${fs.length - 12} 处（见 ledger.json）</li>` : ''}</ul>`)
  }).join('') + `<p class="muted">共检查 ${sec.files} 个文件。</p>`
}

const SECTIONS = [
  ['refs', '参考文献', refsSection], ['support', '引用支持', supportSection], ['numbers', '数字出处', numbersSection],
  ['compare', '比较与显著性', compareSection], ['process', '过程说法', processSection], ['package', '投稿包', packageSection],
]

export function renderHtml(L, decisions = {}) {
  const tabs = SECTIONS.filter(([k]) => L.sections[k])
  const red = (k) => { const c = L.counts[k] || {}; return Object.entries(typeof c === 'object' ? c : {}).filter(([s]) => level(s) === 'red').reduce((a, [, n]) => a + (+n || 0), 0) }
  const amber = (k) => { const c = L.counts[k] || {}; return Object.entries(typeof c === 'object' ? c : {}).filter(([s]) => level(s) === 'amber').reduce((a, [, n]) => a + (+n || 0), 0) }
  const first = (tabs.find(([k]) => red(k) > 0) || tabs.find(([k]) => amber(k) > 0) || tabs[0] || [''])[0]
  return `<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>论断台账 · ${esc(path.basename(L.paper))}</title>
<style>
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e2dc;--red:#b42318;--redbg:#fdecea;--amber:#9a6700;--amberbg:#fff4d6;--green:#1a7f37;--greenbg:#e7f5ea;--grey:#57606a;--greybg:#eef0f2;--accent:#1f4e8c}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1d;--ink:#ecebe7;--muted:#a09f99;--line:#34332f;--redbg:#3a1714;--amberbg:#3a2c0b;--greenbg:#12301b;--greybg:#2a2c2f;--red:#ff8a80;--amber:#f0c14b;--green:#7ee2a0;--grey:#b0b8c0;--accent:#8ab4f8}}
*{box-sizing:border-box}a{color:var(--accent)}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"PingFang SC","Noto Sans CJK SC",sans-serif}
main{max-width:1040px;margin:0 auto;padding:20px 16px 80px}h1{font-size:20px;margin:0 0 4px}.meta{color:var(--muted);font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;cursor:pointer}.card b{font-size:22px}.card .n{display:flex;gap:10px;font-size:12px;color:var(--muted)}
.card .r{color:var(--red)}.card .a{color:var(--amber)}
nav{display:flex;gap:6px;flex-wrap:wrap;position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:2;border-bottom:1px solid var(--line)}
nav button{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:4px 12px;cursor:pointer;font:inherit}nav button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
.filters{margin:10px 0;display:flex;gap:12px;flex-wrap:wrap;color:var(--muted);font-size:13px}
section{display:none}section.on{display:block}
.item{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line);border-radius:8px;margin:8px 0;padding:10px 12px}
.lv-red{border-left-color:var(--red)}.lv-amber{border-left-color:var(--amber)}.lv-green{border-left-color:var(--green)}
.item header{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.where small{color:var(--muted)}
.chip{font-size:12px;border-radius:4px;padding:1px 6px;white-space:nowrap}.chip.red{background:var(--redbg);color:var(--red)}.chip.amber{background:var(--amberbg);color:var(--amber)}.chip.green{background:var(--greenbg);color:var(--green)}.chip.grey{background:var(--greybg);color:var(--grey)}
blockquote{margin:6px 0;padding:4px 10px;border-left:3px solid var(--line);color:var(--ink);background:var(--bg)}
.ev,.why,.quote,.iss{margin:4px 0}.why{color:var(--muted)}.quote{background:var(--greenbg);padding:4px 8px;border-radius:4px}.quote.bad{background:var(--redbg)}
.diff{font-size:12px;color:var(--muted);margin-left:8px}code{font:12px ui-monospace,Menlo,monospace;background:var(--bg);padding:0 3px;border-radius:3px;word-break:break-all}
.item footer{display:flex;gap:8px;margin-top:6px}.item footer select,.item footer input{font:inherit;font-size:12px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink);padding:2px 6px}.item footer input{flex:1;min-width:0}
.item.done{opacity:.55}.muted{color:var(--muted);font-size:12px}.hits{margin:4px 0;padding-left:18px}.sub{font-size:12px;color:var(--muted)}
.bar{position:fixed;bottom:0;left:0;right:0;background:var(--card);border-top:1px solid var(--line);padding:8px 16px;display:flex;gap:10px;justify-content:center;align-items:center;font-size:13px}
.bar button{font:inherit;border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:6px;padding:3px 12px;cursor:pointer}
</style></head><body><main>
<h1>论断台账：${esc(path.basename(L.paper))}</h1>
<div class="meta">${esc(L.created)}${L.kept_from ? `（本次只重跑部分检查，其余沿用 ${esc(L.kept_from)} 的结果）` : ''} · 模型 ${esc(L.model)}${L.model_calls ? `（${L.model_calls.n} 次调用，缓存 ${L.model_calls.cached} 次）` : ''} · 用时 ${L.seconds}s · 每条判断都附出处，红色=需要处理，黄色=请看一眼</div>
<div class="cards">${tabs.map(([k, name]) => `<div class="card" data-go="${k}"><div>${name}</div><b>${red(k)}</b><div class="n"><span class="r">需要处理 ${red(k)}</span><span class="a">请看 ${amber(k)}</span></div></div>`).join('')}</div>
<nav>${tabs.map(([k, name]) => `<button data-go="${k}" class="${k === first ? 'on' : ''}">${name}</button>`).join('')}</nav>
<div class="filters"><label><input type="checkbox" id="hideGreen" checked> 隐藏已通过</label><label><input type="checkbox" id="hideDone"> 隐藏已处理</label></div>
${tabs.map(([k, , fn]) => `<section id="s-${k}" class="${k === first ? 'on' : ''}">${fn(L.sections[k])}<p class="empty muted">这一项没有需要处理的条目（已通过的条目被隐藏，取消勾选“隐藏已通过”可查看）。</p></section>`).join('')}
</main>
<div class="bar"><span id="prog"></span><button id="export">导出处理记录</button></div>
<script>
const KEY='claim-ledger:'+${JSON.stringify(path.basename(L.paper))};
const SAVED=${JSON.stringify(decisions).replace(/</g, '\\u003c')};
let D={};try{D=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}
for(const k in SAVED){if(!D[k]||(SAVED[k].at||'')>(D[k].at||''))D[k]=SAVED[k]}
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(D))}catch(e){}};
const go=k=>{document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id==='s-'+k));document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.go===k))};
document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go));
const items=[...document.querySelectorAll('.item')];
function refresh(){const hg=document.getElementById('hideGreen').checked,hd=document.getElementById('hideDone').checked;let need=0,done=0;
items.forEach(el=>{const d=D[el.dataset.id]||{};const isDone=!!d.decision;el.classList.toggle('done',isDone);
el.style.display=(hg&&(el.dataset.level==='green'||el.dataset.level==='grey'))||(hd&&isDone)?'none':'';
if(el.dataset.level==='red'||el.dataset.level==='amber'){need++;if(isDone)done++}});
document.getElementById('prog').textContent='已处理 '+done+' / '+need+' 条需要看的';
document.querySelectorAll('section').forEach(sec=>{const vis=[...sec.querySelectorAll('.item')].some(el=>el.style.display!=='none');sec.querySelector('.empty').style.display=vis?'none':''})}
items.forEach(el=>{const d=D[el.dataset.id]||{};const s=el.querySelector('.decision'),n=el.querySelector('.note');s.value=d.decision||'';n.value=d.note||'';
s.onchange=n.oninput=()=>{D[el.dataset.id]={decision:s.value,note:n.value,at:new Date().toISOString()};save();refresh()}});
['hideGreen','hideDone'].forEach(id=>document.getElementById(id).onchange=refresh);
document.getElementById('export').onclick=()=>{const b=new Blob([JSON.stringify(D,null,1)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='decisions.json';a.click()};
refresh();
</script></body></html>`
}

export function renderMd(L) {
  const c = L.counts
  const lines = [`# 论断台账：${path.basename(L.paper)}`, '', `${L.created} · 模型 ${L.model} · 用时 ${L.seconds}s`, '']
  const fmt = (o) => Object.entries(o || {}).map(([k, v]) => `${ZH[k] || k} ${typeof v === 'object' ? JSON.stringify(v) : v}`).join('，')
  if (c.refs) lines.push(`- 参考文献：${fmt(c.refs)}`)
  if (c.support) lines.push(`- 引用支持：${fmt(c.support)}`)
  if (c.numbers) lines.push(`- 数字出处：${fmt(c.numbers)}`)
  if (c.stale) lines.push(`- 过期检查：${fmt(c.stale)}`)
  if (c.compare) lines.push(`- 比较与显著性：${fmt(c.compare)}`)
  if (c.process) lines.push(`- 过程说法：${fmt(c.process)}`)
  if (c.package) lines.push(`- 投稿包：${fmt(c.package)}`)
  lines.push('', '详细内容与出处见 report.html（可逐条标记处理结果）和 ledger.json。')
  return lines.join('\n')
}
