// Check every bibliography entry against public records (arXiv, Crossref, DBLP):
// does the paper exist, and do title / authors / year / venue match?
import { authors, cleanTitle, arxivId, deaccent } from './bib.mjs'
import { cachedFetch } from './net.mjs'
import { pool } from './llm.mjs'

const norm = (s = '') => String(s?.text ?? s ?? '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim()

export function titleSim(a, b) {
  const A = new Set(norm(a).split(' ')), B = new Set(norm(b).split(' '))
  if (!A.size || !B.size) return 0
  let inter = 0
  for (const w of A) if (B.has(w)) inter++
  return inter / Math.max(A.size, B.size)
}

const lastName = (s) => norm(s).split(' ').pop()

function xmlAll(xml, tag) { return [...xml.matchAll(new RegExp(`<${tag}[^>]*>([\\s\\S]*?)</${tag}>`, 'g'))].map((m) => m[1].replace(/\s+/g, ' ').trim()) }

function parseArxivFeed(xml) {
  return xml.split('<entry>').slice(1).map((e) => {
    const id = (xmlAll(e, 'id')[0] || '').replace(/^.*abs\//, '').replace(/v\d+$/, '')
    return {
      source: 'arXiv', id, url: `https://arxiv.org/abs/${id}`,
      title: xmlAll(e, 'title')[0] || '',
      authors: xmlAll(e, 'name'),
      year: +(xmlAll(e, 'published')[0] || '').slice(0, 4) || null,
      abstract: xmlAll(e, 'summary')[0] || '',
      venue: xmlAll(e, 'arxiv:journal_ref')[0] || '',
      doi: xmlAll(e, 'arxiv:doi')[0] || '',
    }
  }).filter((r) => r.id && !/^Error$/i.test(r.title))
}

async function arxivById(id, opt) {
  const xml = await cachedFetch(`https://export.arxiv.org/api/query?id_list=${id}&max_results=1`, { ...opt, text: true, minGapMs: 3000 })
  return xml ? parseArxivFeed(xml)[0] || null : null
}

async function arxivByTitle(title, opt) {
  const STOP = new Set('a an and the of for in on to from with by via at is are as its into how what when why do does can we our your their under over towards toward'.split(' '))
  const q = norm(title).split(' ').filter((w) => w.length > 1 && !STOP.has(w)).slice(0, 7).map((w) => `ti:${w}`).join('+AND+')
  if (!q) return []
  const xml = await cachedFetch(`https://export.arxiv.org/api/query?search_query=${q}&max_results=5`, { ...opt, text: true, minGapMs: 3000 })
  return xml ? parseArxivFeed(xml) : []
}

async function crossrefByTitle(title, opt) {
  const d = await cachedFetch(`https://api.crossref.org/works?rows=5&query.bibliographic=${encodeURIComponent(title)}`, opt)
  return (d?.message?.items || []).map((it) => ({
    source: 'Crossref', id: it.DOI, url: `https://doi.org/${it.DOI}`,
    title: (it.title || [''])[0], authors: (it.author || []).map((a) => `${a.given || ''} ${a.family || ''}`.trim()),
    year: (it.issued?.['date-parts']?.[0]?.[0]) || null, venue: (it['container-title'] || [''])[0] || it.publisher || '', abstract: (it.abstract || '').replace(/<[^>]+>/g, ' '),
    doi: it.DOI,
  }))
}

async function dblpByTitle(title, opt) {
  const d = await cachedFetch(`https://dblp.org/search/publ/api?format=json&h=5&q=${encodeURIComponent(title)}`, opt)
  const hits = d?.result?.hits?.hit || []
  return hits.map((h) => h.info).map((x) => ({
    source: 'DBLP', id: x.key, url: x.ee || x.url,
    title: (x.title || '').replace(/\.$/, ''), authors: [].concat(x.authors?.author || []).map((a) => (a.text || a).replace(/\s\d{4}$/, '')),
    year: +x.year || null, venue: x.venue || '', abstract: '', doi: x.doi || '', type: x.type,
  }))
}

async function openreviewByTitle(title, opt) {
  const d = await cachedFetch(`https://api2.openreview.net/notes/search?limit=5&term=${encodeURIComponent(title)}`, opt)
  return (d?.notes || []).filter((n) => n.content?.title?.value).map((n) => ({
    source: 'OpenReview', id: n.forum, url: `https://openreview.net/forum?id=${n.forum}`,
    title: n.content.title.value, authors: n.content.authors?.value || [], anonymous: !n.content.authors?.value,
    year: n.cdate ? new Date(n.cdate).getFullYear() : null, venue: n.content.venue?.value || '', abstract: n.content.abstract?.value || '', doi: '',
  }))
}

// A web page cited as @misc{..., howpublished = {\url{...}}}: check the page answers and carries the title.
async function checkWeb(entry, url, opt) {
  const html = await cachedFetch(url, { ...opt, text: true })
  const title = cleanTitle(entry.fields.title || '')
  if (!html) return { level: 'warn', msg: `网址打不开（可能已失效，或拒绝程序访问）：${url}`, bib: url, found: '' }
  const text = html.replace(/<script[\s\S]*?<\/script>/g, ' ').replace(/<[^>]+>/g, ' ')
  const sim = titleSim(title, (text.match(/[^.\n]{0,200}/g) || []).find((seg) => titleSim(title, seg) > 0.7) || '')
  const pageTitle = (html.match(/<title[^>]*>([^<]*)<\/title>/i) || [])[1] || ''
  if (sim < 0.7) return { level: 'warn', msg: '网页能打开，但页面里没找到这个标题', bib: title, found: pageTitle.trim() }
  return null
}

// Compare one bib entry with one public record and list concrete differences.
export function compare(entry, rec) {
  const issues = []
  const bt = cleanTitle(entry.fields.title)
  const sim = titleSim(bt, rec.title)
  if (sim < 0.999) {
    if (sim < 0.6) issues.push({ field: 'title', level: 'error', msg: '标题与查到的论文不是同一篇', bib: bt, found: rec.title })
    else issues.push({ field: 'title', level: 'warn', msg: '标题有出入', bib: bt, found: rec.title })
  }
  const ba = authors(entry.fields.author)
  const etal = ba.some((a) => a.etal)
  const bl = ba.filter((a) => !a.etal).map((a) => lastName(a.last))
  const rl = rec.authors.map(lastName)
  if (rec.anonymous) issues.push({ field: 'author', level: 'info', msg: `${rec.source} 上作者匿名（${rec.venue}），作者未能核对` })
  if (rl.length) {
    const missing = rl.filter((n) => !bl.includes(n))
    const extra = bl.filter((n) => !rl.includes(n))
    if (extra.length) issues.push({ field: 'author', level: 'error', msg: `文献里有、原文作者里没有：${extra.join(', ')}`, bib: deaccent(entry.fields.author).replace(/[{}]/g, ''), found: rec.authors.join('; ') })
    if (missing.length && !etal) {
      const few = missing.length <= 2 && !extra.length
      issues.push({ field: 'author', level: few ? 'warn' : 'error', msg: `漏了作者：${missing.join(', ')}（原文 ${rl.length} 人，文献 ${bl.length} 人${few && rec.source === 'arXiv' ? '；对照的是 arXiv 最新版，若引用的是早期版本，作者可能确实不同' : ''}）`, bib: deaccent(entry.fields.author).replace(/[{}]/g, ''), found: rec.authors.join('; ') })
    }
    else if (!extra.length && !missing.length && bl.join() !== rl.join()) issues.push({ field: 'author', level: 'warn', msg: '作者顺序和原文不同', bib: deaccent(entry.fields.author).replace(/[{}]/g, ''), found: rec.authors.join('; ') })
  }
  const by = +entry.fields.year || null
  if (by && rec.year && by !== rec.year) issues.push({ field: 'year', level: rec.source === 'arXiv' && by > rec.year ? 'info' : 'warn', msg: `年份 ${by}，查到 ${rec.year}（${rec.source}）`, bib: String(by), found: String(rec.year) })
  return { sim, issues }
}

// Look one entry up and return a verdict with the evidence used.
export async function checkEntry(entry, opt = {}) {
  const title = cleanTitle(entry.fields.title || '')
  const aid = arxivId(entry)
  const venueText = [entry.fields.journal, entry.fields.booktitle, entry.fields.howpublished, entry.fields.note].filter(Boolean).join(' ')
  const url = entry.fields.url || (venueText.match(/\\url\{([^}]+)\}/) || [])[1]
  if (!aid && url && !/arxiv|doi\.org|openreview/i.test(url) && /documentation|docs|blog|website|accessed|online/i.test(venueText + ' ' + entry.type)) {
    // a paper that merely carries a link is still a paper: look the title up first
    if (title.length > 15) {
      const found = (await Promise.all([dblpByTitle(title, opt), crossrefByTitle(title, opt), arxivByTitle(title, opt)])).flat()
      if (found.some((r) => titleSim(title, r.title) >= 0.9)) { const e2 = { ...entry, fields: { ...entry.fields, howpublished: '', url: '' } }; const r = await checkEntry(e2, opt); r.url = url; return r }
    }
    const issue = await checkWeb(entry, url, opt)
    return { key: entry.key, line: entry.line, title, arxiv: null, kind: 'web', status: issue ? issue.level : 'ok', issues: issue ? [issue] : [], match: { source: 'web', url, title }, published: null }
  }
  const cands = []
  let byId = null
  if (aid) { byId = await arxivById(aid, opt); if (byId) cands.push(byId) }
  if (!byId || titleSim(title, byId.title) < 0.9) {
    const found = await Promise.all([arxivByTitle(title, opt), dblpByTitle(title, opt), crossrefByTitle(title, opt), openreviewByTitle(title, opt)])
    for (const f of found) cands.push(...f)
  } else {
    cands.push(...await dblpByTitle(title, opt)) // published version, if any
  }
  const scored = cands.filter(Boolean).map((r) => ({ rec: r, ...compare(entry, r) })).sort((a, b) => b.sim - a.sim)
  const best = scored[0]
  const result = { key: entry.key, line: entry.line, title, arxiv: aid, status: 'ok', issues: [], match: null, published: null }
  if (aid && byId && titleSim(title, byId.title) < 0.6) {
    // same paper with a wrong title, or a wrong id? decide by the authors
    const bl = authors(entry.fields.author).filter((a) => !a.etal).map((a) => lastName(a.last))
    const rl = byId.authors.map(lastName)
    const shared = bl.filter((n) => rl.includes(n)).length
    const sameAuthors = bl.length && shared / bl.length >= 0.7
    result.status = 'error'
    if (sameAuthors) {
      const v1 = await arxivById(`${aid}v1`, opt)
      if (v1 && titleSim(title, v1.title) >= 0.9) {
        result.status = 'ok'
        result.issues.push({ field: 'version', level: 'info', msg: `与 arXiv 第一版标题一致；最新版标题已改为：${byId.title}`, bib: title, found: byId.title })
        result.match = { source: 'arXiv', id: byId.id, url: byId.url, title: byId.title, authors: byId.authors, year: byId.year, venue: byId.venue, abstract: byId.abstract }
        return result
      }
      result.issues.push({ field: 'title', level: 'error', msg: `标题写错了：arXiv ${aid} 的作者与文献一致，但原文标题不同`, bib: title, found: byId.title })
      result.match = { source: 'arXiv', id: byId.id, url: byId.url, title: byId.title, authors: byId.authors, year: byId.year, venue: byId.venue, abstract: byId.abstract }
      return result
    }
    result.issues.push({ field: 'arxiv', level: 'error', msg: `arXiv 编号 ${aid} 指向另一篇论文（${byId.authors.slice(0, 2).join(', ')} 等）`, bib: title, found: byId.title })
  }
  if (!best || best.sim < 0.6) {
    result.status = 'error'
    result.issues.push({ field: 'exists', level: 'error', msg: '在 arXiv、DBLP、Crossref、OpenReview 都没查到这篇论文，需要人工确认是否存在', bib: title, found: best ? best.rec.title : '' })
    return result
  }
  // Prefer the arXiv record for authors/abstract when titles match; note a published venue from DBLP.
  const top = scored.filter((s) => s.sim >= 0.9)
  const ax = top.find((s) => s.rec.source === 'arXiv') || best
  // a similar title by different people is another paper, not a list of author errors
  {
    const bl = authors(entry.fields.author).filter((a) => !a.etal).map((a) => lastName(a.last))
    const rl = (ax.rec.authors || []).map(lastName)
    const shared = bl.filter((n) => rl.includes(n)).length
    if (bl.length >= 2 && rl.length >= 2 && shared / Math.min(bl.length, rl.length) < 0.3 && ax.sim < 0.95) {
      result.status = 'warn'
      result.issues.push({ field: 'exists', level: 'warn', msg: '没查到确切匹配：最接近的是一篇标题相近、作者不同的论文，请人工确认这条文献', bib: title, found: `${ax.rec.title} — ${(ax.rec.authors || []).slice(0, 3).join(', ')}` })
      return result
    }
  }
  result.match = { source: ax.rec.source, id: ax.rec.id, url: ax.rec.url, title: ax.rec.title, authors: ax.rec.authors, year: ax.rec.year, venue: ax.rec.venue, abstract: ax.rec.abstract }
  let issues = ax.issues
  // arXiv author lists and titles change between versions: compare with version 1 before calling it an error
  if (ax.rec.source === 'arXiv' && issues.some((i) => i.field === 'author' || i.field === 'title')) {
    const v1 = await arxivById(`${ax.rec.id}v1`, opt)
    if (v1) {
      const c1 = compare(entry, { ...v1, source: 'arXiv' })
      const bad = (list) => list.filter((i) => i.field === 'author' || i.field === 'title').length
      if (bad(c1.issues) < bad(issues)) {
        issues = [...c1.issues, { field: 'version', level: 'info', msg: `与 arXiv 第一版一致；最新版的${issues.some((i) => i.field === 'title') ? '标题或' : ''}作者有变化（现为 ${ax.rec.authors.length} 人）` }]
      }
    }
  }
  result.issues.push(...issues)
  const pub = top.find((s) => s.rec.source !== 'arXiv' && !/corr|arxiv/i.test(s.rec.venue) && s.rec.type !== 'Informal and Other Publications')
  const bibVenue = [entry.fields.journal, entry.fields.booktitle, entry.fields.howpublished].filter(Boolean).join(' ')
  if (pub) {
    result.published = { source: pub.rec.source, venue: pub.rec.venue, year: pub.rec.year, url: pub.rec.url }
    if (/arxiv|preprint/i.test(bibVenue)) result.issues.push({ field: 'venue', level: 'info', msg: `已正式发表：${pub.rec.venue} ${pub.rec.year || ''}，文献仍写预印本`, bib: bibVenue, found: pub.rec.venue })
  }
  const lv = result.issues.map((i) => i.level)
  result.status = lv.includes('error') ? 'error' : lv.includes('warn') ? 'warn' : 'ok'
  return result
}

export async function checkBib(entries, usedKeys, opt = {}) {
  const out = new Array(entries.length)
  // several entries at once; each host still gets its own polite queue (see net.mjs)
  await pool(entries, opt.concurrency || 4, async (e, i) => {
    const r = await checkEntry(e, opt)
    r.cited = usedKeys ? usedKeys.has(e.key) : null
    out[i] = r
    opt.onProgress?.(r)
  })
  return out
}
