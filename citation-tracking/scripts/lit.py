#!/usr/bin/env python3
"""lit.py — source-bound literature search over the materials a case provides.

Python 3.8+, standard library only. Every record keeps the file and the exact place it came from;
nothing enters the result that is not in a source file (or in a saved live API response).

  start   --case case.json [--task task.md] [--materials DIR] --work W --out O
          inventory + parse + dedup + citation graph + library state; writes a PARTIAL result.json at once
  search  --plan plan.json            multi-round concept search, BM25 + coverage, round-by-round gain
  expand  [--top 20]                  terms frequent in current top hits but absent from the plan
  chase   [--seeds DOI,...] [--depth 1]   backward/forward citation tracking from seeds
  live    --crossref Q | --europepmc Q    optional, only if the case allows network; raw replies saved
  result  [--judgments j.json]        final result.json (+ result.md, evidence.csv) filling the contract
  check                               every result traces to a source file; contract complete
"""
import argparse, csv, html, json, math, os, re, shutil, subprocess, sys, time, unicodedata, urllib.parse, urllib.request, zlib
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import citegraph  # noqa: E402

API_ERRORS = []  # saved replies that are errors (rate limit, permission, server), not data
LISTS = []  # citation / reference lists seen while parsing: anchor, kind, reported total, provided
PREPRINT_PREFIX = ('10.1101/', '10.48550/', '10.21203/', '10.20944/', '10.31234/', '10.31219/', '10.2139/ssrn', '10.36227/', '10.22541/', '10.21203/rs')
STOP = set('a an the of in on for and or to with by from at as is are was were be been this that these those its it into vs versus via using use based study patients patient effect effects among between within without'.split())


# ----------------------------------------------------------------------------- normalisation
def norm_doi(s):
    if not s:
        return None
    s = str(s).strip()
    s = re.sub(r'^(https?://(dx\.)?doi\.org/|doi:\s*|DOI:\s*)', '', s, flags=re.I)
    m = re.search(r'10\.\d{4,9}/\S+', s)
    if not m:
        return None
    return m.group(0).rstrip('.,;)]}>"\'').lower()


def strip_tags(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


def norm_title(s):
    s = unicodedata.normalize('NFKD', strip_tags(s or '')).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def tokens(s):
    return [t for t in re.findall(r'[a-z0-9]+', norm_title(s)) if t not in STOP and len(t) > 1]


def jacc(a, b):
    A, B = set(tokens(a)), set(tokens(b))
    return len(A & B) / len(A | B) if A and B else 0.0


def year_of(*cands):
    for c in cands:
        if isinstance(c, dict):
            for k in ('published-print', 'published-online', 'issued', 'published', 'created'):
                dp = (c.get(k) or {}).get('date-parts') if isinstance(c.get(k), dict) else None
                if dp and dp[0] and dp[0][0]:
                    return int(dp[0][0])
        elif c not in (None, ''):
            m = re.search(r'(19|20)\d\d', str(c))
            if m:
                return int(m.group(0))
    return None


def first(x):
    if isinstance(x, list):
        return x[0] if x else None
    return x


# ----------------------------------------------------------------------------- parsers (one per source shape)
def rec(src_type, file, pointer, **kw):
    raw_doi = kw.get('doi')
    r = {'source_type': src_type, 'file': file, 'pointer': pointer, 'doi': norm_doi(kw.pop('doi', None)), 'doi_raw': raw_doi, 'pmid': kw.pop('pmid', None),
         'pmcid': kw.pop('pmcid', None), 'title': strip_tags(kw.pop('title', '') or ''), 'authors': kw.pop('authors', []) or [],
         'year': kw.pop('year', None), 'venue': strip_tags(kw.pop('venue', '') or ''), 'type': kw.pop('type', None),
         'abstract': strip_tags(kw.pop('abstract', '') or ''), 'keywords': kw.pop('keywords', []) or [], 'cited_by': kw.pop('cited_by', None),
         'references': kw.pop('references', []) or [], 'url': kw.pop('url', None), 'notes': kw.pop('notes', [])}
    r.update(kw)
    return r


def crossref_item(m, file, ptr):
    authors = [', '.join(x for x in (a.get('family'), a.get('given')) if x) or a.get('name', '') for a in m.get('author', []) or []]
    refs = []
    for i, x in enumerate(m.get('reference', []) or []):
        refs.append({'doi': norm_doi(x.get('DOI')), 'text': x.get('unstructured') or x.get('article-title') or x.get('journal-title'), 'pointer': f'{ptr}.reference[{i}]',
                     'title': x.get('article-title'), 'author': x.get('author'), 'year': x.get('year'), 'venue': x.get('journal-title') or x.get('series-title') or x.get('volume-title'),
                     'asserted': x.get('doi-asserted-by'), 'unstructured': x.get('unstructured')})
    notes = []
    for u in m.get('update-to', []) or []:
        notes.append(f'update-to {u.get("type")}: {u.get("DOI")}')
    if any('retract' in str(u.get('type', '')).lower() for u in m.get('update-to', []) or []) or 'retract' in str(first(m.get('title')) or '').lower()[:40]:
        notes.append('retraction-related record')
    return rec('crossref', file, ptr, doi=m.get('DOI'), title=first(m.get('title')), authors=authors, year=year_of(m), venue=first(m.get('container-title')),
               type=m.get('type'), abstract=m.get('abstract'), keywords=m.get('subject') or [], cited_by=m.get('is-referenced-by-count'),
               references=refs, url=m.get('URL'), notes=notes)


def epmc_item(x, file, ptr):
    if x.get('authorList', {}).get('author'):
        authors = [a.get('fullName') or ', '.join(v for v in (a.get('lastName'), a.get('firstName')) if v) for a in x['authorList']['author']]
    else:
        authors = [a.strip() for a in (x.get('authorString') or '').rstrip('.').split(',') if a.strip()]
    kw = (x.get('keywordList') or {}).get('keyword') or []
    mesh = [h.get('descriptorName') for h in ((x.get('meshHeadingList') or {}).get('meshHeading') or []) if h.get('descriptorName')]
    ptypes = (x.get('pubTypeList') or {}).get('pubType') or []
    venue = x.get('journalTitle') or ((x.get('journalInfo') or {}).get('journal') or {}).get('title') or x.get('bookOrReportDetails', {}).get('publisher')
    return rec('europepmc', file, ptr, doi=x.get('doi'), pmid=x.get('pmid'), pmcid=x.get('pmcid'), title=x.get('title'), authors=authors,
               year=year_of(x.get('pubYear'), x.get('firstPublicationDate')), venue=venue, type=', '.join(ptypes) or x.get('pubType'),
               abstract=x.get('abstractText'), keywords=list(kw) + mesh, cited_by=x.get('citedByCount'),
               notes=(['preprint (EuropePMC source PPR)'] if x.get('source') == 'PPR' else []) + (['retraction notice'] if any('retract' in str(p).lower() for p in ptypes) else []),
               epmc_id=f'{x.get("source")}:{x.get("id")}' if x.get('id') else None)


def openalex_item(x, file, ptr):
    authors = [((a.get('author') or {}).get('display_name')) for a in x.get('authorships', []) or []]
    venue = (((x.get('primary_location') or {}).get('source')) or {}).get('display_name')
    inv = x.get('abstract_inverted_index')
    abstract = ' '.join(w for w, _ in sorted(((w, p) for w, ps in inv.items() for p in ps), key=lambda t: t[1])) if isinstance(inv, dict) else None
    return rec('openalex', file, ptr, doi=x.get('doi'), title=x.get('title') or x.get('display_name'), authors=[a for a in authors if a], year=x.get('publication_year'),
               venue=venue, type=x.get('type'), abstract=abstract, cited_by=x.get('cited_by_count'),
               references=[{'doi': None, 'openalex': r, 'pointer': f'{ptr}.referenced_works[{i}]'} for i, r in enumerate(x.get('referenced_works') or [])],
               openalex_id=x.get('id'))


def s2_item(x, file, ptr):
    ext = x.get('externalIds') or {}
    return rec('semanticscholar', file, ptr, doi=ext.get('DOI') or x.get('doi'), pmid=ext.get('PubMed'), title=x.get('title'),
               authors=[a.get('name') for a in x.get('authors') or [] if a.get('name')], year=x.get('year'), venue=x.get('venue'),
               abstract=x.get('abstract'), cited_by=x.get('citationCount'), s2_id=x.get('paperId'))


def generic_item(x, file, ptr):
    g = lambda *ks: next((x[k] for k in ks if k in x and x[k] not in (None, '')), None)
    au = g('authors', 'author', 'Authors', 'creator')
    if isinstance(au, str):
        au = [a.strip() for a in re.split(r';|\band\b', au) if a.strip()]
    elif isinstance(au, list):
        au = [a if isinstance(a, str) else ', '.join(v for v in (a.get('family'), a.get('given')) if v) or a.get('name', '') for a in au]
    state = g('status', 'state', 'import_status', 'imported', 'import_state')
    return rec('json', file, ptr, import_state=state if isinstance(state, (str, int, bool)) else None, doi=g('doi', 'DOI', 'Doi'), pmid=g('pmid', 'PMID'), title=g('title', 'Title', 'article_title'), authors=au or [],
               year=year_of(g('year', 'Year', 'publication_year', 'pubYear', 'date', 'published')), venue=g('journal', 'venue', 'container-title', 'journalTitle', 'source'),
               abstract=g('abstract', 'Abstract', 'abstractText'), type=g('type', 'pubType'))


def oa_id(x):
    m = re.search(r'(W\d{4,})', str(x or ''))
    return f'OA:{m.group(1)}' if m else None


EDGE_FROM = ['citing', 'citing_doi', 'citing_id', 'citing_paper', 'citer', 'source_doi', 'from_doi', 'source_id', 'source', 'src', 'from', 'paper_id', 'paper', 'article']
EDGE_TO = ['cited', 'cited_doi', 'cited_id', 'cited_paper', 'citee', 'target_doi', 'to_doi', 'target_id', 'target', 'dst', 'to', 'referenced', 'reference_doi', 'reference', 'ref']
ID_LIKE = re.compile(r'10\.\d{4,9}/|^W\d{4,}$|openalex\.org/W|^(?:PMID:?\s*)?\d{6,9}$|^PMC\d+$|^[0-9a-f]{40}$|arxiv|^(?:S2|OA|MED|PMC|GRAPH):', re.I)


def edge_keys(x, sample=None):
    """the two columns of an edge record, by a fixed priority (citing before source, cited before reference);
    a column whose value is not an identifier (e.g. source = "crossref") is skipped"""
    keys = {str(k).lower(): k for k in x}
    ok = lambda k: sample is None or ID_LIKE.search(str(sample.get(k, '')).strip())
    a = next((keys[c] for c in EDGE_FROM if c in keys and ok(keys[c])), None)
    b = next((keys[c] for c in EDGE_TO if c in keys and ok(keys[c]) and keys[c] != a), None)
    return (a, b) if a and b else None


def id_or_doi(v):
    """an endpoint as DOI when it is one, else a namespaced id (OpenAlex, PMID, S2, arXiv, graph node)"""
    if v is None:
        return None, None
    if isinstance(v, dict):
        v = v.get('doi') or v.get('DOI') or v.get('id') or v.get('paperId')
    d = norm_doi(v)
    if d:
        return d, None
    sv = str(v).strip()
    if sv.startswith(('S2:', 'OA:', 'MED:', 'PMC:', 'PPR:', 'GRAPH:', 'S2FILE:')):
        return None, sv
    if oa_id(sv) and 'openalex' in sv.lower() or re.fullmatch(r'W\d{4,}', sv):
        return None, oa_id(sv)
    if re.fullmatch(r'(?:PMID:?\s*)?\d{6,9}', sv, re.I):
        return None, 'MED:' + re.sub(r'\D', '', sv)
    if re.fullmatch(r'[0-9a-f]{40}', sv):
        return None, 'S2:' + sv
    m = re.search(r'(?:arxiv[:/ ]?)(\d{4}\.\d{4,5})', sv, re.I)
    if m:
        return '10.48550/arxiv.' + m.group(1), None
    return None, 'GRAPH:' + sv


def edge_rec(a, b, rel, ptr, **extra):
    da, ia = id_or_doi(a)
    db, ib = id_or_doi(b)
    e = {'from': da, 'to': db, 'kind': 'cites', 'file': rel, 'pointer': ptr}
    if ia:
        e['from_epmc'] = ia
    if ib:
        e['to_epmc'] = ib
    e.update({k: v for k, v in extra.items() if v})
    return e


ERR_TEXT = re.compile(r'too many requests|rate[ -]?limit|quota (?:exceeded|reached)|forbidden|access denied|unauthori[sz]ed|permission denied|not authori[sz]ed'
                      r'|service unavailable|bad gateway|gateway time-?out|internal server error|temporarily unavailable|captcha|请求过多|限流|无权|权限不足|拒绝访问', re.I)
DATA_KEYS = ('message', 'resultList', 'citationList', 'referenceList', 'results', 'data', 'nodes', 'edges', 'links', 'items', 'works', 'records', 'papers', 'references', 'citations')


def api_error(d):
    """A saved reply that is an error, not data (rate limit, no permission, server error): a short reason, else None."""
    if not isinstance(d, dict):
        return None
    st, code = d.get('status'), d.get('code', d.get('statusCode', d.get('status_code', d.get('http_status', d.get('errCode')))))
    has_data = any(isinstance(d.get(k), (dict, list)) and d.get(k) for k in DATA_KEYS if k != 'message') or isinstance(d.get('message'), dict) or bool(d.get('DOI') or d.get('doi') or d.get('title'))
    why = None
    if str(st).lower() in ('failed', 'fail', 'error'):
        why = f'status={st}'
    elif re.fullmatch(r'[45]\d\d', str(st or '')):
        why = f'HTTP {st}'
    elif re.fullmatch(r'[45]\d\d', str(code or '')) and not has_data:
        why = f'HTTP {code}'
    elif not has_data and any(k in d for k in ('error', 'errors', 'errorMessage', 'errMsg', 'error_message', 'fault')):
        why = 'error'
    elif not has_data and ERR_TEXT.search(json.dumps(d, ensure_ascii=False)[:3000]):
        why = 'error text'
    if not why:
        return None
    msg = d.get('message') if not isinstance(d.get('message'), dict) else None
    detail = msg or d.get('error') or d.get('errors') or d.get('errorMessage') or d.get('errMsg') or d.get('detail') or d.get('message-type') or ''
    return why + (f'：{json.dumps(detail, ensure_ascii=False)[:160]}' if detail else '')


def text_error(t):
    """A short HTML / text reply that is an error page (429, 403, captcha) rather than data."""
    head = t[:4000]
    if not re.search(r'<html|<body|<title', head, re.I) and (len(t) > 3000 or not (re.search(r'\b(401|403|429|500|502|503|504)\b', head) or ERR_TEXT.search(head[:300]))):
        return None
    if len(t) > 30000 or re.search(r'citation_(title|doi|reference)|<article|\nTY  - |^TY  - |@\w+\s*\{', head):
        return None
    m = ERR_TEXT.search(head) or re.search(r'\b(401|403|404|429|500|502|503|504)\b[^\n<]{0,40}(error|forbidden|not found|too many|unavailable)', head, re.I)
    if not m:
        return None
    ttl = re.search(r'<title>([^<]{1,120})', head, re.I)
    return (ttl.group(1).strip() if ttl else head[max(0, m.start() - 40): m.end() + 60].strip().replace('\n', ' '))[:160]


def parse_json(path, rel):
    try:
        d = json.loads(Path(path).read_text(encoding='utf-8', errors='replace'))
    except Exception as e:
        return [], [], [f'{rel}: JSON 无法解析（{str(e)[:80]}）']
    bad = api_error(d)
    if bad:
        API_ERRORS.append({'file': rel, 'reason': bad})
        return [], [], [f'{rel}: 这是接口的错误返回（{bad}），不是数据：这一来源的内容缺失，相关部分不能当作“无结果”']
    out, edges, notes = [], [], []
    msg = d.get('message') if isinstance(d, dict) else None
    if isinstance(msg, dict) and isinstance(msg.get('items'), list):
        out = [crossref_item(m, rel, f'message.items[{i}]') for i, m in enumerate(msg['items'])]
        if d.get('message', {}).get('total-results') is not None:
            notes.append(f'{rel}: Crossref 共 {msg.get("total-results")} 条命中，文件里只有 {len(out)} 条')
    elif isinstance(msg, dict) and (msg.get('DOI') or msg.get('title')):
        r = crossref_item(msg, rel, 'message')
        out = [r]
        for ref in r['references']:
            edges.append({'from': r['doi'], 'to': ref['doi'], 'to_text': ref.get('text'), 'kind': 'cites', 'file': rel, 'pointer': ref['pointer']})
            # the reference entry itself is a (partial) record of the cited paper, with its own position
            if ref['doi'] or ref.get('title'):
                out.append(rec('crossref_reference', rel, ref['pointer'], doi=ref['doi'], title=ref.get('title') or '', authors=[ref['author']] if ref.get('author') else [],
                               year=year_of(ref.get('year')), venue=ref.get('venue'), citation_text=ref.get('unstructured'),
                               notes=[f'参考文献条目（DOI 由 {ref.get("asserted") or "?"} 给出）'] if ref['doi'] else ['参考文献条目，无 DOI']))
    elif isinstance(d, dict) and isinstance(d.get('resultList'), dict):
        out = [epmc_item(x, rel, f'resultList.result[{i}]') for i, x in enumerate(d['resultList'].get('result') or [])]
        if d.get('hitCount') is not None:
            notes.append(f'{rel}: EuropePMC 共 {d.get("hitCount")} 条命中，文件里只有 {len(out)} 条')
    elif isinstance(d, dict) and (isinstance(d.get('citationList'), dict) or isinstance(d.get('referenceList'), dict)):
        req = d.get('request') or {}
        anchor = f'{req.get("source", "MED")}:{req.get("id")}' if req.get('id') else Path(rel).stem
        key, kind = ('citationList', 'citation') if 'citationList' in d else ('referenceList', 'reference')
        for i, x in enumerate(d[key].get(kind) or []):
            r = epmc_item(x, rel, f'{key}.{kind}[{i}]')
            out.append(r)
            e = {'kind': 'cites', 'file': rel, 'pointer': r['pointer']}
            # citationList: x cites the anchor; referenceList: the anchor cites x
            e.update({'from_epmc': f'{x.get("source")}:{x.get("id")}', 'from': r['doi'], 'to_epmc': anchor} if kind == 'citation' else {'from_epmc': anchor, 'to': r['doi'], 'to_epmc': f'{x.get("source")}:{x.get("id")}'})
            edges.append(e)
        if d.get('hitCount') is not None:
            notes.append(f'{rel}: EuropePMC {"被引" if kind == "citation" else "参考文献"}共 {d.get("hitCount")} 条，文件里只有 {len(out)} 条')
        LISTS.append({'file': rel, 'anchor': anchor, 'kind': kind, 'reported_total': d.get('hitCount'), 'provided': len(out)})
    elif (isinstance(d, dict) and isinstance(d.get('results'), list) and d['results'] and isinstance(d['results'][0], dict) and ('publication_year' in d['results'][0] or 'authorships' in d['results'][0])) \
            or (isinstance(d, dict) and ('authorships' in d or 'referenced_works' in d)):
        items = d['results'] if isinstance(d.get('results'), list) else [d]
        for i, x in enumerate(items):
            ptr = f'results[{i}]' if isinstance(d.get('results'), list) else '$'
            r = openalex_item(x, rel, ptr)
            out.append(r)
            for j, ref in enumerate(x.get('referenced_works') or []):
                edges.append({'from': r['doi'], 'from_epmc': oa_id(x.get('id')), 'to_epmc': oa_id(ref), 'kind': 'cites', 'file': rel, 'pointer': f'{ptr}.referenced_works[{j}]'})
    elif isinstance(d, dict) and isinstance(d.get('data'), list) and d['data'] and isinstance(d['data'][0], dict) and any(k in d['data'][0] for k in ('citedPaper', 'citingPaper')):
        # Semantic Scholar /paper/{id}/references or /citations: the article itself is named only in the request,
        # so it is read from the file name (a DOI or a 40-hex paper id), otherwise left for an explicit --alias
        stem = Path(rel).stem
        anc_doi = norm_doi(stem.replace('_', '/', 1)) if stem.startswith('10.') else None
        m = re.search(r'[0-9a-f]{40}', stem)
        anchor = anc_doi or ('S2:' + m.group(0) if m else 'S2FILE:' + stem)
        kind = 'reference' if 'citedPaper' in d['data'][0] else 'citation'
        for i, x in enumerate(d['data']):
            pp = x.get('citedPaper') or x.get('citingPaper') or {}
            r = s2_item(pp, rel, f'data[{i}]')
            out.append(r)
            ctx = {'contexts': (x.get('contexts') or [])[:3], 'intents': x.get('intents') or [], 'influential': x.get('isInfluential')}
            other = r['doi'] or ('S2:' + pp['paperId'] if pp.get('paperId') else None)
            a, b = (anchor, other) if kind == 'reference' else (other, anchor)
            edges.append(edge_rec(a, b, rel, f'data[{i}]', **ctx))
        LISTS.append({'file': rel, 'anchor': anchor, 'kind': kind, 'reported_total': d.get('total'), 'provided': len(d['data'])})
    elif isinstance(d, dict) and isinstance(d.get('data'), list) and d['data'] and isinstance(d['data'][0], dict) and ('paperId' in d['data'][0] or 'externalIds' in d['data'][0]):
        out = [s2_item(x, rel, f'data[{i}]') for i, x in enumerate(d['data'])]
    elif isinstance(d, dict) and isinstance(d.get('nodes'), list) and isinstance(d.get('edges', d.get('links')), list):
        # node-link graph (networkx / D3 style): node ids may be DOIs or private ids; attributes give the record
        ekey = 'edges' if isinstance(d.get('edges'), list) else 'links'
        idmap = {}
        for i, nd in enumerate(d['nodes']):
            if not isinstance(nd, dict):
                continue
            nid = nd.get('id', nd.get('key', i))
            doi = norm_doi(nd.get('doi') or nd.get('DOI')) or norm_doi(nid)
            idmap[str(nid)] = doi or nid
            if any(k in nd for k in ('title', 'doi', 'DOI', 'label')):
                r = generic_item({**nd, 'title': nd.get('title') or nd.get('label')}, rel, f'nodes[{i}]')
                if not r['doi']:
                    r['graph_id'] = 'GRAPH:' + str(nid)
                out.append(r)
        rev = 0
        for i, ed in enumerate(d[ekey]):
            if not isinstance(ed, dict):
                continue
            ks = (('source', 'target') if 'source' in ed and 'target' in ed else None) or edge_keys(ed)
            if not ks:
                continue
            a, b = idmap.get(str(ed[ks[0]]), ed[ks[0]]), idmap.get(str(ed[ks[1]]), ed[ks[1]])
            rel_t = str(ed.get('type') or ed.get('relation') or ed.get('label') or '').lower()
            if 'cited_by' in rel_t or 'is_cited' in rel_t or 'citedby' in rel_t:
                a, b = b, a
                rev += 1
            edges.append(edge_rec(a, b, rel, f'{ekey}[{i}]', relation=rel_t or None))
        notes.append(f'{rel}: 引用图（{len(d["nodes"])} 个节点、{len(d[ekey])} 条边）；边按“source 引用 target”读取' + (f'，其中 {rev} 条标为 cited_by 已反向' if rev else ''))
    else:
        items = d if isinstance(d, list) else next((v for v in (d.values() if isinstance(d, dict) else []) if isinstance(v, list) and v and isinstance(v[0], dict)), None)
        if items:
            key = '' if isinstance(d, list) else next(k for k, v in d.items() if v is items)
            for i, x in enumerate(items):
                if isinstance(x, dict) and any(k in x for k in ('title', 'Title', 'doi', 'DOI')):
                    out.append(generic_item(x, rel, f'{key}[{i}]' if key else f'[{i}]'))
                ks = edge_keys(x, x) if isinstance(x, dict) else None
                if ks:
                    edges.append(edge_rec(x[ks[0]], x[ks[1]], rel, f'{key}[{i}]' if key else f'[{i}]', context=x.get('context') or x.get('citation_context')))
        elif isinstance(d, dict) and any(k in d for k in ('title', 'doi', 'DOI')):
            out = [generic_item(d, rel, '$')]
    return out, edges, notes


def parse_ris(path, rel):
    out, cur, start = [], {}, 0
    lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    for n, line in enumerate(lines, 1):
        m = re.match(r'^([A-Z][A-Z0-9])  -\s?(.*)$', line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == 'TY':
            cur, start = {'_': []}, n
        elif tag == 'ER':
            g = lambda *ts: next((cur[t][0] for t in ts if cur.get(t)), None)
            doi = g('DO') or next((u for u in cur.get('UR', []) if 'doi' in u.lower()), None)
            out.append(rec('ris', rel, f'lines {start}-{n}', doi=doi, doi_field='DO' if g('DO') else ('UR' if doi else None), title=g('TI', 'T1'), authors=cur.get('AU', []) + cur.get('A1', []), year=year_of(g('PY', 'Y1', 'DA')),
                           venue=g('JO', 'JF', 'T2', 'JA'), abstract=g('AB', 'N2'), keywords=cur.get('KW', []), url=g('UR')))
            cur = {}
        else:
            cur.setdefault(tag, []).append(val)
    return out


def parse_bib(path, rel):
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    out = []
    for m in re.finditer(r'@(\w+)\s*\{\s*([^,]+),', text):
        start, depth, i = m.end(), 1, m.end()
        while i < len(text) and depth:
            depth += {'{': 1, '}': -1}.get(text[i], 0)
            i += 1
        body = text[start:i - 1]
        f = {k.lower(): re.sub(r'[{}]', '', v).strip() for k, v in re.findall(r'(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|"[^"]*"|\d+)', body)}
        f = {k: v.strip('"') for k, v in f.items()}
        line = text[:m.start()].count('\n') + 1
        out.append(rec('bibtex', rel, f'line {line} ({m.group(2).strip()})', doi=f.get('doi'), title=f.get('title'),
                       authors=[a.strip() for a in f.get('author', '').split(' and ') if a.strip()], year=year_of(f.get('year')),
                       venue=f.get('journal') or f.get('booktitle'), abstract=f.get('abstract'), type=m.group(1).lower(), url=f.get('url')))
    return out


def parse_table(path, rel):
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    dialect = csv.excel_tab if str(path).endswith('.tsv') or text.count('\t') > text.count(',') else csv.excel
    out, edges = [], []
    rows = list(csv.DictReader(text.splitlines(), dialect=dialect))
    if not rows:
        return out, edges
    keys = {k.lower().strip(): k for k in rows[0].keys() if k}
    pick = lambda r, *ns: next((r[keys[n]] for n in ns if n in keys and r.get(keys[n])), None)
    ks = edge_keys({k: 1 for k in rows[0].keys() if k}, rows[0])
    for i, r in enumerate(rows, 2):
        if ks and r.get(ks[0]) and r.get(ks[1]):
            edges.append(edge_rec(r[ks[0]], r[ks[1]], rel, f'row {i}', context=r.get('context') or r.get('citation_context')))
        if pick(r, 'title', 'doi'):
            out.append(rec('table', rel, f'row {i}', import_state=pick(r, 'status', 'state', 'import_status', 'imported'), doi=pick(r, 'doi'), title=pick(r, 'title'), authors=[x.strip() for x in re.split(r';', pick(r, 'authors', 'author') or '') if x.strip()],
                           year=year_of(pick(r, 'year', 'publication_year', 'date')), venue=pick(r, 'journal', 'venue', 'source_title'), abstract=pick(r, 'abstract'), pmid=pick(r, 'pmid')))
    return out, edges


def parse_xml(path, rel):
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        return [], [], [f'{rel}: XML 无法解析（{str(e)[:80]}）']
    strip = lambda t: t.split('}')[-1]
    for el in root.iter():
        el.tag = strip(el.tag)
    txt = lambda e: ' '.join(e.itertext()).strip() if e is not None else None
    out, edges = [], []
    for i, art in enumerate(root.iter('PubmedArticle')):
        ids = {a.get('IdType'): a.text for a in art.iter('ArticleId')}
        out.append(rec('pubmed_xml', rel, f'PubmedArticle[{i}]', doi=ids.get('doi'), pmid=ids.get('pubmed'), pmcid=ids.get('pmc'), title=txt(art.find('.//ArticleTitle')),
                       authors=[', '.join(x for x in (txt(a.find('LastName')), txt(a.find('ForeName'))) if x) for a in art.iter('Author')],
                       year=year_of(txt(art.find('.//PubDate'))), venue=txt(art.find('.//Journal/Title')), abstract=' '.join(txt(a) or '' for a in art.iter('AbstractText'))))
    meta = root.find('.//article-meta')
    if meta is not None:
        doi = next((a.text for a in meta.iter('article-id') if a.get('pub-id-type') == 'doi'), None)
        r = rec('jats', rel, 'article-meta', doi=doi, title=txt(meta.find('.//article-title')), authors=[', '.join(x for x in (txt(c.find('.//surname')), txt(c.find('.//given-names'))) if x) for c in meta.iter('contrib')],
                year=year_of(txt(meta.find('.//pub-date'))), venue=txt(root.find('.//journal-title')), abstract=txt(meta.find('.//abstract')))
        out.append(r)
        for j, ref in enumerate(root.iter('ref')):
            d = next((p.text for p in ref.iter('pub-id') if p.get('pub-id-type') == 'doi'), None)
            edges.append({'from': r['doi'], 'to': norm_doi(d), 'to_text': (txt(ref) or '')[:200], 'kind': 'cites', 'file': rel, 'pointer': f'ref-list/ref[{j}]'})
    return out, edges, []


def parse_html(path, rel):
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    meta = defaultdict(list)
    for m in re.finditer(r'<meta\s+[^>]*?(?:name|property)=["\']([^"\']+)["\'][^>]*?content=["\']([^"\']*)["\']', text, re.I):
        meta[m.group(1).lower()].append(html.unescape(m.group(2)))
    g = lambda *ks: next((meta[k][0] for k in ks if meta.get(k)), None)
    if not (g('citation_title', 'dc.title') or g('citation_doi')):
        return []
    page_doi = norm_doi(g('citation_doi', 'dc.identifier', 'prism.doi'))
    refs = []
    for j, c in enumerate(meta.get('citation_reference', [])):
        f = dict(re.findall(r'(citation_\w+)=([^;]+)', c))
        d = norm_doi(f.get('citation_doi')) or norm_doi(c)
        refs.append(rec('html_reference', rel, f'<meta citation_reference>[{j}]', doi=d, title=(f.get('citation_title') or '').strip(), authors=[f['citation_author'].strip()] if f.get('citation_author') else [],
                        year=year_of(f.get('citation_year') or f.get('citation_publication_date')), venue=(f.get('citation_journal_title') or '').strip(), citation_text=c[:300],
                        notes=['出版社页面的参考文献条目'], cited_in=page_doi))
    return refs + [rec('html_meta', rel, '<meta citation_*>', doi=g('citation_doi', 'dc.identifier', 'prism.doi'), title=g('citation_title', 'dc.title', 'og:title'),
                authors=meta.get('citation_author', []) or meta.get('dc.creator', []), year=year_of(g('citation_publication_date', 'citation_date', 'dc.date')),
                venue=g('citation_journal_title', 'prism.publicationname'), abstract=g('citation_abstract', 'dc.description', 'description'), url=g('citation_public_url', 'og:url'))]


def parse_pdf(path, rel):
    """No full-text reading. Only the DOIs printed in the PDF: the first one on page 1 is taken as the
    document's own DOI, later ones as cited DOIs. pdftotext when present, else inflated content streams."""
    text, how = '', ''
    if shutil.which('pdftotext'):
        try:
            text = subprocess.run(['pdftotext', '-layout', str(path), '-'], capture_output=True, text=True, timeout=60).stdout
            how = 'pdftotext'
        except Exception:
            text = ''
    if not text:
        raw = Path(path).read_bytes()
        parts = []
        for m in re.finditer(rb'stream\r?\n(.*?)\r?\nendstream', raw, re.S):
            try:
                parts.append(zlib.decompress(m.group(1)).decode('latin-1', 'ignore'))
            except Exception:
                parts.append(m.group(1).decode('latin-1', 'ignore'))
        text = '\n'.join(parts)
        how = 'raw streams'
    pages = text.split('\f') if '\f' in text else [text]
    dois = []
    for pi, pg in enumerate(pages, 1):
        for m in re.finditer(r'10\.\d{4,9}/[^\s"<>\]\)]+', pg):
            d = norm_doi(m.group(0))
            if d and d not in [x[0] for x in dois]:
                dois.append((d, pi))
    if not dois:
        return [], [], [f'{rel}: PDF 里没找到 DOI（{how}）；不解析全文']
    own, page = dois[0] if dois[0][1] == 1 else (None, None)
    recs = [rec('pdf_doi', rel, f'page {page} ({how})', doi=own, title='', notes=['DOI 取自 PDF 正文，题录需另行核对'])] if own else []
    edges = [{'from': own, 'to': d, 'kind': 'cites', 'file': rel, 'pointer': f'page {pi} ({how})'} for d, pi in dois[1:]] if own else []
    return recs, edges, [f'{rel}: PDF 不读全文，只取出 {len(dois)} 个 DOI（{how}）' + ('' if own else '；首页没有 DOI，无法确定这份文献自身是哪篇')]


def ingest(materials, files):
    recs, edges, notes, inv = [], [], [], []
    for f in files:
        p = Path(materials) / f if not os.path.isabs(f) else Path(f)
        rel = str(p.relative_to(materials)) if str(p).startswith(str(materials)) else str(p)
        if not p.exists():
            notes.append(f'{rel}: 文件不存在（case.json 里列了，但没有提供）')
            inv.append({'file': rel, 'kind': 'missing'})
            continue
        ext, kind, r, e, n = p.suffix.lower(), 'other', [], [], []
        try:
            head = p.read_bytes()[:512].lstrip()
        except OSError:
            head = b''
        if ext in ('.json', '.jsonl') or head[:1] in (b'{', b'['):
            if ext == '.jsonl':
                kind = 'jsonl'
                for i, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                    try:
                        x = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(x, dict):
                        rr, ee, _ = parse_json_obj(x, rel, f'line {i}')
                        r += rr; e += ee
            else:
                n0 = len(API_ERRORS)
                r, e, n = parse_json(p, rel)
                kind = 'api_error' if len(API_ERRORS) > n0 else (r[0]['source_type'] if r else ('graph' if e else 'json'))
        elif ext == '.ris':
            r, kind = parse_ris(p, rel), 'ris'
        elif ext in ('.bib', '.bibtex'):
            r, kind = parse_bib(p, rel), 'bibtex'
        elif ext in ('.csv', '.tsv'):
            r, e = parse_table(p, rel)
            kind = 'table'
        elif ext in ('.xml', '.nxml') or head.startswith(b'<?xml'):
            r, e, n = parse_xml(p, rel)
            kind = 'xml'
        elif ext in ('.html', '.htm', '.md', '.txt', '.dat', '') and text_error(p.read_text(encoding='utf-8', errors='replace')[:40000]):
            bad = text_error(p.read_text(encoding='utf-8', errors='replace')[:40000])
            API_ERRORS.append({'file': rel, 'reason': bad})
            kind, n = 'api_error', [f'{rel}: 这是接口或网页的错误返回（{bad}），不是数据：这一来源的内容缺失，相关部分不能当作“无结果”']
        elif ext in ('.html', '.htm'):
            r, kind = parse_html(p, rel), 'html'
            page = next((x for x in r if x['source_type'] == 'html_meta'), None)
            e = [{'from': page['doi'] if page else None, 'to': x['doi'], 'to_text': x.get('citation_text'), 'kind': 'cites', 'file': rel, 'pointer': x['pointer']} for x in r if x['source_type'] == 'html_reference']
        elif ext in ('.pdf',):
            r, e, n = parse_pdf(p, rel)
            kind = 'pdf'
        elif ext in ('.md', '.txt', '.dat', '') or ext not in ('.png', '.jpg', '.jpeg', '.gif', '.zip', '.gz'):
            # a library export often arrives as .txt: recognise RIS / BibTeX / a table by content, not by name
            t = p.read_text(encoding='utf-8', errors='replace')[:200000]
            if re.search(r'^TY  - ', t, re.M):
                r, kind = parse_ris(p, rel), 'ris'
            elif re.search(r'^\s*@\w+\s*\{[^,\n]+,', t, re.M):
                r, kind = parse_bib(p, rel), 'bibtex'
            elif re.match(r'^[^\n]*(title|doi)[^\n]*[,\t]', t[:500], re.I):
                r, e = parse_table(p, rel)
                kind = 'table'
            else:
                kind = 'text'
        inv.append({'file': rel, 'kind': kind, 'records': len(r), 'edges': len(e), 'bytes': p.stat().st_size, **({'error': API_ERRORS[-1]['reason']} if kind == 'api_error' and API_ERRORS else {})})
        recs += r; edges += e; notes += n
    for i, x in enumerate(recs):
        x['rid'] = f'R{i + 1}'
    return recs, edges, notes, inv


def parse_json_obj(x, rel, ptr):
    if 'DOI' in x and ('title' in x or 'container-title' in x):
        return [crossref_item(x, rel, ptr)], [], []
    if 'pmid' in x or 'pubYear' in x:
        return [epmc_item(x, rel, ptr)], [], []
    return [generic_item(x, rel, ptr)], [], []


# ----------------------------------------------------------------------------- dedup into works
PREF = {'crossref_reference': 11, 'html_reference': 11, 'pdf_doi': 10, 'crossref': 0, 'jats': 1, 'pubmed_xml': 2, 'europepmc': 3, 'openalex': 4, 'semanticscholar': 5, 'html_meta': 6, 'bibtex': 7, 'ris': 8, 'table': 9, 'json': 9}


def dedup(recs, library_files=()):
    parent = list(range(len(recs)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    def union(i, j):
        a, b = find(i), find(j)
        if a != b:
            parent[b] = a
    lib = [i for i, r in enumerate(recs) if r['file'] in library_files]
    by = defaultdict(list)
    for i, r in enumerate(recs):
        for k in ('doi', 'pmid', 'pmcid'):
            if r.get(k):
                by[(k, str(r[k]).lower())].append(i)
        t = norm_title(r['title'])
        if len(t) > 20:
            by[('title', t)].append(i)
    for (k, _), idx in by.items():
        for j in idx[1:]:
            if k == 'title':
                a, b = recs[idx[0]], recs[j]
                # same title but two different DOIs = two versions (preprint/published), not one record
                if a['doi'] and b['doi'] and a['doi'] != b['doi']:
                    continue
                if a['year'] and b['year'] and abs(a['year'] - b['year']) > 1:
                    continue
            union(idx[0], j)
    groups = defaultdict(list)
    for i in range(len(recs)):
        groups[find(i)].append(i)
    works = []
    for idx in groups.values():
        rs = sorted((recs[i] for i in idx), key=lambda r: PREF.get(r['source_type'], 9))
        w = {'wid': None, 'records': [r['rid'] for r in rs], 'sources': [{'file': r['file'], 'pointer': r['pointer'], 'source_type': r['source_type']} for r in rs],
             'in_library': any(r['file'] in library_files for r in rs), 'only_in_library': all(r['file'] in library_files for r in rs)}
        for f in ('doi', 'pmid', 'pmcid', 'title', 'year', 'venue', 'type', 'url', 'cited_by'):
            w[f] = next((r[f] for r in rs if r.get(f) not in (None, '', [])), None)
        w['authors'] = next((r['authors'] for r in rs if r['authors']), [])
        w['abstract'] = max((r['abstract'] for r in rs), key=len, default='')
        w['keywords'] = sorted({k for r in rs for k in r['keywords'] if k})[:40]
        w['types_all'] = sorted({str(r['type']) for r in rs if r.get('type') and r['source_type'] != 'crossref_reference'})
        if len(rs) > 1:
            ev = {}
            for key in ('doi', 'pmid', 'pmcid'):
                vals = Counter(str(r[key]).lower() for r in rs if r.get(key))
                shared = [v for v, n in vals.items() if n > 1]
                if shared:
                    ev[key] = shared
            tv = Counter(norm_title(r['title']) for r in rs if len(norm_title(r['title'])) > 20)
            if any(n > 1 for n in tv.values()):
                ev['title+year'] = [t[:80] for t, n in tv.items() if n > 1]
            w['merge_evidence'] = ev
        w['kinds'] = dict(Counter(r['source_type'] for r in rs))
        w['reference_only'] = all(r['source_type'] in ('crossref_reference', 'html_reference', 'pdf_doi') for r in rs)
        fa = family(w['authors'][0]) if w['authors'] else ''
        w['label'] = (w['title'] or next((r.get('citation_text') for r in rs if r.get('citation_text')), '') or f'{fa} {w.get("year") or ""} {w.get("venue") or ""}'.strip() or (w['doi'] or ''))[:160]
        w['import_state'] = next((str(r['import_state']) for r in rs if r.get('import_state') not in (None, '')), None)
        w['notes'] = sorted({n for r in rs for n in r['notes']})
        w['field_sources'] = {f: next((r['rid'] for r in rs if r.get(f) not in (None, '', [])), None) for f in ('doi', 'title', 'year', 'venue', 'authors', 'abstract')}
        # disagreements between sources, kept, never silently resolved
        conf = []
        # reference-list entries and DOIs read from a PDF describe a citation, not the paper: no conflicts from them
        recs_c = [r for r in rs if r['source_type'] not in ('crossref_reference', 'html_reference', 'pdf_doi')]
        for f, norm in (('title', norm_title), ('year', lambda v: v), ('venue', lambda v: norm_title(v)[:40]), ('first_author', lambda v: norm_title(family(v)) if v else v)):
            vals = defaultdict(list)
            for r in recs_c:
                v = r['authors'][0] if f == 'first_author' and r['authors'] else (r.get(f) if f != 'first_author' else None)
                if v not in (None, ''):
                    vals[norm(v)].append({'value': v, 'file': r['file'], 'pointer': r['pointer']})
            if len(vals) > 1:
                if f == 'title' and len({k[:60] for k in vals}) == 1:
                    continue
                if f == 'venue' and len(vals) == 2 and _abbrev_match(*[next(iter(v))['value'] for v in vals.values()]):
                    continue
                conf.append({'field': f, 'values': [v[0] for v in vals.values()]})
        w['conflicts'] = conf
        w['is_preprint'] = bool(w['doi'] and w['doi'].startswith(PREPRINT_PREFIX)) or any('preprint' in n for n in w['notes'])
        w['design'], w['design_basis'] = design_of(w)
        # an imported library entry compared with the same paper in the other sources: what an update would fix
        if w['in_library'] and not w['only_in_library']:
            libr = [r for r in rs if r['file'] in library_files]
            other = [r for r in rs if r['file'] not in library_files]
            issues = []
            for lr in libr:
                if lr.get('doi_raw') and norm_doi(lr['doi_raw']) == w['doi'] and str(lr['doi_raw']).strip() != w['doi']:
                    issues.append(f'DOI 写法与来源不同：库里 "{lr["doi_raw"]}"，来源 "{w["doi"]}"（大小写或前缀）')
                if lr.get('doi_field') == 'UR':
                    issues.append('库里没有 DOI 字段，DOI 只出现在网址（UR）里')
                na, no = len(lr['authors']), max((len(o['authors']) for o in other), default=0)
                if no and na < no:
                    issues.append(f'作者只录了 {na} 位，来源里有 {no} 位')
                for f, label in (('abstract', '摘要'), ('venue', '期刊'), ('year', '年份'), ('doi', 'DOI')):
                    if not lr.get(f) and any(o.get(f) for o in other):
                        issues.append(f'库里缺{label}')
                ot = next((o['title'] for o in other if o['title']), '')
                if ot and lr['title'] and lr['title'] != ot and norm_title(lr['title']) == norm_title(ot):
                    issues.append('标题只有大小写/标点不同')
                ov = next((o['venue'] for o in other if o['venue']), '')
                if ov and lr['venue'] and norm_title(lr['venue']) != norm_title(ov):
                    issues.append(f'期刊写法不同：库里 "{lr["venue"]}"，来源 "{ov}"' + ('（缩写与全称）' if _abbrev_match(lr['venue'], ov) else ''))
            w['library_issues'] = [{'library_at': f'{lr["file"]} {lr["pointer"]}', 'issues': issues} for lr in libr][:3] if issues else []
        works.append(w)
    # versions: the same work under several DOIs (preprint, conference, journal, supplement): same core title
    # (subtitle removed) and same first-author family name, years within 3 -> linked with the evidence, not merged.
    # Same title but different first author or far-apart years -> flagged as a different work with the same name.
    core = lambda t: norm_title(re.split(r'[:\u2014]| - ', strip_tags(t or ''))[0])
    bt = defaultdict(list)
    for w in works:
        t = core(w['title'])
        if len(t) > 25 and not w.get('reference_only'):
            bt[t].append(w)
    for t, ws in bt.items():
        if len(ws) < 2:
            continue
        for w in ws:
            fa = norm_title(family(w['authors'][0])) if w['authors'] else ''
            for o in ws:
                if o is w:
                    continue
                fo = norm_title(family(o['authors'][0])) if o['authors'] else ''
                close = not (w['year'] and o['year'] and abs(w['year'] - o['year']) > 3)
                if close and (not fa or not fo or fa == fo):
                    kind = 'preprint' if o.get('is_preprint') else 'conference' if re.search(r'proceed|conference', ' '.join(o.get('types_all') or []), re.I) else 'journal/other'
                    w.setdefault('versions', []).append(o['doi'] or o['wid'] if o.get('wid') else o['doi'])
                    w.setdefault('version_evidence', []).append({'other': o['doi'], 'kind_of_other': kind, 'same_core_title': t[:80], 'first_author': fo or '?', 'years': [w['year'], o['year']]})
                elif norm_title(strip_tags(w['title'] or '')) == norm_title(strip_tags(o['title'] or '')):
                    # only the whole title counts here: a shared main title ("Heart failure with preserved ejection
                    # fraction: ...") with different subtitles is just a common topic, not a name clash
                    w.setdefault('same_title_different_work', []).append({'other': o['doi'], 'first_authors': [fa, fo], 'years': [w['year'], o['year']]})
    # same work under a changed title (preprint retitled on publication): same first author, years within 2,
    # titles sharing most of their words, different DOIs; and supplements / extended versions of a paper
    cand = [w for w in works if w['title'] and w['doi'] and not w.get('reference_only') and w['authors']]
    byfa = defaultdict(list)
    for w in cand:
        byfa[norm_title(family(w['authors'][0]))].append(w)
    for fa, ws in byfa.items():
        for i, w in enumerate(ws):
            for o in ws[i + 1:]:
                if w['doi'] == o['doi'] or (w['year'] and o['year'] and abs(w['year'] - o['year']) > 2):
                    continue
                jt = jacc(w['title'], o['title'])
                if core(w['title']) != core(o['title']) and jt >= 0.6 and (w.get('is_preprint') or o.get('is_preprint') or w['doi'].split('/')[0] != o['doi'].split('/')[0]):
                    for x, y in ((w, o), (o, w)):
                        x.setdefault('version_evidence', []).append({'other': y['doi'], 'kind_of_other': 'preprint' if y.get('is_preprint') else 'journal/other', 'title_overlap': round(jt, 2),
                                                                     'first_author': fa, 'years': [x['year'], y['year']], 'note': '标题不同，疑为同一工作的不同版本（同文不同名）'})
                        x.setdefault('versions', []).append(y['doi'])
                sup = re.compile(r'supplement(?:ary)?|extended version|appendix', re.I)
                if (sup.search(w['title']) or sup.search(o['title'])) and jt >= 0.4:
                    s_, m_ = (w, o) if sup.search(w['title']) else (o, w)
                    s_['supplement_of'] = m_['doi']
    for w in works:
        m = re.match(r'^(correction|erratum|corrigendum|retraction|expression of concern)\b', (w['title'] or '').strip(), re.I)
        if m:
            w['is_notice'] = m.group(1).lower()
    works.sort(key=lambda w: (-(w['cited_by'] or 0), w['title'] or ''))
    for i, w in enumerate(works, 1):
        w['wid'] = f'W{i}'
    return works


def family(name):
    """family name from 'Anker, Stefan D.' (Crossref), 'Anker SD' (EuropePMC), 'Stefan D. Anker' or 'B. Kim'"""
    name = (name or '').strip()
    if ',' in name:
        return name.split(',')[0]
    m = re.match(r'^(.*?)\s+[A-Z]{1,3}\.?$', name)          # 'van der Meer P', 'Anker SD'
    if m:
        return m.group(1)
    parts = name.split()
    return parts[-1] if len(parts) > 1 else name             # 'Stefan D. Anker', 'B. Kim'


def _abbrev_match(a, b):
    """N Engl J Med vs New England Journal of Medicine"""
    A, B = norm_title(a).split(), norm_title(b).split()
    short, long_ = (A, B) if len(''.join(A)) < len(''.join(B)) else (B, A)
    j = 0
    for s in short:
        while j < len(long_) and not long_[j].startswith(s):
            j += 1
        if j == len(long_):
            return False
        j += 1
    return True


DESIGN_PUBTYPE = [('meta-analysis', r'meta-analysis'), ('systematic review', r'systematic review'), ('randomized controlled trial', r'randomized controlled trial'),
                  ('clinical trial', r'clinical trial'), ('observational', r'observational study|cohort'), ('review', r'\breview\b'),
                  ('editorial/comment/letter', r'editorial|comment|letter'), ('preprint', r'preprint'), ('conference abstract', r'proceedings|congress|meeting abstract')]
DESIGN_TEXT = [('meta-analysis', r'meta[\s-]?analys|pooled analys'), ('systematic review', r'systematic review|umbrella review|scoping review'),
               ('trial secondary analysis', r'post[\s-]hoc|secondary analys|prespecified|pre-specified|sub[\s-]?analys|subgroup|insights from|results from the|according to'),
               ('randomized controlled trial', r'randomi[sz]ed|double[\s-]blind|placebo[\s-]controlled'),
               ('protocol', r'\bprotocol\b|rationale and design'), ('observational', r'cohort|registry|retrospective|real[\s-]world|observational|case[\s-]control|cross[\s-]sectional'),
               ('preclinical', r'\bmice\b|\bmouse\b|\brats?\b|in vitro|animal model|cell line'), ('review', r'\breview\b|overview|state of the art'),
               ('editorial/comment/letter', r'editorial|commentary|\bletter\b|perspective|viewpoint')]


def design_of(w):
    """study design and the evidence for it: specific words in the title first, then publication
    types, then the abstract (abstract-only labels end with '?': reviews mention 'randomized' too)"""
    title = w['title'] or ''
    types = ' | '.join(w.get('types_all') or [str(w.get('type') or '')]).lower()
    if re.match(r'^\s*\d{1,3}\s+[A-Z]', title) or 'proceedings' in types:
        return 'conference abstract', 'numbered title / proceedings record'
    for label, rx in DESIGN_TEXT[:4]:   # meta-analysis, systematic review, secondary analysis, RCT
        m = re.search(rx, title, re.I)
        if m:
            return label, f'title: "{m.group(0)}"'
    for label, rx in DESIGN_PUBTYPE:
        if re.search(rx, types):
            return label, f'publication type: {types[:80]}'
    for label, rx in DESIGN_TEXT[4:]:
        m = re.search(rx, title, re.I)
        if m:
            return label, f'title: "{m.group(0)}"'
    for label, rx in DESIGN_TEXT:
        m = re.search(rx, (w['abstract'] or '')[:1200], re.I)
        if m:
            return label + '?', f'abstract only: "{m.group(0)}" (weak)'
    return 'unclassified', 'no publication type or design words'


# ----------------------------------------------------------------------------- graph
def build_graph(works, recs, edges, aliases=None):
    by_doi = {w['doi']: w['wid'] for w in works if w['doi']}
    rid2w = {r: w['wid'] for w in works for r in w['records']}
    epmc2w = {}
    for r in recs:
        if r.get('epmc_id'):
            epmc2w[r['epmc_id']] = rid2w[r['rid']]
        if r.get('pmid'):
            epmc2w[f'MED:{r["pmid"]}'] = rid2w[r['rid']]
        if r.get('openalex_id') and oa_id(r['openalex_id']):
            epmc2w[oa_id(r['openalex_id'])] = rid2w[r['rid']]
        if r.get('s2_id'):
            epmc2w['S2:' + r['s2_id']] = rid2w[r['rid']]
        if r.get('graph_id'):
            epmc2w[r['graph_id']] = rid2w[r['rid']]
    for k, d in (aliases or {}).items():
        if norm_doi(d) in by_doi:
            epmc2w[k] = by_doi[norm_doi(d)]
    out = []
    for e in edges:
        a = by_doi.get(e.get('from')) or epmc2w.get(e.get('from_epmc'))
        b = by_doi.get(e.get('to')) or epmc2w.get(e.get('to_epmc'))
        out.append({'from': a or e.get('from') or e.get('from_epmc'), 'to': b or e.get('to') or e.get('to_epmc') or ('ref:' + (e.get('to_text') or '')[:80]),
                    'from_known': bool(a), 'to_known': bool(b), 'file': e['file'], 'pointer': e['pointer'], 'to_text': e.get('to_text'),
                    'context': {k: e[k] for k in ('contexts', 'intents', 'influential', 'context', 'relation') if e.get(k)} or None,
                    'to_doi': e.get('to') if not b else None, 'via_alias': (e.get('from_epmc') in (aliases or {})) or (e.get('to_epmc') in (aliases or {}))})
    return out


# ----------------------------------------------------------------------------- search
def term_regex(t):
    t = t.strip().lower()
    parts = [re.escape(p) for p in re.split(r'[\s\-]+', t) if p]
    if not parts:
        return None
    body = r'[\s\-]*'.join(parts)
    if t.endswith('*'):
        return re.compile(r'(?<![a-z0-9])' + body.rstrip(r'\*') + r'[a-z0-9]*', re.I)
    return re.compile(r'(?<![a-z0-9])' + body + r'(?:s|es)?(?![a-z0-9])', re.I)


def search(works, plan, ctx=None):
    ctx = ctx or {}
    fields = lambda w: {'title': w['title'] or '', 'abstract': w['abstract'] or '', 'keywords': ' ; '.join(w['keywords']), 'venue': w['venue'] or ''}
    N = len(works) or 1
    concepts = plan.get('concepts', [])
    for c in concepts:
        c['_re'] = [(t, term_regex(t)) for t in c.get('terms', []) if term_regex(t)]
    excl = [(t, term_regex(t)) for t in plan.get('exclude', []) if term_regex(t)]
    prefer = [(t, term_regex(t)) for t in plan.get('prefer', []) if term_regex(t)]
    weights = {c['name']: float(c.get('weight', 1.0)) for c in concepts}
    breakdown = {}
    df = Counter()
    hits = {}
    for w in works:
        F = fields(w)
        found = {}
        for c in concepts:
            for t, rx in c['_re']:
                where = [k for k, v in F.items() if rx.search(v)]
                if where:
                    found.setdefault(c['name'], []).append({'term': t, 'where': where})
                    df[t] += 1
        hits[w['wid']] = found
    yr = plan.get('year_range')
    types = [t.lower() for t in plan.get('types', [])]
    rounds, seen, scored = [], set(), {}
    for ri, rd in enumerate(plan.get('rounds') or [{'id': 'R1', 'concepts': [c['name'] for c in concepts]}], 1):
        need = rd.get('concepts') or [c['name'] for c in concepts]
        req = [c['name'] for c in concepts if c.get('required') and c['name'] in need] or need
        matched, reasons_out = [], Counter()
        for w in works:
            f = hits[w['wid']]
            if not all(n in f for n in req):
                continue
            F = fields(w)
            bad = [t for t, rx in excl if rx.search(F['title'] + ' ' + F['abstract'])]
            if bad:
                reasons_out['exclude-term'] += 1
                continue
            if yr and w['year'] and not (yr[0] <= w['year'] <= yr[1]):
                reasons_out['year'] += 1
                continue
            if types and w['type'] and not any(t in str(w['type']).lower() for t in types):
                reasons_out['type'] += 1
                continue
            parts = {}
            for n in need:
                best = 0.0
                for h in f.get(n, []):
                    idf = math.log(1 + (N - df[h['term']] + 0.5) / (df[h['term']] + 0.5))
                    fw = 3.0 if 'title' in h['where'] else 1.5 if 'keywords' in h['where'] else 1.0 if 'abstract' in h['where'] else 0.5
                    best = max(best, idf * fw)
                if best:
                    parts[n] = round(best * weights.get(n, 1.0), 2)
            text_pref = (F['title'] + ' | ' + str(w['type'] or '')).lower()
            pref = max([2.5 if rx.search(text_pref) else 0.8 if rx.search(F['abstract'] + ' ' + F['keywords']) else 0 for _, rx in prefer] or [0])
            cite = round(0.6 * math.log10(1 + (w['cited_by'] or 0)), 2)
            graph = 3.0 if w['wid'] in ctx.get('seeds', ()) else 1.2 if w['wid'] in ctx.get('linked', ()) else 0
            s = sum(parts.values()) + pref + cite + graph
            breakdown[w['wid']] = {'concepts': parts, 'design': pref, 'citations': cite, 'seed_link': graph}
            matched.append((w['wid'], round(s, 3)))
            scored[w['wid']] = max(scored.get(w['wid'], 0), s)
        new = [m for m, _ in matched if m not in seen]
        seen |= {m for m, _ in matched}
        q = ' AND '.join('(' + ' OR '.join(f'"{t}"' for t, _ in next(c for c in concepts if c['name'] == n)['_re']) + ')' for n in need if any(c['name'] == n for c in concepts))
        rounds.append({'id': rd.get('id', f'R{ri}'), 'note': rd.get('note'), 'query': q, 'required': req, 'matched': len(matched), 'new': len(new), 'new_ids': new[:50],
                       'filtered_out': dict(reasons_out)})
    for c in concepts:
        c.pop('_re', None)
    ranked = sorted(scored.items(), key=lambda t: -t[1])
    return {'rounds': rounds, 'ranked': [{'wid': w, 'score': round(s, 3), 'score_parts': breakdown.get(w), 'matched': hits[w]} for w, s in ranked], 'term_df': dict(df)}


BOILER = set("""methods method results result background conclusions conclusion objective objectives aim aims purpose design setting participants
interventions measurements main outcome outcomes included include including studies study patients have has also however data analysis analyses review reviews
clinical significant significantly associated compared total among may can could using used use based further current recent new two three one first second
role potential evidence findings finding article paper present treatment therapy therapies effect effects impact following well both versus vs""".split())


def expand_terms(works, ranked_ids, plan, top=20):
    """three kinds of candidate terms, each with where it was seen:
    abbreviations defined in the top hits ("long form (ABBR)"), trial-like names that recur,
    and co-occurring phrases (frequent in the top hits, rarer overall, no boilerplate words)"""
    have = {t.lower().rstrip('*') for c in plan.get('concepts', []) for t in c.get('terms', [])}
    W = {w['wid']: w for w in works}
    tops = [W[w] for w in ranked_ids[:top] if w in W]
    text = lambda w: (w['title'] or '') + ' . ' + (w['abstract'] or '') + ' . ' + ' ; '.join(w['keywords'])
    abbr = Counter()
    for w in tops:
        for m in re.finditer(r'([A-Za-z][A-Za-z\-]+(?:\s+[A-Za-z][A-Za-z\-]+){1,8})\s*\(([A-Z][A-Za-z0-9\-]{1,12})\)', text(w)):
            long_, ab = m.group(1), m.group(2)
            initials = ''.join(x[0] for x in re.split(r'[\s\-]+', long_) if x).upper()
            letters = re.sub(r'[^A-Z]', '', ab.upper())
            if len(letters) >= 2 and letters[0] in initials and all(c in initials for c in letters[:3]):
                words = re.split(r'\s+', long_)
                # keep the shortest tail of the long form whose initials still cover the abbreviation
                for k in range(len(words)):
                    tail = ' '.join(words[k:])
                    if not all(c in ''.join(x[0] for x in re.split(r'[\s\-]+', tail) if x).upper() for c in letters[:3]):
                        tail = ' '.join(words[max(0, k - 1):]); break
                abbr[(ab, tail.lower())] += 1
    abbrs = [{'term': a, 'long_form': l, 'seen_in_top': n} for (a, l), n in abbr.most_common(30) if a.lower() not in have or l not in have]
    names = Counter(m.group(0) for w in tops for m in re.finditer(r'\b[A-Z][A-Z0-9]{2,}(?:-[A-Z][A-Za-z0-9]+)*\b', (w['title'] or '') + ' ' + (w['abstract'] or '')))
    common = {'SGLT', 'HFPEF', 'HFREF', 'HFMREF', 'RCT', 'RCTS', 'CI', 'HR', 'OR', 'RR', 'MD', 'SMD', 'USA', 'NYHA', 'LVEF', 'BNP', 'GRADE', 'PRISMA', 'DOI'}
    trial = [{'term': n, 'seen_in_top': c} for n, c in names.most_common(40) if c >= 2 and n.upper().replace('-', '') not in common and n.lower() not in have and not any(n.upper().startswith(x) for x in ('SGLT',))]
    def grams(w):
        toks = [t for t in tokens(text(w)[:2500]) if t not in BOILER]
        return {' '.join(toks[i:i + 2]) for i in range(len(toks) - 1)}
    top_c = Counter(g for w in tops for g in grams(w))
    all_c = Counter(g for w in works for g in grams(w))
    phr = []
    for g, n in top_c.most_common(300):
        if n < 3 or any(g in h or h in g for h in have):
            continue
        lift = (n / max(1, len(tops))) / (all_c[g] / max(1, len(works)))
        if lift >= 1.5:
            phr.append({'term': g, 'in_top': n, 'in_all': all_c[g], 'lift': round(lift, 2)})
    return {'abbreviations': abbrs[:15], 'names': trial[:15], 'phrases': sorted(phr, key=lambda x: (-x['in_top'], -x['lift']))[:15]}


# ----------------------------------------------------------------------------- live (optional)
def live(work, crossref=None, europepmc=None, rows=40, timeout=10):
    raw = Path(work) / 'raw_live'
    raw.mkdir(parents=True, exist_ok=True)
    got = []
    reqs = []
    if crossref:
        reqs.append(('crossref', f'https://api.crossref.org/works?query.bibliographic={urllib.parse.quote(crossref)}&rows={rows}'))
    if europepmc:
        reqs.append(('europepmc', f'https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={urllib.parse.quote(europepmc)}&format=json&resultType=core&pageSize={rows}'))
    for name, url in reqs:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'literature-search-skill/1.0'})
            data = urllib.request.urlopen(req, timeout=timeout).read()
            f = raw / f'{name}_{time.strftime("%Y%m%dT%H%M%S")}.json'
            f.write_bytes(data)
            got.append({'source': name, 'url': url, 'file': str(f), 'retrieved': time.strftime('%Y-%m-%dT%H:%M:%S'), 'ok': True})
        except Exception as e:
            got.append({'source': name, 'url': url, 'ok': False, 'error': f'{type(e).__name__}: {str(e)[:120]}'})
    return got


# ----------------------------------------------------------------------------- state
def log_change(st, action, **detail):
    ch = st.get('changes', [])
    ch.append({'time': time.strftime('%Y-%m-%dT%H:%M:%S'), 'action': action, **detail})
    st.put('changes', ch)


class State:
    def __init__(self, work):
        self.dir = Path(work)
        self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, name, default=None):
        p = self.dir / f'{name}.json'
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default

    def put(self, name, obj):
        (self.dir / f'{name}.json').write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')


def short(w, n=3):
    a = w['authors'][:n]
    return '; '.join(a) + (' et al.' if len(w['authors']) > n else '')


def resolve_seed(token, works, recs=None):
    """one seed given as DOI, PMID, PMCID, arXiv id, OpenAlex id or a title -> (wid, how matched)"""
    t = str(token).strip()
    by_doi = {w['doi']: w for w in works if w['doi']}
    d = norm_doi(t)
    if d and d in by_doi:
        return by_doi[d]['wid'], 'DOI'
    m = re.search(r'(?:arxiv[:/ ]?)(\d{4}\.\d{4,5})', t, re.I)
    if m:
        w = next((w for w in works if w['doi'] and m.group(1) in w['doi']), None)
        if w:
            return w['wid'], 'arXiv id'
    m = re.fullmatch(r'(?:PMID[:\s]*)?(\d{6,9})', t, re.I)
    if m:
        w = next((w for w in works if str(w.get('pmid') or '') == m.group(1)), None)
        if w:
            return w['wid'], 'PMID'
    m = re.fullmatch(r'(PMC\d+)', t, re.I)
    if m:
        w = next((w for w in works if str(w.get('pmcid') or '').upper() == m.group(1).upper()), None)
        if w:
            return w['wid'], 'PMCID'
    if oa_id(t) and recs:
        rid = next((r['rid'] for r in recs if oa_id(r.get('openalex_id')) == oa_id(t)), None)
        w = next((w for w in works if rid in w['records']), None) if rid else None
        if w:
            return w['wid'], 'OpenAlex id'
    if len(norm_title(t)) > 15:
        best = max(works, key=lambda w: jacc(t, w['title'] or ''), default=None)
        if best and jacc(t, best['title'] or '') >= 0.75:
            return best['wid'], f'title (overlap {jacc(t, best["title"]):.2f})'
    return None, None


def find_seeds(text, works, recs=None):
    """seeds named in the task: DOIs, PMIDs, arXiv ids, and titles in quotes or 《》"""
    toks = set(re.findall(r'10\.\d{4,9}/[^\s，。；、,;)）"”]+', text or ''))
    toks |= {m for m in re.findall(r'PMID[:：\s]*(\d{6,9})', text or '', re.I)}
    toks |= {'arXiv:' + m for m in re.findall(r'arxiv[:/ ]?(\d{4}\.\d{4,5})', text or '', re.I)}
    toks |= {m.strip() for m in re.findall(r'[《“"「]([^》”"」]{15,200})[》”"」]', text or '')}
    found, missing, how = [], [], {}
    for t in toks:
        wid, h = resolve_seed(t, works, recs)
        if wid and wid not in found:
            found.append(wid); how[wid] = f'{t} → {h}'
        elif not wid and (norm_doi(t) or re.fullmatch(r'\d{6,9}', t) or t.startswith('arXiv:')):
            missing.append(t)
    return found, missing, how


def seed_fields(case):
    """seeds given as structured case fields (seed / seeds / seed_papers / 种子…), as text find_seeds can read"""
    out = []
    def visit(v):
        if isinstance(v, dict):
            for k2, x in v.items():
                if not x or not isinstance(x, (str, int)):
                    continue
                k2l, x = str(k2).lower(), str(x)
                if k2l == 'pmid':
                    out.append('PMID:' + x)
                elif k2l.startswith('arxiv'):
                    out.append('arXiv:' + x.split(':')[-1])
                elif k2l in ('title', '标题', '题名'):
                    out.append('《' + x + '》')
                elif k2l in ('doi', 'pmcid', 'openalex', 'openalex_id', 'id', 's2', 'paperid'):
                    out.append(x)
        elif isinstance(v, list):
            for x in v:
                visit(x)
        elif isinstance(v, (str, int)):
            v = str(v)
            out.append(v if (re.search(r'10\.\d{4,9}/|PMID|arxiv|PMC\d|[《“"「]', v, re.I) or len(v) < 15) else '《' + v + '》')
    for k, v in case.items():
        if k in ('output_contract', 'materials'):
            continue
        if re.search(r'seed|种子', str(k), re.I):
            visit(v)
        elif isinstance(v, dict):
            for k2, v2 in v.items():
                if re.search(r'seed|种子', str(k2), re.I):
                    visit(v2)
    return '\n'.join(out)


def dangling_anchors(graph):
    """citation/reference lists whose own article is named only by an EuropePMC id that no record carries"""
    c = Counter()
    for e in graph:
        for side in ('from', 'to'):
            v = str(e.get(side))
            if not e.get(f'{side}_known') and v.startswith(('MED:', 'PMC:', 'PPR:', 'S2:', 'S2FILE:', 'OA:', 'GRAPH:')):
                c[v] += 1
    return [(k, n) for k, n in c.most_common() if n >= 3]


def chase(works, graph, seeds, depth=1):
    W = {w['wid']: w for w in works}
    out, frontier, seen = [], list(seeds), set(seeds)
    for d in range(1, depth + 1):
        nxt = []
        for s in frontier:
            for e in graph:
                for direction, here, there in (('backward（种子引用的）', 'from', 'to'), ('forward（引用种子的）', 'to', 'from')):
                    if e[here] == s:
                        known = e[f'{there}_known']
                        out.append({'seed': s, 'direction': direction, 'depth': d, 'work': e[there] if known else None, 'unresolved': None if known else e[there],
                                    'doi': (e.get('to_doi') if there == 'to' else None) if not known else None,
                                    'text': e.get('to_text') if not known else None, 'file': e['file'], 'pointer': e['pointer'], 'via_alias': e.get('via_alias')})
                        if known and e[there] not in seen:
                            seen.add(e[there]); nxt.append(e[there])
        frontier = nxt
    return out


# ----------------------------------------------------------------------------- result
CUE_RULES = [
    ('质疑/批评', r'limitation|controvers|critique|critical appraisal|reappraisal|caution|concern|fail(?:ed|ure to)|no (?:significant )?benefit|neutral result|bias|rethink|reconsider|paradox|myth|pitfall|debate|challenge[sd]? the'),
    ('综合（荟萃/综述）', r'meta[\s-]?analys|systematic review|pooled analys|umbrella review|\breview\b'),
    ('改进/扩展', r'improv|extend|extension|novel|new (?:approach|method|model)|modified|variant|beyond|enhanc|optimi[sz]|next[- ]generation|refin'),
    ('使用/应用', r'real[- ]world|registry|cohort|implementation|cost[- ]effective|in patients with|application|applied|utili[sz]ation|adoption|eligib|practice'),
]
INTENT_ZH = {'methodology': '使用其方法', 'background': '背景引用', 'result': '比较其结果'}


def citing_cue(w, ctx=None):
    """how a citing paper relates to the seed: the citation intent the source gives (Semantic Scholar), else a cue
    from the citing paper's own title/abstract words — a reading aid, marked as heuristic"""
    if ctx and ctx.get('intents'):
        return {'cue': '、'.join(INTENT_ZH.get(i, i) for i in ctx['intents']), 'basis': '数据源给出的引用意图', 'contexts': ctx.get('contexts', [])[:2]}
    text = ' '.join(x for x in (w.get('title') or '', (w.get('abstract') or '')[:800]) if x)
    for label, rx in CUE_RULES:
        m = re.search(rx, text, re.I)
        if m:
            return {'cue': label, 'basis': f'启发式：{"标题" if re.search(rx, w.get("title") or "", re.I) else "摘要"}出现 “{m.group(0)}”'}
    return {'cue': '一般引用/讨论', 'basis': '启发式：未见明确线索'}


def cite_str(w):
    """a reference line that can go straight into a review"""
    au = w['authors']
    who = (family(au[0]) + (' et al.' if len(au) > 1 else '')) if au else ''
    if w.get('title'):
        lead = (who + ('' if who.endswith('.') else '.') + ' ') if who else ''
        return f'{lead}{w["title"].rstrip(".")}. {w.get("venue") or ""}{" " if w.get("venue") else ""}{w.get("year") or ""}.' + (f' doi:{w["doi"]}' if w.get('doi') else '')
    return f'{who} {w.get("year") or ""} {w.get("venue") or ""}'.strip() + (f' doi:{w["doi"]}' if w.get('doi') else '') + '（仅参考文献条目，题名未提供）'


def edges_in_set(st, W, results, cap=300):
    """every citation edge whose two ends are both in the delivered set (seeds included), with where it was read"""
    key = lambda n: (W[n]['doi'] or W[n]['title']) if n in W else None
    lab = lambda n: W[n]['doi'] or (W[n].get('label') or W[n]['title'] or '')[:80]
    keep = {r.get('doi') or r.get('title') for r in results} | {key(x) for x in (st.get('seeds') or [])}
    keep.discard(None)
    out, seen = [], set()
    for e in st.get('graph') or []:
        a, b = e.get('from'), e.get('to')
        if a in W and b in W and key(a) in keep and key(b) in keep and (a, b, e.get('file'), e.get('pointer')) not in seen:
            seen.add((a, b, e.get('file'), e.get('pointer')))
            out.append({'citing': lab(a), 'cited': lab(b), 'source_file': e.get('file'), 'source_pointer': e.get('pointer')})
    return out[:cap]


REF_KINDS = ('crossref_reference', 'html_reference', 'pdf_doi')
# written result.json: case_id, status, the case's own contract fields (case order), contract_map, summary, then these
FILE_ORDER = ('status_notes', 'uncertainty', 'question', 'expansion', 'citation_tracking', 'by_relation', 'related_work', 'paths', 'network',
              'edges', 'identity', 'screening', 'library_diff', 'data_quality', 'plan', 'search_log', 'term_hits', 'sources_used',
              'network_access', 'change_records', 'generated')


def real_merge(w):
    """an identity merge worth showing: records from two databases (Crossref / EuropePMC / library ...), a DOI-less
    record attached to a work that has a DOI, or conflicting fields. The same paper repeated in several lists of one
    kind (one DOI in many reference lists, one title in two EuropePMC citing lists) is only counted."""
    ev = w.get('merge_evidence') or {}
    dbs = [k for k in (w.get('kinds') or {}) if k not in REF_KINDS]
    return bool(ev) and bool(w.get('conflicts') or len(dbs) >= 2 or (w.get('doi') and 'doi' not in ev))


def slim_paper(r):
    """one delivered paper as written to result.json: how it is tied to the seed and where that was read, without the
    scoring internals; the full list of source positions stays in evidence.csv"""
    rel = r.get('relevance') or {}
    x = {k: r[k] for k in ('rank', 'relation', 'citation', 'doi', 'pmid', 'title', 'authors', 'year', 'venue', 'type', 'decision') if r.get(k) not in (None, '', [])}
    if rel.get('reason'):
        x['reason'] = rel['reason']
    t = {k: v for k, v in (r.get('trace') or {}).items() if k != 'relation'}
    if t.get('reached_by'):
        t['reached_by'] = [{**v, 'evidence': (v.get('evidence') or [])[:2]} for v in t['reached_by'][:3]]
    x['trace'] = t
    terms = sorted({h for hs in (rel.get('matched') or {}).values() for h in hs})
    if terms:
        x['matched_terms'] = terms[:10]
    srcs = r.get('sources') or []
    x['sources'] = [{'file': z['file'], 'pointer': z['pointer']} for z in srcs[:3]]
    if len(srcs) > 3:
        x['sources_total'] = f'{len(srcs)}（全部位置见 evidence.csv）'
    idn = {k: v for k, v in (r.get('identity') or {}).items() if k != 'merge_evidence' or 'doi' not in v or 'pmid' in v or 'pmcid' in v}
    if idn:
        x['identity'] = idn
    for k in ('conflicts', 'versions', 'notes', 'judgment_notes', 'missing'):
        if r.get(k):
            x[k] = r[k]
    if r.get('design') and r['design'] != 'unclassified':
        x['design'] = r['design']
    if str(r.get('metadata_from') or '').startswith('仅'):
        x['metadata_from'] = r['metadata_from']
    x['library'] = r.get('library')
    if r.get('score') is not None:
        x['score'] = r['score']
    return x


def result_summary(res):
    rs = res.get('results') or []
    ex = res.get('expansion') or {}
    ed = res.get('edges') if isinstance(res.get('edges'), dict) else {}
    idn = res.get('identity') if isinstance(res.get('identity'), dict) else {}
    return {'delivered': len(rs), 'by_relation': dict(Counter(r['relation'] for r in rs)),
            'seeds': ex.get('seeds') or (res.get('citation_tracking') or {}).get('seeds'), 'depth': ex.get('depth'), 'direction': ex.get('direction'),
            'stop_reason': ex.get('stop_reason'), 'judged': (res.get('screening') or {}).get('judged'),
            'edges_between_delivered_papers': len(ed.get('in_delivered_set') or []), 'edges_read_in_sources': ed.get('total'),
            'identity_merges_shown': len(idn.get('merged') or []), 'versions_linked': len(idn.get('versions') or []),
            'other_files': ['result.md（按与种子的关系分组的可读清单）', 'evidence.csv（每篇文献的全部来源位置）', 'edges.csv（来源里读到的全部引用边）', 'network.svg / network_mermaid.md（引用网络）']}


def file_layout(res, contract, filled):
    """what result.json holds: the case's contract fields first with their content, each section written once
    (a section a contract field already carries becomes a short pointer), papers in the slim form"""
    out = {'case_id': res.get('case_id'), 'status': res.get('status')}
    moved = {}
    slim = lambda k, v: [slim_paper(r) for r in v] if k == 'results' and isinstance(v, list) else v
    for key in contract:
        if key in out:
            continue
        how = filled.get(key, '')
        src = how[2:] if how.startswith('= ') else None
        if src and src in moved:
            out[key] = f'同 {moved[src]}（同一份内容只写一次）'
            continue
        if src:
            moved[src] = key
        out[key] = slim(src or key, res.get(key))
    out['contract_map'] = filled
    out['summary'] = result_summary(res)
    for k in FILE_ORDER + tuple(k for k in res if k not in FILE_ORDER):
        if k in out or k not in res:
            continue
        if k == 'results' and k in moved and isinstance(res[k], list):
            # a short index under the usual name, so `for r in result['results']` still works; full records in the contract field
            out[k] = [{'rank': r.get('rank'), 'relation': r.get('relation'), 'doi': r.get('doi'), 'title': (r.get('title') or '')[:120],
                       'decision': r.get('decision'), 'full_record': f'{moved[k]}[{i}]'} for i, r in enumerate(res[k])]
            continue
        out[k] = f'见 {moved[k]}（同一份内容只写一次）' if k in moved else slim(k, res[k])
    return out


def unpack(res):
    """a written result.json with every section back under its own name (pointers like '见 expanded_set' resolved)"""
    out = dict(res)
    for k, v in res.items():
        if isinstance(v, str) and v.startswith('见 ') and '（同一份内容只写一次）' in v:
            out[k] = res.get(v[2:].split('（')[0])
    full = next((k for k, how in (res.get('contract_map') or {}).items() if how == '= results' and isinstance(res.get(k), list)), None)
    if full:   # 'results' holds only the short index then
        out['results'] = res[full]
    return out


def file_results(res):
    """the delivered papers in a result.json as written (they may sit under the case's own field name)"""
    rs = unpack(res).get('results')
    return rs if isinstance(rs, list) else []


def _build_result(st, case, out_dir, judgments=None, final=False):
    works = st.get('works', [])
    W = {w['wid']: w for w in works}
    srch = st.get('search') or {}
    plan = st.get('plan') or {}
    chased = st.get('chase') or []
    meta = st.get('meta') or {}
    k = int((plan.get('k') or meta.get('k') or 20))
    J = {}
    rejected = []
    for j in (judgments or []):
        key = j.get('wid') or j.get('doi') or j.get('id')
        wid = key if key in W else next((w['wid'] for w in works if w['doi'] and w['doi'] == norm_doi(key)), None)
        if wid:
            J[wid] = j
        else:
            rejected.append({'given': key, 'reason': '在任何提供的来源文件里都找不到这条文献，不收录（防止补造）'})
    ranked = srch.get('ranked', [])
    order = [r['wid'] for r in ranked]
    hop = st.get('hop') or {}
    seen = hop.get('seen') or {}
    rel_list = st.get('related') or []
    # papers reached by citation tracking (nearest hop first) and related papers join the candidates
    for wid, v in sorted(seen.items(), key=lambda kv: (kv[1]['hop'], -kv[1].get('score', 0))):
        if wid in W and wid not in order:
            order.append(wid)
    for x in rel_list:
        if x['node'] in W and x['node'] not in order:
            order.append(x['node'])
    relmap = {x['node']: x for x in rel_list}
    dlab = lambda n: (W[n]['doi'] or W[n]['label'][:60]) if n in W else n
    for wid in J:  # judged items reachable only by citation tracking
        if wid not in order:
            order.append(wid)
    def decision(wid):
        return (J.get(wid) or {}).get('decision', 'include' if not J else 'unjudged')
    judged_only = bool(J) and final and st.get('judged_only')
    inc = [w for w in order if decision(w) in (('include', 'uncertain') if judged_only else ('include', 'unjudged', 'uncertain'))]
    # unjudged papers only fill the remaining places, strongest evidence first, and never as a bare DOI
    def evidence_rank(wid):
        sv = seen.get(wid) or {}
        return (0 if sv.get('hop') == 1 else 1 if wid in relmap else 2 if sv else 3, -(sv.get('support') or 0), order.index(wid))
    unj = sorted([w for w in inc if decision(w) == 'unjudged' and (W[w]['title'] or not W[w].get('reference_only'))], key=evidence_rank)
    judged = sorted([w for w in inc if decision(w) != 'unjudged'], key=lambda w: (0 if decision(w) == 'include' else 1, -(J.get(w, {}).get('priority') or 0), order.index(w)))
    inc = judged + unj
    sc = {r['wid']: r for r in ranked}
    results = []
    for rank, wid in enumerate(inc[:k], 1):
        w = W[wid]
        m = sc.get(wid, {})
        sv = seen.get(wid)
        trace = {'seed': wid in (st.get('seeds') or [])}
        if sv:
            trace.update({'hop': sv['hop'], 'reached_by': [{'from': dlab(v['from']), 'direction': v['direction'], 'relation': f'{dlab(v["citing"])} 引用 {dlab(v["cited"])}',
                                                           'evidence': v['evidence'][:3]} for v in sv.get('via', [])][:4], 'linked_visited': sv.get('support')})
        if wid in relmap:
            trace['related'] = {k2: [{'seed': dlab(v['seed']), 'n': v['n'], 'strength': v['strength'], 'via': [dlab(z) for z in (v.get('shared_citing') or v.get('shared_references') or [])][:6]} for v in vs]
                                for k2, vs in relmap[wid]['signals'].items()}
        seeds_ = st.get('seeds') or []
        if wid in seeds_:
            relation = '种子'
        elif sv and sv['hop'] == 1:
            relation = '种子引用的文献（出处/背景）' if any(v['direction'] == 'backward' for v in sv.get('via', [])) else '引用种子的文献（后续工作）'
        elif wid in relmap:
            relation = '平行工作（共被引/文献耦合）'
        elif sv:
            relation = f'间接相关（第 {sv["hop"]} 层）'
        else:
            relation = '检索命中（未经引用追踪）'
        trace['relation'] = relation
        if relation.startswith('引用种子'):
            ctx = next((e.get('context') for e in (st.get('graph') or []) if e.get('from') == wid and e.get('to') in seeds_ and e.get('context')), None)
            trace['citing_cue'] = citing_cue(w, ctx)
        results.append({
            'rank': rank, 'doi': w['doi'], 'pmid': w['pmid'],
            'title': w['title'] or (f'（来源未给题名）{w.get("label")}' if w.get('label') and w.get('label') != w['doi'] else '（来源未给题名，仅有 DOI）'),
            'authors': short(w), 'year': w['year'], 'venue': w['venue'], 'type': w['type'],
            'relation': relation, 'citation': cite_str(w),
            'trace': trace, 'metadata_from': '仅参考文献条目（未经登记机构核对）' if w.get('reference_only') else '题录记录',
            'identity': {k2: w[k2] for k2 in ('merge_evidence', 'version_evidence', 'same_title_different_work', 'is_notice', 'supplement_of') if w.get(k2)} or None,
            'score': m.get('score'), 'score_parts': m.get('score_parts'), 'decision': decision(wid),
            'design': (J.get(wid) or {}).get('design') or w.get('design'), 'design_basis': 'judgment' if (J.get(wid) or {}).get('design') else w.get('design_basis'),
            'judgment_notes': {k2: v for k2, v in (J.get(wid) or {}).items() if k2 not in ('wid', 'doi', 'id', 'decision', 'priority', 'reason', 'design')} or None,
            'relevance': {'matched': {c: sorted({h['term'] for h in hs}) for c, hs in (m.get('matched') or {}).items()},
                          'where': sorted({x for hs in (m.get('matched') or {}).values() for h in hs for x in h['where']}),
                          'reason': (J.get(wid) or {}).get('reason'), 'via_citation': [c['direction'] + ' ' + (W[c['seed']]['doi'] or c['seed']) for c in chased if c.get('work') == wid][:3]},
            'sources': w['sources'], 'conflicts': w['conflicts'], 'versions': w.get('versions'), 'notes': w['notes'],
            'library': 'already_imported' if w['in_library'] else 'new', 'missing': [f for f in ('doi', 'authors', 'year', 'venue', 'abstract') if not w.get(f)],
        })
    excluded = [{'doi': W[wid]['doi'], 'title': W[wid]['title'], 'reason': J[wid].get('reason')} for wid in order if decision(wid) == 'exclude'][:60]
    lib_works = [w for w in works if w['in_library']]
    library = {
        'imported_found_in_sources': [{'doi': w['doi'], 'title': w['title']} for w in lib_works if not w['only_in_library']],
        'imported_not_in_sources': [{'doi': w['doi'], 'title': w['title'], 'note': '库里有，但提供的检索结果和引用数据里都没有：无法核对元数据'} for w in lib_works if w['only_in_library']],
        'new_in_results': [r['doi'] or r['title'] for r in results if r['library'] == 'new'],
        'imported_metadata_differs': [{'doi': w['doi'], 'conflicts': w['conflicts']} for w in lib_works if w['conflicts']],
        'imported_needs_update': [{'doi': w['doi'], 'title': w['title'], **li} for w in lib_works for li in (w.get('library_issues') or [])],
        'import_states': dict(Counter(w['import_state'] for w in works if w.get('import_state'))) or None,
        'import_state_by_item': [{'doi': w['doi'], 'title': (w['title'] or '')[:120], 'state': w['import_state'], 'in_results': w['wid'] in {x for x in inc[:k]}} for w in works if w.get('import_state')][:80],
    }
    dq = meta.get('dedup', {})
    quality = {
        'records_parsed': meta.get('records'), 'distinct_works': len(works), 'merged_duplicates': dq.get('merged'), 'duplicate_groups_example': dq.get('examples', [])[:8],
        'versions_same_title_different_doi': [{'doi': w['doi'], 'other_versions': w['versions']} for w in works if w.get('versions')][:20],
        'metadata_conflicts': [{'doi': w['doi'], 'title': w['title'], 'conflicts': w['conflicts']} for w in works if w['conflicts']][:40],
        'missing_doi': sum(1 for w in works if not w['doi']), 'missing_abstract': sum(1 for w in works if not w['abstract']),
        'retraction_or_update_flags': [{'doi': w['doi'], 'notes': w['notes']} for w in works if any('retract' in n or 'update-to' in n for n in w['notes'])],
    }
    unresolved = [c for c in chased if c.get('unresolved')]
    graph = st.get('graph') or []
    anchor2w = {f'MED:{w["pmid"]}': w['wid'] for w in works if w.get('pmid')}
    for k2, d in (st.get('aliases') or {}).items():
        anchor2w[k2] = next((w['wid'] for w in works if w['doi'] == d), None)
    per_seed = []
    for sd in (st.get('seeds') or []):
        back = [e for e in graph if e['from'] == sd]
        lists = [x for x in meta.get('lists', []) if anchor2w.get(x['anchor']) == sd]
        per_seed.append({'seed': W[sd]['doi'], 'references_listed': len(back), 'references_with_doi': sum(1 for e in back if e.get('to_known') or e.get('to_doi')),
                         'references_in_sources': sum(1 for e in back if e.get('to_known')),
                         'citing_lists': [{'file': x['file'], 'kind': x['kind'], 'provided': x['provided'], 'reported_total': x['reported_total'],
                                           'coverage': f'{x["provided"]}/{x["reported_total"]} ({100 * x["provided"] / x["reported_total"]:.1f}%)' if x['reported_total'] else None} for x in lists],
                         'citing_works_in_sources': sum(1 for e in graph if e['to'] == sd and e.get('from_known'))})
    tracking = {'per_seed': per_seed, 'seeds': [W[s]['doi'] or s for s in (st.get('seeds') or [])], 'seeds_not_in_sources': st.get('seeds_missing') or [],
                'links_found': len(chased), 'linked_works_in_sources': len({c['work'] for c in chased if c.get('work')}),
                'cited_dois_not_in_sources': [{'from': W[c['seed']]['doi'] if c['seed'] in W else c['seed'], 'doi': c['doi'], 'reference_text': c.get('text'), 'at': f'{c["file"]} {c["pointer"]}',
                                               'note': '只在种子的参考文献表里出现；题录未经登记机构核对'} for c in unresolved if c.get('doi')][:60],
                'unresolved_links': [{'from': W[c['seed']]['doi'] if c['seed'] in W else c['seed'], 'ref': c['unresolved'], 'text': c.get('text'), 'at': f'{c["file"]} {c["pointer"]}'} for c in unresolved if not c.get('doi')][:40],
                'aliases_declared': st.get('aliases') or {},
                'links': [{'seed': W[c['seed']]['doi'] if c['seed'] in W else c['seed'], 'direction': c['direction'], 'doi': W[c['work']]['doi'] if c.get('work') in W else None,
                           'title': W[c['work']]['title'] if c.get('work') in W else c.get('text'), 'at': f'{c["file"]} {c["pointer"]}'} for c in chased][:80]}
    status_notes = list(meta.get('notes', []))
    if not results:
        status_notes.append('没有任何文献同时满足必需概念：结果为空不是错误，见 search_log 每一轮的命中数和过滤原因')
    if not J:
        status_notes.append('相关性还没有逐条人工/模型判断：排序只基于词项匹配' + ('' if final else '（中间结果）'))
    if rejected:
        status_notes.append(f'{len(rejected)} 条判断里的文献在来源中找不到，已拒收')
    if hop and hop.get('seeds_without_forward'):
        status_notes.append(f'{hop["seeds_without_forward"]} 在来源里没有施引文献：前向追踪对它们是空的（数据源没有给被引列表，或文献太新），不是“没有人引用”')
    if hop and hop.get('stop'):
        status_notes.append(f'扩展停止原因：{hop["stop"]}')
    for x in st.get('live') or []:
        status_notes.append(f'联网检索 {x["source"]}：' + ('成功，原始返回已保存 ' + x['file'] if x['ok'] else '失败 ' + x['error']))
    api_errs = [i for i in meta.get('inventory', []) if i.get('kind') == 'api_error']
    status = 'complete' if (final and results and J and not api_errs) else 'partial'
    res = {
        'case_id': case.get('case_id'), 'status': status, 'generated': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'question': plan.get('question') or case.get('task'),
        'plan': {k2: plan.get(k2) for k2 in ('concepts', 'exclude', 'year_range', 'types', 'k') if plan.get(k2) is not None},
        'search_log': srch.get('rounds', []), 'term_hits': srch.get('term_df', {}),
        'results': results, 'screening': {'designs': dict(Counter(r['design'] for r in results)), 'included': len([r for r in results if r['decision'] == 'include']), 'uncertain': len([r for r in results if r['decision'] == 'uncertain']),
                                          'excluded': excluded, 'rejected_not_in_sources': rejected, 'judged': len(J), 'candidates': len(order)},
        'citation_tracking': tracking, 'library_diff': library, 'data_quality': quality,
        'by_relation': {k2: [r['citation'] for r in results if r['relation'] == k2] for k2 in dict.fromkeys(r['relation'] for r in results)},
        'expansion': {'seeds': [dlab(x) for x in (st.get('seeds') or [])], 'seed_resolution': st.get('seed_how') or {}, 'depth': hop.get('depth'), 'direction': hop.get('direction'), 'max_per_hop': hop.get('max_per_hop'),
                      'min_relevance': hop.get('min_relevance'), 'hops': hop.get('hops', []), 'stop_reason': hop.get('stop'), 'reached': len([1 for v in seen.values() if v['hop'] > 0]),
                      'seeds_without_forward_citations': hop.get('seeds_without_forward', []), 'seeds_without_any_link': hop.get('seeds_without_links', [])} if hop else None,
        'related_work': [{'doi': dlab(x['node']), 'title': W[x['node']]['label'] if x['node'] in W else None, 'strength': x['strength'],
                          'signals': {k2: [{'seed': dlab(v['seed']), 'n': v['n'], 'strength': v['strength'], 'via': [dlab(z) for z in (v.get('shared_citing') or v.get('shared_references') or [])][:8]} for v in vs] for k2, vs in x['signals'].items()}}
                         for x in rel_list] or None,
        'network': {**{role: [{'doi': dlab(x['node']), 'title': W[x['node']]['label'][:120] if x['node'] in W else None, 'year': x['year'], 'local_citations': x['local_citations'], 'betweenness': x['betweenness']} for x in st.get('network')[role]]
                     for role in ('foundational', 'bridge', 'recent')}, 'size': st.get('network')['size'], 'files': st.get('network_files')} if st.get('network') else None,
        'paths': [{'from': dlab(p['a']), 'to': dlab(p['b']), 'found': [{'length': q['length'], 'kind': q['kind'], 'hops': [{'from': dlab(h['from']), 'to': dlab(h['to']), 'relation': f'{dlab(h["relation"].split(" 引用 ")[0])} 引用 {dlab(h["relation"].split(" 引用 ")[1])}',
                    'direction': h['direction'], 'evidence': h['evidence'], 'attested_in': h['attested_in']} for h in q['hops']]} for q in p['found']] or '4 跳内没有引用路径'} for p in (st.get('cite_paths') or [])] or None,
        'identity': {'merged': [{'doi': w['doi'], 'title': (w['title'] or w['label'])[:120], 'records': len(w['records']), 'databases': {k2: v for k2, v in (w.get('kinds') or {}).items() if k2 not in REF_KINDS},
                                 'evidence': w['merge_evidence'], 'conflicts': w['conflicts'] or None, 'sources': [f'{x["file"]} {x["pointer"]}' for x in w['sources']][:4]} for w in works if real_merge(w)][:40],
                     'plain_repeats': {'works': sum(1 for w in works if w.get('merge_evidence') and not real_merge(w)),
                                       'records': sum(len(w['records']) for w in works if w.get('merge_evidence') and not real_merge(w)),
                                       'note': '同一篇在同一类列表里重复出现（同一 DOI 出现在几篇文献的参考文献表里，或同一题名同一年份出现在两个 EuropePMC 被引列表里）：直接合并，只计数，例子见 data_quality.duplicate_groups_example'},
                     'versions': [{'doi': w['doi'], 'title': (w['title'] or '')[:120], 'versions': w['version_evidence']} for w in works if w.get('version_evidence')][:30],
                     'same_title_different_work': [{'doi': w['doi'], 'title': (w['title'] or '')[:120], 'others': w['same_title_different_work']} for w in works if w.get('same_title_different_work')][:20],
                     'notices': [{'doi': w['doi'], 'title': w['title'][:120], 'kind': w['is_notice']} for w in works if w.get('is_notice')][:20],
                     'reference_only_papers': sum(1 for w in works if w.get('reference_only'))},
        'edges': {'in_delivered_set': edges_in_set(st, W, results), 'direction': '每条都是“citing 引用 cited”；source_file + source_pointer 是读到这条边的位置',
                  'file': 'edges.csv（所有来源里的全部引用边，含不在交付集里的文献）', 'total': len(st.get('graph') or []), 'between_known_papers': sum(1 for e in (st.get('graph') or []) if e.get('from_known') and e.get('to_known'))},
        'sources_used': meta.get('inventory', []), 'status_notes': status_notes,
        'network_access': [{k2: x.get(k2) for k2 in ('source', 'url', 'ok', 'retrieved', 'error')} for x in (st.get('live') or [])] or '未联网：只用了提供的来源文件',
        'change_records': st.get('changes', []),
        'uncertainty': [
            '检索范围只限于提供的来源文件' + ('和已保存的联网返回' if st.get('live') else '') + '：文件里没有的文献不可能被找到，见 status_notes 里各来源“共 N 条命中、文件只有 M 条”',
            '相关性由词项匹配加逐条判断决定；摘要缺失的条目只能按标题判断' if quality['missing_abstract'] else '相关性由词项匹配加逐条判断决定',
        ] + ([f'种子参考文献表里有 {sum(1 for c in unresolved if c.get("doi"))} 个 DOI 在提供的材料里没有题录：列在 citation_tracking.cited_dois_not_in_sources，未当作已核实结果'] if any(c.get('doi') for c in unresolved) else [])
          + (['有引用关系对不上来源里的文献（只有文字，或被引列表只给了 PMID）：见 citation_tracking.unresolved_links'] if any(not c.get('doi') for c in unresolved) else [])
          + [f'{i["file"]} 是接口的错误返回（{i.get("error")}）：这一来源的数据缺失，依赖它的追踪没有完成，不等于“没有结果”' for i in api_errs],
    }
    # the case's own contract: every field present, mapped to what was produced
    contract = case.get('output_contract') or {}
    alias = {'result': 'results', 'results': 'results', 'ranked': 'results', 'candidates': 'results', 'top': 'results', 'papers': 'results', 'literature': 'results',
             'log': 'search_log', 'query': 'search_log', 'queries': 'search_log', 'search': 'search_log', 'iteration': 'search_log', 'round': 'search_log',
             'screen': 'screening', 'filter': 'screening', 'exclu': 'screening', 'inclu': 'screening', 'citation': 'citation_tracking', 'reference': 'citation_tracking', 'snowball': 'citation_tracking', 'graph': 'citation_tracking',
             'library': 'library_diff', 'import': 'library_diff', 'increment': 'library_diff', 'dedup': 'data_quality', 'duplicate': 'data_quality', 'quality': 'data_quality', 'conflict': 'data_quality', 'metadata': 'data_quality',
             'evidence': 'results', 'source': 'sources_used', 'provenance': 'sources_used', 'uncertain': 'uncertainty', 'limit': 'uncertainty', 'gap': 'uncertainty', 'missing': 'uncertainty', 'status': 'status', 'note': 'status_notes', 'error': 'status_notes', 'change': 'change_records', 'history': 'change_records', 'network': 'network', 'internet': 'network_access', 'online': 'network_access', 'design': 'screening',
             'expan': 'expansion', 'hop': 'expansion', 'forward': 'expansion', 'backward': 'expansion', 'track': 'expansion', 'seed': 'expansion', 'related': 'related_work', 'cocit': 'related_work', 'co_cit': 'related_work', 'coupling': 'related_work', 'parallel': 'related_work',
             '种子': 'expansion', '扩展': 'expansion', '层级': 'expansion', '前向': 'expansion', '后向': 'expansion', '追踪': 'expansion', '施引': 'expansion', '参考文献': 'citation_tracking',
             '引用边': 'edges', '引文边': 'edges', '边表': 'edges', '引用关系': 'edges', '关联': 'related_work', '共被引': 'related_work', '耦合': 'related_work', '平行': 'related_work',
             '路径': 'paths', '证据路径': 'paths', '引用链': 'paths', '身份': 'identity', '合并': 'identity', '去重': 'identity', '版本': 'identity', '网络': 'network', '结构': 'network', '角色': 'network',
             '结果': 'results', '候选': 'results', '文献集': 'results', '清单': 'results', '排序': 'results', '证据': 'results', '筛选': 'screening', '纳入': 'screening', '排除': 'screening',
             '检索': 'search_log', '查询': 'search_log', '轮次': 'search_log', '日志': 'search_log', '文献库': 'library_diff', '导入': 'library_diff', '增量': 'library_diff',
             '质量': 'data_quality', '冲突': 'data_quality', '重复': 'data_quality', '元数据': 'data_quality', '来源': 'sources_used', '数据源': 'sources_used',
             '不确定': 'uncertainty', '局限': 'uncertainty', '遗漏': 'uncertainty', '缺口': 'uncertainty', '未覆盖': 'uncertainty', '状态': 'status', '状态说明': 'status_notes', '异常': 'status_notes',
             '说明': 'status_notes', '变更': 'change_records', '修改记录': 'change_records', '联网': 'network_access',
             'path': 'paths', 'chain': 'paths', 'edge': 'edges', 'expanded_set': 'results', 'literature_set': 'results', 'paper_set': 'results', 'reading_list': 'results', 'final_set': 'results', 'identity': 'identity', 'merge': 'identity', 'version': 'identity', 'structure': 'network', 'role': 'network'}
    filled = {}
    for key in contract:
        extra = (st.get('contract_fill') or {}).get(key)
        if key in res and extra is None:
            filled[key] = 'same name'
            continue
        lk = key.lower()
        tgt = max(((a2, v) for a2, v in alias.items() if a2 in lk), key=lambda t: len(t[0]), default=(None, None))[1]
        if not tgt:   # a name that says nothing (field_1, part_a): try the field's own description
            ld = json.dumps(contract.get(key), ensure_ascii=False).lower()
            tgt = max(((a2, v) for a2, v in alias.items() if a2 in ld and len(a2) >= 4), key=lambda t: len(t[0]), default=(None, None))[1]
        if extra is not None:
            res[key] = extra
            filled[key] = 'written by the agent'
        elif tgt:
            res[key] = res[tgt]
            filled[key] = f'= {tgt}'
        else:
            res[key] = {'status': 'not_produced', 'reason': '没有对应的产出；见 status_notes'}
            filled[key] = 'not produced'
    res['contract_map'] = filled
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'result.json').write_text(json.dumps(file_layout(res, contract, filled), ensure_ascii=False, indent=1), encoding='utf-8')
    with open(out / 'evidence.csv', 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh)
        wr.writerow(['rank', 'doi', 'title', 'year', 'decision', 'matched_terms', 'reason', 'source_file', 'source_pointer', 'library'])
        for r in results:
            for s in r['sources']:
                wr.writerow([r['rank'], r['doi'], r['title'], r['year'], r['decision'], ' | '.join(f'{c}:{",".join(t)}' for c, t in r['relevance']['matched'].items()), r['relevance']['reason'], s['file'], s['pointer'], r['library']])
    with open(out / 'edges.csv', 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh)
        wr.writerow(['citing_doi', 'citing_id', 'cited_doi', 'cited_id', 'citing_in_sources', 'cited_in_sources', 'source_file', 'source_pointer', 'cited_text'])
        for e in (st.get('graph') or []):
            fa, ta = e.get('from'), e.get('to')
            wr.writerow([W[fa]['doi'] if fa in W else (fa if str(fa).startswith('10.') else ''), fa, W[ta]['doi'] if ta in W else (ta if str(ta).startswith('10.') else ''), ta,
                         bool(e.get('from_known')), bool(e.get('to_known')), e['file'], e['pointer'], (e.get('to_text') or '')[:200]])
    md = [f'# 检索结果 {res["case_id"]}（{status}）', '', f'问题：{res["question"]}', '', '## 检索轮次']
    md += [f'- {x["id"]}：{x["query"][:200]} → 命中 {x["matched"]}，新增 {x["new"]}' + (f'，过滤 {x["filtered_out"]}' if x['filtered_out'] else '') for x in res['search_log']]
    md += ['', f'## 文献清单（{len(results)} 篇，按与种子的关系分组）']
    for k2 in dict.fromkeys(r['relation'] for r in results):
        md += ['', f'### {k2}']
        for r in [x for x in results if x['relation'] == k2]:
            hop = r['trace'].get('reached_by', [{}])[0] if r['trace'].get('reached_by') else {}
            how = f'；来路：{hop.get("relation")}（{hop["evidence"][0]["file"]} {hop["evidence"][0]["pointer"]}）' if hop.get('evidence') else ''
            cue_ = f'；{r["trace"]["citing_cue"]["cue"]}（{r["trace"]["citing_cue"]["basis"]}）' if r['trace'].get('citing_cue') else ''
            md.append(f'- {r["citation"]} [{r["decision"]}]' + (f' — {r["relevance"]["reason"]}' if r['relevance']['reason'] else '') + how + cue_)
    md += ['', '## 状态说明'] + [f'- {n}' for n in status_notes] + ['', '## 不确定性'] + [f'- {u}' for u in res['uncertainty']]
    (out / 'result.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    return res


def build_result(st, case, out_dir, judgments=None, final=False):
    """Write result.json; if building it fails, never leave the case without one: keep the last good result
    (or write a minimal one with every contract field) marked partial, with the error in status_notes."""
    try:
        return _build_result(st, case, out_dir, judgments, final)
    except Exception as e:  # noqa: BLE001 — a partial, honest result beats a traceback and no file
        import traceback
        traceback.print_exc(limit=4)
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        p = out / 'result.json'
        try:
            res = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            res = None
        note = f'写结果这一步出错（{type(e).__name__}: {str(e)[:160]}）'
        if isinstance(res, dict) and res.get('results') is not None:
            note += '：保留上一步已写出的结果'
            res['status'] = 'partial'
            res.setdefault('status_notes', []).append(note)
        else:
            contract = case.get('output_contract') or {}
            res = {'case_id': case.get('case_id'), 'status': 'partial', 'results': [], 'status_notes': [note + '：还没有可交付的文献集'],
                   'uncertainty': [note], 'change_records': st.get('changes', []), 'sources_used': (st.get('meta') or {}).get('inventory', [])}
            for key in contract:
                res.setdefault(key, {'status': 'not_produced', 'reason': note})
            res['contract_map'] = {key: 'not produced (error)' for key in contract}
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'注意：{note}。result.json 仍在（status=partial）。换个选项重跑这一步（例如去掉刚加的参数）；不要手改 result.json')
        res.setdefault('screening', {'included': 0, 'uncertain': 0, 'excluded': [], 'rejected_not_in_sources': []})
        res.setdefault('contract_map', {})
        return res


def check(st, case, out_dir, materials):
    res = json.loads((Path(out_dir) / 'result.json').read_text(encoding='utf-8'))
    works = st.get('works', [])
    known = {w['doi'] for w in works if w['doi']} | {w['title'] for w in works}
    problems = []
    for r in file_results(res):
        if (r.get('doi') and r['doi'] not in known) or (not r.get('doi') and r.get('title') not in known):
            problems.append(f'第 {r["rank"]} 条不在任何来源记录里：{r.get("doi") or r.get("title")}')
        if not r.get('sources'):
            problems.append(f'第 {r["rank"]} 条没有来源定位')
        for s in r.get('sources', []):
            p = Path(s['file']) if os.path.isabs(s['file']) else Path(materials) / s['file']
            if not p.exists():
                problems.append(f'第 {r["rank"]} 条的来源文件不存在：{s["file"]}')
    for key in (case.get('output_contract') or {}):
        if key not in res:
            problems.append(f'合同字段缺失：{key}')
    if res.get('case_id') != case.get('case_id'):
        problems.append('case_id 不一致')
    dois = [r.get('doi') for r in file_results(res) if r.get('doi')]
    if len(dois) != len(set(dois)):
        problems.append('结果里有重复 DOI')
    return problems


# ----------------------------------------------------------------------------- CLI
def load_case(args):
    case = json.loads(Path(args.case).read_text(encoding='utf-8'))
    task = Path(args.task).read_text(encoding='utf-8', errors='replace') if getattr(args, 'task', None) and Path(args.task).exists() else ''
    return case, task


def main(argv=None):
    ap = argparse.ArgumentParser(prog='lit.py')
    ap.add_argument('--case', default=os.environ.get('LIT_CASE', '/input/case.json'))
    ap.add_argument('--task', default=os.environ.get('LIT_TASK', '/input/task.md'))
    ap.add_argument('--materials', default=os.environ.get('LIT_MATERIALS'))
    ap.add_argument('--work', default=os.environ.get('LIT_WORK', '/app/work'))
    ap.add_argument('--out', default=os.environ.get('LIT_OUT', '/app/output'))
    sub = ap.add_subparsers(dest='cmd')
    sub.add_parser('start').add_argument('--library', help='comma-separated files that hold the already-imported library (auto: .ris/.bib or names with library/import/zotero/existing)')
    p = sub.add_parser('search', help='multi-round search with a plan (see SKILL.md step 3)'); p.add_argument('--plan', required=True, help='plan.json: concepts[{name, required, terms[], weight}], prefer[], exclude[], year_range, types[], rounds[{id, concepts[], note}], k'); p.add_argument('--show', type=int, default=30)
    p = sub.add_parser('expand'); p.add_argument('--top', type=int, default=20)
    p = sub.add_parser('chase'); p.add_argument('--seeds', nargs='+'); p.add_argument('--depth', type=int, default=1); p.add_argument('--alias', action='append', default=[], help='ID=DOI, e.g. MED:34449189=10.1056/nejmoa2107038 when a citation list names its article only by PMID; say why in the result')
    p = sub.add_parser('live'); p.add_argument('--crossref'); p.add_argument('--europepmc'); p.add_argument('--rows', type=int, default=40)
    p = sub.add_parser('result', help='write result.json/result.md/evidence.csv and self-check')
    p.add_argument('--judgments', help='JSON list: {"wid" or "doi", "decision": include|exclude|uncertain, "reason", optional "priority" 0-3, optional "design" (overrides the automatic label), any other key kept in judgment_notes}. Ids not in the sources are rejected.')
    p.add_argument('--fill', help='JSON object {contract_field: value}: used for contract fields that need your own text (e.g. summary); a field with the same name as a built-in section replaces it only if you give it here')
    p.add_argument('--final', action='store_true', help='mark complete (only if judged results exist); without it status stays partial. With judgments, unjudged candidates are left out of the final list')
    p.add_argument('--judged-only', action='store_true', help='leave unjudged candidates out (by default they fill the remaining places after the judged ones, labelled unjudged)')
    p = sub.add_parser('review'); p.add_argument('--top', type=int, default=40); p.add_argument('--start', type=int, default=0); p.add_argument('--chars', type=int, default=260); p.add_argument('--linked', action='store_true', help='also papers reached only by citation tracking'); p.add_argument('--compact', action='store_true', help='one line per candidate')
    p = sub.add_parser('hop', help='multi-hop citation expansion from the seeds with pruning and a stop rule')
    p.add_argument('--plan', help='not needed: the plan of the last search is used'); p.add_argument('--seeds', nargs='+', help='seeds as DOI, PMID:123, PMC123, arXiv:2101.00001, OpenAlex W123 or a title; separate with | (or , when no title); default: seeds named in the task'); p.add_argument('--depth', type=int, default=2)
    p.add_argument('--direction', choices=['both', 'backward', 'forward'], default='both'); p.add_argument('--max-per-hop', type=int, default=40)
    p.add_argument('--min-relevance', type=float, help='with a search plan: drop new papers scoring below this')
    p.add_argument('--alias', action='append', default=[], help='ID=DOI when a citation list names its article only by PMID (state the reason)')
    p = sub.add_parser('related', help='papers tied to the seeds without citing them: co-citation, bibliographic coupling'); p.add_argument('--top', type=int, default=30)
    sub.add_parser('network', help='roles in the local network (foundational / bridge / recent) + network.svg / network_mermaid.md')
    p = sub.add_parser('path', help='shortest evidence paths between two papers'); p.add_argument('a', help='wid or DOI'); p.add_argument('b', help='wid or DOI'); p.add_argument('--k', type=int, default=3, help='how many paths to print')
    p = sub.add_parser('trace', help='one call: hop + related + network + evidence paths to the strongest related and farthest papers + a compact candidate list')
    p.add_argument('--depth', type=int, default=2); p.add_argument('--direction', choices=['both', 'backward', 'forward'], default='both')
    p.add_argument('--plan', help='not needed: the plan of the last search is used'); p.add_argument('--seeds', nargs='+'); p.add_argument('--alias', action='append', default=[]); p.add_argument('--max-per-hop', type=int, default=40)
    p.add_argument('--min-relevance', type=float); p.add_argument('--top', type=int, default=60, help='candidates listed at the end')
    sub.add_parser('check')
    sub.add_parser('show').add_argument('wid')
    a = ap.parse_args(argv)
    if isinstance(getattr(a, 'seeds', None), list):   # --seeds A B, --seeds A,B and --seeds 'A|title' all work
        a.seeds = '|'.join(a.seeds) if any(' ' in t or '|' in t for t in a.seeds) else ','.join(a.seeds)
    st = State(a.work)
    paths = st.get('paths') or {}
    if a.cmd != 'start' and paths:
        # after start, the recorded paths win over defaults or relative paths that point elsewhere
        for k in ('case', 'task', 'materials', 'out'):
            given = getattr(a, k)
            if paths.get(k) and (given is None or not Path(given).exists() or given in (ap.get_default(k),)):
                setattr(a, k, paths[k])
    if not a.case or not Path(a.case).exists():
        raise SystemExit(f'找不到 case.json：{a.case}（当前目录 {os.getcwd()}）。用绝对路径，例如 --case /input/case.json' + ('' if a.cmd == 'start' else '；或先运行 start'))
    case, task = load_case(a)
    materials = Path(a.materials or (Path(a.case).parent if a.case else '.'))
    if not (materials / 'materials').exists() and a.materials is None and (Path(a.case).parent / 'materials').exists():
        materials = Path(a.case).parent / 'materials'
    if a.materials is None and (Path(a.case).parent / 'materials').is_dir():
        materials = Path(a.case).parent / 'materials'
    materials = materials.resolve()

    if a.cmd == 'start':
        LISTS.clear(); API_ERRORS.clear()
        listed = case.get('materials') or []
        files = [m if isinstance(m, str) else (m.get('path') or m.get('file') or m.get('name')) for m in listed]
        files = [f for f in files if f]
        present = sorted(str(p.relative_to(materials)) for p in materials.rglob('*') if p.is_file() and not p.name.startswith('.') and p.name not in ('case.json',))
        files = files + [f for f in present if f not in files and not f.endswith(('task.md',))]
        recs, edges, notes, inv = ingest(materials, files)
        lib = set(a.library.split(',')) if a.library else {i['file'] for i in inv if i.get('kind') in ('ris', 'bibtex') or re.search(r'librar|import|zotero|existing|endnote|mendeley', i['file'], re.I)}
        works = dedup(recs, lib)
        graph = build_graph(works, recs, edges)
        sf = seed_fields(case)
        seeds, seeds_missing, seed_how = find_seeds(sf, works, recs) if sf else ([], [], {})
        if not seeds:   # no structured seed field, or none of its ids is in the sources: read the task text
            seeds, more_missing, seed_how = find_seeds((case.get('task') or '') + '\n' + task, works, recs)
            seeds_missing = seeds_missing + [x for x in more_missing if x not in seeds_missing]
        st.put('seed_how', seed_how)
        merged = [w for w in works if len(w['records']) > 1]
        meta = {'records': len(recs), 'inventory': inv, 'notes': notes, 'library_files': sorted(lib), 'lists': LISTS[:],
                'dedup': {'merged': sum(len(w['records']) - 1 for w in merged), 'examples': [{'doi': w['doi'], 'records': [f'{s["file"]} {s["pointer"]}' for s in w['sources']]} for w in merged[:10]]}}
        st.put('paths', {'case': str(Path(a.case).resolve()), 'task': str(Path(a.task).resolve()) if a.task and Path(a.task).exists() else None,
                         'materials': str(materials), 'out': str(Path(a.out).resolve()), 'work': str(Path(a.work).resolve())})
        for name, obj in (('records', recs), ('works', works), ('graph', graph), ('meta', meta), ('seeds', seeds), ('seeds_missing', seeds_missing)):
            st.put(name, obj)
        if seeds:
            st.put('chase', chase(works, graph, seeds, 1))
        log_change(st, 'start', records=len(recs), works=len(works), edges=len(graph), library=sorted(lib), seeds=[next(w['doi'] for w in works if w['wid'] == x) for x in seeds])
        res = build_result(st, case, a.out)   # an honest partial result exists from the first minute
        kinds = Counter(i['kind'] for i in inv)
        lists = {x['file']: x for x in LISTS}
        for i in inv:
            x = lists.get(i['file'])
            extra = f'，{"被引列表" if x["kind"] == "citation" else "参考文献列表"}，对象 {x["anchor"]}，共报告 {x["reported_total"]} 条' if x else ''
            libmark = '，已导入的文献库' if i['file'] in lib else ''
            print(f'  {i["file"]}：{i["kind"]}，记录 {i.get("records", 0)} 条，引用边 {i.get("edges", 0)} 条{extra}{libmark}')
        print(f'案例 {case.get("case_id")}；材料 {len(inv)} 个（{dict(kinds)}）；记录 {len(recs)} 条 → 去重后 {len(works)} 篇（合并 {meta["dedup"]["merged"]} 条重复）；引用边 {len(graph)} 条')
        print(f'已导入库文件：{sorted(lib) or "无"}；种子：{[w for w in seeds]} 找到 / {seeds_missing} 不在来源里')
        for k, n in dangling_anchors(graph):
            print(f'  注意：{n} 条引用关系指向 {k}，但没有任何记录带这个编号（缺 PMID↔DOI 对应）。确认是哪篇后用 chase --alias {k}=DOI 声明')
        print(f'元数据冲突 {sum(1 for w in works if w["conflicts"])} 篇；同题不同 DOI（版本）{sum(1 for w in works if w.get("versions"))} 篇；缺 DOI {sum(1 for w in works if not w["doi"])} 篇；缺摘要 {sum(1 for w in works if not w["abstract"])} 篇')
        for n in notes:
            print('  注意：' + n)
        print(f'合同字段：{list((case.get("output_contract") or {}).keys())}')
        tops = Counter(t for w in works for t in set(tokens(w['title'] or '')))
        print('标题高频词：' + ', '.join(f'{t}({n})' for t, n in tops.most_common(30)))
        print(f'已写出中间结果 {a.out}/result.json（status=partial）。路径已记下：之后的命令只需同一个 --work。下一步：写 plan.json 后 search。')
        return 0

    works = st.get('works')
    if works is None:
        raise SystemExit('先运行 start')
    W = {w['wid']: w for w in works}

    if a.cmd == 'search':
        plan = json.loads(Path(a.plan).read_text(encoding='utf-8'))
        st.put('plan', plan)
        linked = {c['work'] for c in (st.get('chase') or []) if c.get('work')}
        s = search(works, plan, {'seeds': set(st.get('seeds') or []), 'linked': linked})
        hist = st.get('search_history', [])
        hist.append({'time': time.strftime('%H:%M:%S'), 'rounds': [{k: r[k] for k in ('id', 'query', 'matched', 'new')} for r in s['rounds']]})
        st.put('search_history', hist)
        st.put('search', s)
        log_change(st, 'search', concepts={c['name']: len(c.get('terms', [])) for c in plan.get('concepts', [])}, rounds=[{k: r[k] for k in ('id', 'matched', 'new')} for r in s['rounds']], candidates=len(s['ranked']))
        build_result(st, case, a.out)
        for r in s['rounds']:
            print(f'{r["id"]}：命中 {r["matched"]}，本轮新增 {r["new"]}' + (f'，过滤 {r["filtered_out"]}' if r['filtered_out'] else '') + f'  {r["query"][:160]}')
        zero = [t for c in plan.get('concepts', []) for t in c.get('terms', []) if not s['term_df'].get(t)]
        if zero:
            print('一次也没命中的词（拼写？或来源里确实没有）：' + ', '.join(zero[:20]))
        print(f'\n候选 {len(s["ranked"])} 篇，前 {a.show} 篇：')
        for i, r in enumerate(s['ranked'][:a.show], 1):
            w = W[r['wid']]
            print(f'{i:2d}. {r["wid"]} [{r["score"]}] {w["title"][:110]} | {w["year"]} | {(w["venue"] or "")[:30]} | {w["type"]} | doi:{w["doi"]}' + (' | 库中已有' if w['in_library'] else '') + (f' | 冲突:{",".join(c["field"] for c in w["conflicts"])}' if w['conflicts'] else ''))
        return 0

    if a.cmd == 'expand':
        s, plan = st.get('search') or {}, st.get('plan') or {}
        sug = expand_terms(works, [r['wid'] for r in s.get('ranked', [])], plan, a.top)
        st.put('expand', sug)
        print(f'候选扩展词（来自当前前 {a.top} 篇，均不在计划里；采用前先判断是否同义或该排除）：')
        print('  原文定义的缩写：' + ('；'.join(f'{x["term"]} = {x["long_form"]}（{x["seen_in_top"]} 篇）' for x in sug['abbreviations']) or '无'))
        print('  反复出现的专名（试验/数据集/方法名）：' + ('、'.join(f'{x["term"]}（{x["seen_in_top"]}）' for x in sug['names']) or '无'))
        print('  共现短语：' + ('、'.join(f'{x["term"]}（{x["in_top"]}/{x["in_all"]}）' for x in sug['phrases']) or '无'))
        return 0

    if a.cmd == 'chase':
        seeds = [w['wid'] for w in works if a.seeds and w['doi'] in {norm_doi(x) for x in a.seeds.split(',')}] if a.seeds else (st.get('seeds') or [])
        if not seeds:
            raise SystemExit('没有可用的种子：用 --seeds DOI,DOI 指定（必须在来源里）')
        st.put('seeds', seeds)
        aliases = dict(st.get('aliases') or {})
        for x in a.alias:
            k, _, d = x.partition('=')
            aliases[k.strip()] = norm_doi(d)
        if aliases:
            st.put('aliases', aliases)
            recs = st.get('records', [])
            # rebuild the graph with the declared correspondences (raw edges are re-read from the records' files)
            files = [i['file'] for i in (st.get('meta') or {}).get('inventory', []) if i.get('kind') != 'missing']
            _, edges, _, _ = ingest(materials, files)
            st.put('graph', build_graph(works, recs, edges, aliases))
        c = chase(works, st.get('graph', []), seeds, a.depth)
        st.put('chase', c)
        log_change(st, 'chase', seeds=[W[x]['doi'] for x in seeds], depth=a.depth, links=len(c), aliases=aliases)
        build_result(st, case, a.out)
        known = [x for x in c if x.get('work')]
        with_doi = [x for x in c if not x.get('work') and x.get('doi')]
        text_only = [x for x in c if not x.get('work') and not x.get('doi')]
        print(f'种子 {len(seeds)} 篇，引用关系 {len(c)} 条：对应到来源里文献的 {len(known)} 条（{len({x["work"] for x in known})} 篇）；'
              f'有 DOI 但来源里没有这篇题录的 {len(with_doi)} 条；只有文字或对象不明的 {len(text_only)} 条')
        for k, n in dangling_anchors(st.get('graph', [])):
            print(f'  {n} 条关系指向 {k}，来源里对不上任何文献。确认是哪篇后用 --alias {k}=DOI 声明，并在结果里写明依据')
        for x in known[:40]:
            w = W[x['work']]
            print(f'  {x["direction"]} {W[x["seed"]]["doi"]} → {x["work"]} {w["title"][:90]} ({w["year"]}) doi:{w["doi"]}' + ('  [经声明的对应]' if x.get('via_alias') else ''))
        return 0

    if a.cmd == 'live':
        got = live(a.work, a.crossref, a.europepmc, a.rows)
        st.put('live', (st.get('live') or []) + got)
        for g in got:
            print(('成功 ' + g['file']) if g['ok'] else ('失败 ' + g['error']))
        if any(g['ok'] for g in got):
            print('把保存的文件当作新材料：重新运行 start --materials 指向同时含原材料和 raw_live 的目录，或复制进材料目录')
        return 0

    if a.cmd == 'result':
        J = json.loads(Path(a.judgments).read_text(encoding='utf-8')) if a.judgments else []
        if isinstance(J, dict):
            J = J.get('judgments') or [dict(v, wid=k) for k, v in J.items()]
        st.put('judged_only', bool(a.judged_only))
        if a.fill:
            st.put('contract_fill', json.loads(Path(a.fill).read_text(encoding='utf-8')))
        log_change(st, 'result', judgments=len(J), decisions=dict(Counter(j.get('decision', '?') for j in J)), fill=sorted((st.get('contract_fill') or {}).keys()), final=bool(a.final))
        res = build_result(st, case, a.out, J, final=a.final)
        try:
            probs = check(st, case, a.out, materials)
        except Exception as e:  # noqa: BLE001
            probs = [f'自查本身出错（{type(e).__name__}: {str(e)[:120]}），result.json 已写出']
        sc = res.get('screening') or {}
        print(f'result.json：status={res.get("status")}，结果 {len(file_results(res))} 篇（纳入 {sc.get("included")}，存疑 {sc.get("uncertain")}，排除 {len(sc.get("excluded") or [])}，拒收 {len(sc.get("rejected_not_in_sources") or [])}）；合同字段 {res.get("contract_map")}')
        for r in res.get('results') or []:
            print(f'  {r.get("rank", 0):2d}. [{r.get("decision")}|{r.get("design")}|{r.get("library")}] {(r.get("title") or "")[:90]} ({r.get("year")}) doi:{r.get("doi")}')
        print('自查：' + ('通过' if not probs else '；'.join(probs)))
        return 0 if not probs else 1

    if a.cmd == 'trace':
        base = ['--work', a.work, '--case', a.case, '--out', a.out] + (['--task', a.task] if a.task else []) + (['--materials', str(materials)] if a.materials else [])
        hop_args = ['hop', '--depth', str(a.depth), '--direction', a.direction, '--max-per-hop', str(a.max_per_hop)] + (['--seeds', a.seeds] if a.seeds else []) \
            + [x for al in a.alias for x in ('--alias', al)] + (['--min-relevance', str(a.min_relevance)] if a.min_relevance is not None else [])
        print('══ 1/5 多层追踪'); rc = main(base + hop_args)
        if rc:
            return rc
        def step(args):
            # a later step that cannot run (too few papers for a network, no co-citation) must not stop the trace
            try:
                return main(base + args)
            except SystemExit as e:
                print(f'  （跳过：{e}）')
            except Exception as e:  # noqa: BLE001
                print(f'  （这一步出错，已跳过：{type(e).__name__}: {str(e)[:120]}；其余步骤照常）')
        print('\n══ 2/5 关联文献'); step(['related', '--top', '15'])
        print('\n══ 3/5 网络角色'); step(['network'])
        st2 = State(a.work)
        seeds_ = st2.get('seeds') or []
        seen_ = (st2.get('hop') or {}).get('seen', {})
        far = sorted([n for n, v in seen_.items() if v['hop'] >= 2], key=lambda n: -seen_[n].get('score', 0))[:2]
        rel_ = [x['node'] for x in (st2.get('related') or [])][:3]
        far = [n for n in far if n not in rel_]
        print('\n══ 4/5 证据路径（种子 → 最强关联 / 最远层的文献）')
        W2 = {w['wid'] for w in st2.get('works', [])}
        targets = [t for t in rel_ + far if t in W2]   # papers known only by an id have no record to explain
        for sd in seeds_[:2]:
            for tgt in targets:
                if tgt != sd:
                    step(['path', sd, tgt, '--k', '1'])
        print('\n══ 5/5 候选清单（关系：出处 = 种子引用的；后续 = 引用种子的，附“使用/改进/综合/质疑”线索；平行 = 共被引/耦合；第 N 层 = 间接）')
        return step(['review', '--top', str(a.top), '--compact']) or 0

    if a.cmd in ('hop', 'related', 'network', 'path'):
        if a.cmd == 'hop' and a.alias:
            aliases = dict(st.get('aliases') or {})
            for x in a.alias:
                k, _, d = x.partition('=')
                aliases[k.strip()] = norm_doi(d)
            st.put('aliases', aliases)
            files = [i['file'] for i in (st.get('meta') or {}).get('inventory', []) if i.get('kind') != 'missing']
            _, edges, _, _ = ingest(materials, files)
            st.put('graph', build_graph(works, st.get('records', []), edges, aliases))
        g = citegraph.G(st.get('graph', []))
        lab = lambda n: (W[n]['label'] if n in W else n)
        def wid_of(x):
            if x in W:
                return x
            d = norm_doi(x)
            return next((w['wid'] for w in works if d and w['doi'] == d), None)
        if a.cmd == 'hop':
            seed_toks = [x for x in (a.seeds.split('|') if a.seeds and '|' in a.seeds else (a.seeds or '').split(',')) if x.strip()]
            res_ = [resolve_seed(x, works, st.get('records', [])) for x in seed_toks]
            seeds = [r_[0] for r_ in res_] if a.seeds else (st.get('seeds') or [])
            if a.seeds:
                st.put('seed_how', {r_[0]: f'{x.strip()} → {r_[1]}' for x, r_ in zip(seed_toks, res_) if r_[0]})
            missing = [x for x, w in zip(seed_toks, seeds) if not w] if a.seeds else []
            seeds = [x for x in seeds if x]
            if not seeds:
                raise SystemExit('没有可用的种子：用 --seeds DOI,DOI 指定（必须在来源里）' + (f'；找不到 {missing}' if missing else ''))
            st.put('seeds', seeds)
            rel = {r['wid']: r['score'] for r in (st.get('search') or {}).get('ranked', [])}
            prior = {w['wid']: round(0.4 * math.log10(1 + (w['cited_by'] or 0)), 3) for w in works}
            seen, hops, stop = citegraph.hop_expand(g, seeds, a.depth, a.direction, rel, a.max_per_hop, a.min_relevance, prior)
            no_links = [W[x]['doi'] for x in seeds if not g.out.get(x) and not g.inn.get(x)]
            no_fwd = [W[x]['doi'] for x in seeds if not g.inn.get(x)]
            st.put('hop', {'seen': seen, 'hops': hops, 'stop': stop, 'depth': a.depth, 'direction': a.direction, 'max_per_hop': a.max_per_hop, 'min_relevance': a.min_relevance,
                           'seeds_without_links': no_links, 'seeds_without_forward': no_fwd})
            log_change(st, 'hop', seeds=[W[x]['doi'] for x in seeds], depth=a.depth, direction=a.direction, hops=hops, stop=stop)
            build_result(st, case, a.out)
            print(f'种子 {[W[x]["doi"] for x in seeds]}；方向 {a.direction}，最多 {a.depth} 层，每层保留 {a.max_per_hop}')
            for h in hops:
                print(f'  第 {h["hop"]} 层：连到 {h["reached"]} 篇新文献，保留 {h["kept"]}（向后 {h["backward"]}、向前 {h["forward"]}），剪掉 {h["pruned"]}')
            print(f'  停止：{stop}')
            if no_fwd:
                print(f'  注意：{no_fwd} 在来源里没有任何施引文献（新文献或数据源没给被引列表）：前向追踪对它是空的，不是结果为零')
            for k2, n in dangling_anchors(st.get('graph', [])):
                print(f'  注意：{n} 条关系指向 {k2}，来源里对不上文献；确认后用 --alias {k2}=DOI')
            near = sorted([(v['hop'], -v.get('score', 0), n) for n, v in seen.items() if v['hop'] > 0])[:25]
            for hop_, sc, n in near:
                v = seen[n]['via'][0]
                print(f'  [{hop_}] {n} {lab(n)[:80]} ← {v["direction"]} 自 {v["from"]}（{v["evidence"][0]["file"]} {v["evidence"][0]["pointer"]}）')
            return 0
        if a.cmd == 'related':
            seeds = st.get('seeds') or []
            if not seeds:
                raise SystemExit('先 hop 指定种子')
            r = citegraph.related(g, seeds, a.top)
            st.put('related', r)
            log_change(st, 'related', found=len(r))
            build_result(st, case, a.out)
            print(f'不直接引用、也不被种子引用，但与种子有关联的文献 {len(r)} 篇（共被引 = 被同一批文献一起引用；耦合 = 共享参考文献）：')
            for x in r[:a.top]:
                sig = '；'.join(f'{k2} {v["n"]} 篇（强度 {v["strength"]}）' for k2, vs in x['signals'].items() for v in vs)
                print(f'  {x["node"]} {lab(x["node"])[:80]} | {sig}')
            return 0
        if a.cmd == 'network':
            seeds = st.get('seeds') or []
            hop = st.get('hop') or {}
            local = set(hop.get('seen', {})) | {x['node'] for x in (st.get('related') or [])} | set(seeds)
            if len(local) < 3:
                raise SystemExit(f'本地网络只有 {len(local)} 篇，太小，不画网络图（不影响追踪结果）')
            year = {w['wid']: w['year'] for w in works}
            R = citegraph.roles(g, local, seeds, year)
            st.put('network', R)
            side = {n: ('related' if n in {x['node'] for x in (st.get('related') or [])} else (hop.get('seen', {}).get(n, {}).get('via') or [{}])[0].get('direction', 'other')) for n in local if n not in seeds}
            role1 = {}
            for role in ('recent', 'bridge', 'foundational'):
                for x in R[role]:
                    role1[x['node']] = role
            for x in (st.get('related') or []):
                role1.setdefault(x['node'], 'related')
            core = set(seeds) | set(role1) | {n for n, v in hop.get('seen', {}).items() if v.get('hop') == 1}
            core = set(list(sorted(core, key=lambda n: (n not in seeds, n not in role1)))[:70])
            edges = [(x, y) for x in core for y in g.out.get(x, ()) if y in core]
            labels = {n: (f'{family(W[n]["authors"][0]) if W[n]["authors"] else ""} {W[n]["year"] or ""}'.strip() or lab(n)[:24]) if n in W else n for n in core}
            out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
            pth = (st.get('cite_paths') or [{}])[0].get('nodes', []) if st.get('cite_paths') else []
            (out / 'network.svg').write_text(citegraph.svg({n: side.get(n, 'other') for n in core}, edges, labels, role1, seeds, pth), encoding='utf-8')
            (out / 'network_mermaid.md').write_text('# Citation network (Mermaid; arrow = cites)\n\n```mermaid\n' + citegraph.mermaid(edges, labels) + '```\n', encoding='utf-8')
            png = None
            for tool in (['rsvg-convert', '-o', str(out / 'network.png'), str(out / 'network.svg')], ['magick', str(out / 'network.svg'), str(out / 'network.png')]):
                if shutil.which(tool[0]):
                    try:
                        subprocess.run(tool, check=True, capture_output=True, timeout=60); png = str(out / 'network.png'); break
                    except Exception:
                        pass
            st.put('network_files', {'svg': 'network.svg（与 result.json 同目录）', 'mermaid': 'network_mermaid.md', 'png': 'network.png' if png else None, 'nodes_drawn': len(core), 'edges_drawn': len(edges)})
            log_change(st, 'network', nodes=R['size'], drawn=len(core))
            build_result(st, case, a.out)
            for role, name in (('foundational', '奠基（本地网络里被引最多、早于种子）'), ('bridge', '桥接（连接不同部分）'), ('recent', '近期（最近两年、引用网络内文献）')):
                print(name + '：' + ('；'.join(f'{x["node"]} {lab(x["node"])[:50]}（{x["year"]}，网络内被引 {x["local_citations"]}，中介 {x["betweenness"]}）' for x in R[role][:6]) or '无'))
            print(f'网络 {R["size"]}；图：{out / "network.svg"}' + (f'、{png}' if png else '（没有 SVG→PNG 转换工具，只出 SVG 和 Mermaid）'))
            return 0
        if a.cmd == 'path':
            x, y = wid_of(a.a), wid_of(a.b)
            if not x or not y:
                raise SystemExit(f'在来源里找不到：{[v for v, w in ((a.a, x), (a.b, y)) if not w]}')
            ps = citegraph.paths(g, x, y)
            allp = [p for p in (st.get('cite_paths') or []) if not (p['a'] == x and p['b'] == y)]
            allp.insert(0, {'a': x, 'b': y, 'found': ps, 'nodes': [x] + [h['to'] for h in ps[0]['hops']] if ps else []})
            st.put('cite_paths', allp[:20])
            log_change(st, 'path', a=W[x]['doi'], b=W[y]['doi'], found=len(ps))
            build_result(st, case, a.out)
            if not ps:
                print(f'{lab(x)[:60]} 与 {lab(y)[:60]} 之间在 4 跳内没有引用路径（来源里的引用数据不足以连通，不代表两者无关）')
            for p in ps[:a.k]:
                print(f'{lab(x)[:40]} ⇢ {lab(y)[:40]}：{p["kind"]}，{p["length"]} 跳' + (f'（另有 {len(ps) - a.k} 条同长路径）' if len(ps) > a.k else ''))
                for h in p['hops']:
                    print(f'   {lab(h["from"])[:50]} → {lab(h["to"])[:50]}：{h["relation"].replace(h["from"], "前者").replace(h["to"], "后者")}（{h["direction"]}；{h["evidence"][0]["file"]} {h["evidence"][0]["pointer"]}；{h["attested_in"]} 个文件印证）')
            return 0

    if a.cmd == 'review':
        srch = st.get('search') or {}
        ranked = srch.get('ranked', [])
        ids = [r['wid'] for r in ranked]
        if a.linked:
            ids += [c['work'] for c in (st.get('chase') or []) if c.get('work') and c['work'] not in ids]
        seen_h = (st.get('hop') or {}).get('seen', {})
        relm = {x['node']: x for x in (st.get('related') or [])}
        # citation tracking: candidates come from the expansion (nearest hop first) and the related papers
        ids += [n for n, v in sorted(seen_h.items(), key=lambda kv: (kv[1]['hop'], -kv[1].get('score', 0))) if v['hop'] > 0 and n in W and n not in ids]
        ids += [n for n in relm if n in W and n not in ids]
        ids = list(dict.fromkeys(ids))
        R = {r['wid']: r for r in ranked}
        print(f'待判断候选 {len(ids)} 篇（显示 {a.start + 1}–{min(len(ids), a.start + a.top)}）。判断写进 judgments.json：wid、decision(include|exclude|uncertain)、reason，可选 priority 0–3、design（覆盖自动标注）')
        if a.compact:
            seeds_ = st.get('seeds') or []
            for i, wid in enumerate(ids[a.start:a.start + a.top], a.start + 1):
                w = W[wid]
                sv = seen_h.get(wid, {})
                via = (sv.get('via') or [{}])[0]
                if wid in relm:
                    rel_ = '平行(' + ','.join(f'{k2}{x["n"]}' for k2, xs in relm[wid]['signals'].items() for x in xs) + ')'
                elif sv.get('hop') == 1:
                    rel_ = '出处' if via.get('direction') == 'backward' else '后续:' + citing_cue(w, next((e.get('context') for e in st.get('graph', []) if e.get('from') == wid and e.get('to') in seeds_ and e.get('context')), None))['cue']
                else:
                    rel_ = f'第{sv.get("hop", "?")}层'
                print(f'{i:3d}. {wid} | {rel_} | {w["year"] or "?"} | {w["design"]} | 被引{w["cited_by"] or 0} | {(w["title"] or w.get("label") or "")[:90]}' + (' | 仅参考文献条目' if w.get('reference_only') else '') + (' | 库中已有' if w['in_library'] else ''))
            return 0
        for i, wid in enumerate(ids[a.start:a.start + a.top], a.start + 1):
            w, r = W[wid], R.get(wid, {})
            flags = [x for x in ['库中已有' if w['in_library'] else '', '有冲突:' + ','.join(c['field'] for c in w['conflicts']) if w['conflicts'] else '', '预印本' if w.get('is_preprint') else '', '有其他版本' if w.get('versions') else '', '; '.join(w['notes'])[:60]] if x]
            print(f'\n{i}. {wid} | {w["year"]} | {(w["venue"] or "-")[:40]} | 设计:{w["design"]}（{w["design_basis"][:50]}） | 被引 {w["cited_by"] or 0} | 分 {r.get("score", "-")} | doi:{w["doi"] or "无"}' + (f' | {" | ".join(flags)}' if flags else ''))
            print(f'   {w["title"] or w.get("label")}')
            if r.get('matched'):
                print('   命中：' + '；'.join(f'{c}: {",".join(sorted({h["term"] for h in hs}))}' for c, hs in r['matched'].items()))
            if wid in seen_h and seen_h[wid]['hop'] > 0:
                v = seen_h[wid]['via'][0]
                fw = W.get(v['from'], {})
                print(f'   追踪：第 {seen_h[wid]["hop"]} 层，{v["direction"]}（{"引用" if v["direction"] == "forward" else "被引用于"} {(fw.get("doi") or v["from"])}），{v["evidence"][0]["file"]} {v["evidence"][0]["pointer"]}；连到已访问文献 {seen_h[wid].get("support")} 篇')
            if wid in relm:
                print('   关联：' + '；'.join(f'{k2} {x["n"]} 篇（强度 {x["strength"]}）' for k2, xs in relm[wid]['signals'].items() for x in xs))
            if W[wid].get('reference_only'):
                print('   元数据：只来自参考文献条目（未经登记机构核对）')
            print(f'   摘要：{(w["abstract"] or "（来源里没有摘要）")[:a.chars]}')
        return 0

    if a.cmd == 'check':
        probs = check(st, case, a.out, materials)
        print('自查通过' if not probs else '\n'.join(probs))
        return 0 if not probs else 1

    if a.cmd == 'show':
        w = W.get(a.wid) or next((x for x in works if x['doi'] == norm_doi(a.wid)), None)
        print(json.dumps(w, ensure_ascii=False, indent=1) if w else '没有这篇')
        return 0
    ap.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
