#!/usr/bin/env python3
"""kbqa.py — question answering over a research file library with version-aware, paragraph-level citations.

Built on rfl.py (same folder): inventory, sha256, permissions, metadata with sources, duplicates by content and
version chains. kbqa adds: every readable file cut into passages with coordinates (file, version, page, paragraph,
lines); BM25 retrieval that prefers current versions and folds identical copies; per-question evidence with
coverage of the question's terms, conflicts between versions/files and missing terms; a checker that verifies
each cited passage and quote of the agent's answer; a contract-complete result.json.

记什么: work/kb.json (passages + index), work/ask.json (evidence per question), out/result.json, out/answers.md,
        out/evidence.csv (one row per citation), work/passages.jsonl (every passage with coordinates, for re-checking)
怎么用:  K="python3 kbqa.py --case /input/case.json --work /app/work --out /app/output"
         $K start ; $K ask --all ; (write answers.json) ; $K answer --answers answers.json ; $K result --final
"""
import argparse
import contextlib
import csv
import html
import io
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rfl  # noqa: E402
rfl.QA_MODE = True      # every command of kbqa, not only start

VERSION = '1.7.0'
STOP = set('the a an of in on for and or to is are was were be been by with as at from that this these those it its which what who whom where when '
           'how why does do did can could should would will shall may might must about into than then there their they them we our you your i '
           'file files document documents version versions latest current find list show give tell please answer question according based many much'.split())
ZH_STOP = re.compile(r'哪个|哪些|哪份|哪一|什么|怎么|如何|是否|多少|找出|列出|检索|根据|请|的|是|了|和|与|及|在|中|里|对|吗|呢|这|那|文件|资料|版本|最新|当前|问题|现行|原因|为什么|怎样|分别|数值|请问|被|把|为')


# ============================================================================ text of a file, with coordinates
TABLE_LINE = re.compile(r'^\|?[\s:|-]*-{2,}[\s:|-]*\|?$')


def paragraphs(text, markdown=False):
    """(paragraph number, first line, last line, text, header of the table) — blank lines separate paragraphs, a long paragraph is cut at sentence ends, a table into rows"""
    blocks, buf, code = [], [], False
    lines = text.splitlines()
    for i, l in enumerate(lines + [''], 1):
        if markdown and l.lstrip().startswith(('```', '~~~')):
            code = not code
        if markdown and not code and re.match(r'#{1,6}\s', l):            # a heading is a block of its own, also without a blank line around it
            blocks += [buf] if buf else []
            blocks.append([(i, l.strip())])
            buf = []
        elif l.strip():
            buf.append((i, l.strip()))
        elif buf:
            blocks.append(buf)
            buf = []
    if len(blocks) == 1 and len(lines) > 12 and not TABLE_LINE.match(blocks[0][1][1] if len(blocks[0]) > 1 else ''):          # no blank lines at all: groups of 6 lines
        blocks = [g for g in ([(i + k + 1, l.strip()) for k, l in enumerate(lines[i:i + 6]) if l.strip()] for i in range(0, len(lines), 6)) if g]
    res = []
    for pn, b in enumerate(blocks, 1):
        if len(b) > 2 and b[0][1].startswith('|') and TABLE_LINE.match(b[1][1]):                # a Markdown table: one passage per row, the header goes with it
            res += [(f'{pn}.{k}', n, n, l, b[0][1]) for k, (n, l) in enumerate(b[2:], 1)]
            continue
        t, at = '', []                         # at: where each line begins in the joined text, so that a piece knows its own lines
        for n, l in b:
            t += ' ' if t else ''
            at.append((len(t), n))
            t += l
        pieces = pieces_of(t, [x for (x, _), (_, l) in zip(at, b) if LIST_ITEM.match(l)])
        for k, (f, g) in enumerate(pieces, 1):
            own = [n for (x, n), y in zip(at, [x for x, _ in at[1:]] + [len(t) + 1]) if x < g and y > f + 1]
            res.append((str(pn) if len(pieces) == 1 else f'{pn}.{k}', own[0] if own else b[0][0], own[-1] if own else b[-1][0], t[f:g], None))
    return res


LIST_ITEM = re.compile(r'(?:[-*+•·]|\d{1,3}[.)、]|[(（\[]\d{1,3}[)）\]])\s*(?=\S)')
SENTENCE_END = re.compile(r'(?<=[.!?;])\s+(?![{(\[]|doi\b|https?:)|(?<=[。！？；])\s*(?![{(\[（【」』”’）)]|doi\b)', re.I)      # a reference after the full stop stays with its sentence


def pieces_of(t, items=(), size=320):
    """(start, end) of the pieces of one paragraph (¶3.2 = paragraph 3, piece 2): up to ~size characters whole; a longer one is cut between
    list items, and only an item or a text that is itself longer at sentence ends (not inside a formula). A piece is always a verbatim part of the paragraph."""
    if len(t) <= size:
        return [(0, len(t))]
    out, starts = [], sorted({0, *items})
    for a, b in zip(starts, starts[1:] + [len(t)]):
        ends = [m.end() + a for m in SENTENCE_END.finditer(t[a:b])] if b - a > size else []
        ends = [e for e in ends if '$' not in t[a:b] or len(re.findall(r'(?<!\\)\$', t[a:e])) % 2 == 0 and t[a:e].count('$$') % 2 == 0]      # never inside $a; b$
        for k, (x, y) in enumerate(zip([a] + ends, ends + [b])):
            joins = out and y - out[-1][0] <= size and (k or b - a <= size)          # a long item begins a piece of its own
            if joins:
                out[-1][1] = y
            else:
                out.append([x, y])
            while out[-1][1] - out[-1][0] > 2 * size:                                # no sentence end for a long stretch
                x0, y0 = out[-1]
                cut = t.rfind(' ', x0 + size // 2, x0 + size) + 1 or x0 + size
                out[-1:] = [[x0, cut], [cut, y0]]
    res = []
    for x, y in out:
        s = t[x:y]
        if s.strip():
            res.append((x + len(s) - len(s.lstrip()), x + len(s.rstrip())))
    return res


def passages_of(it):
    """every passage of one file with its coordinates; [] plus a reason when the file has no searchable text"""
    p, kind, fid = Path(it['_abs']), it.get('type'), it['id']
    out = []
    if it['status'] != 'ok':
        return [], f'not read: {it["status"]}'
    try:
        if kind == 'pdf':
            pages, how = rfl.pdftext.pdf_pages(p)
            for pg, t in enumerate(pages, 1):
                for pn, a, b, txt, hdr in paragraphs(t):
                    out.append({'pid': f'{fid}:p{pg}:¶{pn}', 'page': pg, 'para': pn, 'lines': f'{a}-{b}', 'text': txt, **({'columns': hdr} if hdr else {})})
            return out, how if out else f'{how}; not searchable'
        if kind == 'docx':
            import zipfile
            with zipfile.ZipFile(p) as z:
                x = z.read('word/document.xml').decode('utf-8', 'ignore')
            n = 0
            for para in re.findall(r'<w:p[ >].*?</w:p>', x, re.S):
                t = html.unescape(''.join(' ' if m.group(1) else m.group(2) for m in re.finditer(r'<w:(?:(tab|br)\b[^>]*/>|t(?: [^>]*)?>(.*?)</w:t>)', para, re.S))).strip()
                if t:
                    n += 1
                    out.append({'pid': f'{fid}:¶{n}', 'para': str(n), 'text': t})
            return out, 'word/document.xml paragraphs'
        if kind == 'pptx':
            import zipfile
            with zipfile.ZipFile(p) as z:
                slides = sorted((n for n in z.namelist() if re.match(r'ppt/slides/slide\d+\.xml$', n)), key=lambda s: int(re.findall(r'\d+', s)[-1]))
                for s in slides:
                    t = html.unescape(' '.join(re.findall(r'<a:t>(.*?)</a:t>', z.read(s).decode('utf-8', 'ignore'))))
                    if t.strip():
                        k = int(re.findall(r'\d+', s)[-1])
                        out.append({'pid': f'{fid}:slide{k}', 'page': k, 'text': t.strip()})
            return out, 'slides'
        if kind == 'xlsx':
            rows = rfl.xlsx_rows(p)
            hdr = rows[0] if rows else []
            for i, r in enumerate(rows[1:2001], 2):
                t = '; '.join(f'{hdr[j] if j < len(hdr) else j}={v}' for j, v in enumerate(r) if str(v).strip())
                if t:
                    out.append({'pid': f'{fid}:row{i}', 'row': i, 'text': t})
            return out, 'first sheet, one passage per row (header joined)'
        if kind in ('csv', 'tsv'):
            t, _ = rfl.read_text(p)
            lines, dl = t.splitlines(), '\t' if kind == 'tsv' else ','
            hdr, start = rfl.table_head(lines, dl)
            for i, l in enumerate(lines[:start], 1):                                # comment lines above the header: units, instrument, how it was computed
                if rfl.COMMENT.match(l):
                    out.append({'pid': f'{fid}:row{i}', 'row': i, 'text': l.strip(' #%"\t,'), 'raw_line': l})
            rows = [[]] * start + list(csv.reader(lines[start:], delimiter=dl))
            raw = lines if len(lines) == len(rows) else []                        # no line breaks inside cells: row number = line number
            for i, r in enumerate(rows[start:start + 2000], start + 1):
                if r and rfl.COMMENT.match(r[0]):
                    out.append({'pid': f'{fid}:row{i}', 'row': i, 'text': dl.join(r).strip(' #%"\t,'), **({'raw_line': raw[i - 1]} if raw else {})})
                    continue
                txt = '; '.join(f'{hdr[j] if j < len(hdr) else j}={v}' for j, v in enumerate(r) if str(v).strip())
                if txt:
                    out.append({'pid': f'{fid}:row{i}', 'row': i, 'text': txt, **({'raw_line': raw[i - 1]} if raw else {})})
            return out, 'one passage per row (header joined)' + ('; first 2000 rows' if len(rows) > 2001 else '')
        if kind in ('text', 'markdown', 'latex', 'code', 'json', 'jsonl', 'xml/html', 'bibtex', 'ris'):
            t, _ = rfl.read_text(p)
            if kind == 'xml/html':
                t = html.unescape(re.sub(r'(?s)<(script|style)\b.*?</\1>|<!--.*?-->|<[^>]+>', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), t))      # line numbers stay
            sect = None
            for pn, a, b, txt, hdr in paragraphs(t, kind == 'markdown'):
                h = re.match(r'^(#{1,6})\s+(.*)', txt) if kind == 'markdown' else None
                if h:
                    sect = h.group(2)[:80]
                out.append({'pid': f'{fid}:L{a}-{b}', 'para': pn, 'lines': f'{a}-{b}', 'text': txt, **({'section': sect} if sect else {}), **({'columns': hdr} if hdr else {})})
            used = Counter()                       # two pieces of one long line have the same line number: the second is L12-12.2
            for p in out:
                used[p['pid']] += 1
                p['pid'] += f'.{used[p["pid"]]}' if used[p['pid']] > 1 else ''
            return out, 'paragraphs separated by blank lines'
    except Exception as e:
        return [], f'text extraction failed: {type(e).__name__}: {str(e)[:120]}'
    return [], f'type {kind}: no text to search (binary)'


# ============================================================================ retrieval
SUFFIX = ('ational', 'ations', 'ation', 'ments', 'ment', 'ings', 'ing', 'ions', 'ion', 'ness', 'ers', 'er', 'ies', 'ed', 'es', 'ly', 's')


def stem(w):
    if len(w) <= 4 or re.search(r'\d', w):
        return w
    if w.endswith(('eed', 'eeds')):              # speed, feed: not a past tense
        return w.rstrip('s')
    for suf in SUFFIX:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)] + ('y' if suf == 'ies' else '')
            break
    return w[:-1] if len(w) > 4 and w.endswith('e') else w


def toks(s):
    s = rfl.unicodedata.normalize('NFKC', s or '').lower().replace('_', ' ')
    out = []
    for w in re.findall(r'[a-z][a-z0-9.+-]*[a-z0-9]|[a-z]|\d+(?:\.\d+)?', s):
        w = w.strip('.-_+')
        if not w or w in STOP:
            continue
        out.append(stem(w))
    for run in re.findall(r'[一-鿿]+', s):
        run = ZH_STOP.sub(' ', run)
        for part in run.split():
            out += [part[i:i + 2] for i in range(len(part) - 1)] or [part]
    return out


def numbers(s):
    return set(re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', s or ''))


values = rfl.values
DAY = re.compile(r'(?<![\w-])\d{4}-\d{2}(?:-\d{2})?(?![\w-])')          # a date that stands alone, not the middle of CVE-2026-25645
WORD = re.compile(r'[A-Za-z0-9]+(?:[-_‑–][A-Za-z0-9]+)*')
names = lambda t: [w for w in WORD.findall(rfl.unicodedata.normalize('NFKC', t or '')) if w[0].isalpha() and re.search(r'\d', w)]


def wrong_names(claim, seen, allowed):
    """IL-6 in the claim while the cited text only has IL-10, SHA-1 for SHA-256: a name with digits whose sister stands there and it does not.
    A name without a sister is left alone: it may be another way to write something (PbI2 for lead iodide)"""
    form = lambda t: re.sub(r'[-_‑–]', '', t).lower()
    shape = lambda t: re.sub(r'\d+', '#', form(t))
    flat = lambda t: {form(x) for x in names(t)}
    have, known = flat(seen), flat(allowed)
    out = []
    for x in names(claim):
        f = form(x)
        if f not in have | known and not re.fullmatch(r'v(?:er|ersion)?\d+', f) and not any(h.startswith(f) and not h[len(f):len(f) + 1].isdigit() for h in have):
            sisters = sorted(h for h in have if shape(h) == shape(f))
            if sisters:
                out.append((x, sisters[:3]))
    return out


def case_ids(st):
    """file -> document id given by the case; a table row without an id column is registered under its path, which is no id"""
    return {r['file']: r['id'] for r in (st.get('registry') or {}).values() if r.get('file') and r['id'] not in {p['path'] for p in r['paths']}}


HEADING = re.compile(r'^#{1,6} [^\n]{1,160}$')


def build_kb(st, fold=True, sections=True):
    """fold: identical copies give one set of passages; sections: a paragraph is found by the heading above it too, and a heading
    alone ranks low, because it names a subject and answers nothing (both off only in the ablation test)"""
    items = [i for i in st['items']]
    role = {}
    rep_of = {}
    for d in st['docs']:
        real = [v for v in d['versions'] if v['role'] != 'displaced']       # wrong content found at a document's path is no version of it
        for v in d['versions']:
            for f in v['files']:
                role[f] = {'doc_id': d['doc_id'], 'version': real.index(v) + 1 if v in real else None, 'of': len(real), 'role': v['role'], 'sha256': v['sha256'],
                           'current_file': d['current'], 'warning': v.get('warning')}
                rep_of[f] = v['representative'] if fold else f
    reg = case_ids(st)
    short = defaultdict(str)                 # the case's own short names count as words of their document
    for x in st.get('alias_map') or []:
        if x.get('alias') and x.get('file'):
            short[x['file']] += ' ' + str(x['alias'])
    index_files = {t['id'] for t in st.get('tables', []) if t.get('id') and 'index' in t['roles']}
    passages, files = [], []
    for it in items:
        ps, how = passages_of(it) if it['status'] == 'ok' and it['id'] == rep_of.get(it['id'], it['id']) else ([], f'not read: {it["status"]} ({"; ".join(it["problems"])})')
        if not ps and any(re.search(r'truncated|damaged|cannot be opened', x) for x in it.get('problems', [])):
            how = 'damaged file: text cannot be read (' + '; '.join(it['problems']) + ')'
        if it['status'] == 'ok' and it['id'] != rep_of.get(it['id'], it['id']):
            how = f'identical to {rep_of[it["id"]]} (same sha256): its passages are those of that file'
        r = role.get(it['id'], {})
        head = ''
        for p in ps:
            if HEADING.match(p['text'].strip()):
                head = p['text'].strip('# \n')
                p.pop('section', None)
                if sections:
                    p['weight'] = 0.4
            elif head:
                p['section'] = head[:120]
            p.update(file=it['id'], path=it['path'], **{k: r.get(k) for k in ('doc_id', 'version', 'of', 'role', 'sha256')}, **({'warning': r['warning'], 'weight': 0.7} if r.get('warning') else {}))
            p['also_in'] = [f for f, rp in rep_of.items() if rp == it['id'] and f != it['id']]
            p['wordbag'] = toks(p['text'] + ' ' + it['name'] + short[it['path']] + ' ' + (p.get('section') or '' if sections else '') + ' ' + (p.get('columns') or '') + (' ' + str(rfl.title_of(it) or '') if p.get('row') else ''))      # a row of numbers says nothing without the name of its table
            if it['id'] in reg:
                p['case_id'] = reg[it['id']]
            if it['id'] in index_files:
                p['weight'] = min(p.get('weight', 1), 0.4)
        passages += ps
        files.append({'id': it['id'], 'path': it['path'], 'type': it.get('type'), 'status': it['status'], 'passages': len(ps), 'how': how,
                      'searchable': bool(ps) or it['id'] != rep_of.get(it['id'], it['id']), **r})
    cp = Path(st['case_path'])
    if cp.exists():                        # titles, authors, aliases and notes given inside case.json: one passage per record
        case, h = json.loads(cp.read_text(encoding='utf-8')), rfl.sha256(cp)
        for kind, key, rows in rfl.rp.records(case):
            if rfl.rp.SEARCH_KEY.search(key) or rfl.rp.OPS_KEY.search(key):
                continue
            for at, *v in rows:
                t = '; '.join(f'{k}: {x if isinstance(x, (str, int, float)) else json.dumps(x, ensure_ascii=False)}' for k, x in v[0].items() if x not in (None, '') and not rfl.rp.TEXT_COL.match(str(k))) if kind == 'rows' else ' -> '.join(map(str, v))
                if t.strip():
                    passages.append({'pid': f'case:{at}', 'text': t[:700], 'file': 'case.json', 'path': 'case.json', 'row': at, 'sha256': h, 'also_in': [], 'wordbag': toks(t), 'weight': 0.8 if kind == 'rows' or not sections else 0.3})      # "short name -> id" points to an answer, it is none
    lost = [{'doc_id': r['id'], 'path': r['path'], 'title': next((str(x['row'][c]) for x in st.get('index_rows') or [] if r['id'] in map(str, x['row'].values()) for c in x['row'] if re.search(r'title|标题|题名|名称', c, re.I)), (r.get('declared') or {}).get('title') or '')}
            for r in (st.get('registry') or {}).values() if not r.get('file')]
    for p in passages:                     # a register row about a lost document shows that it existed, not what it said
        if any(x['doc_id'] in p['text'] for x in lost) and (p['file'] == 'case.json' or p['file'] in index_files):
            p['about_lost'] = True
    df = Counter()
    for p in passages:
        df.update(set(p['wordbag']))
    return {'lost_documents': lost, 'names': {**{k: st.get(k) for k in ('registry', 'alias_map', 'index_rows')}, 'items': [{'id': i['id'], 'path': i['path']} for i in items]}, 'passages': passages, 'files': files, 'df': dict(df), 'N': len(passages),
            'avgdl': (sum(len(p['wordbag']) for p in passages) / len(passages)) if passages else 1.0}


NAME_BOOST = 1.5
ROLE_W = {'current': 1.0, 'older version': 0.8, 'deprecated': 0.6, 'damaged': 0.5, 'displaced': 0.4, None: 0.9}


def search(kb, q, k=8):
    """BM25 with weights. An older version never stands before its own current version when a passage of the current one (or two together)
    has the same words of the question (it may be longer and score a little lower): that passage takes the place, the old one follows."""
    qt = [t for t in toks(q)]
    N, avg, df = kb['N'] or 1, kb['avgdl'] or 1.0, kb['df']
    named = {x['file'] for x in rfl.named_docs(kb['names'], q) if x['file']} if kb.get('names') else set()
    hits, weigh = [], {}
    for p in kb['passages']:
        tf = Counter(p['wordbag'])
        dl = len(p['wordbag']) or 1
        s, has = 0.0, set()
        for t in set(qt):
            if t in tf:
                idf = math.log(1 + (N - df.get(t, 0) + 0.5) / (df.get(t, 0) + 0.5))
                has.add(t)
                weigh[t] = idf
                s += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * dl / avg))
        if s > 0:
            boost = NAME_BOOST if p['file'] in named or named & set(p.get('also_in') or []) else 1.0      # the question names this document (id, short name, file name or title)
            hits.append([s * boost * p.get('weight', 1.0) * ROLE_W.get(p.get('role'), 0.9), s, p, has])
    now = defaultdict(list)
    for h in hits:
        if h[2].get('role') == 'current' and h[2].get('doc_id'):
            now[h[2]['doc_id']].append(h)
    if ROLE_W['current'] > ROLE_W['older version']:                  # equal only in the ablation test
        for h in sorted(hits, key=lambda h: -h[0]):
            if h[2].get('role') not in (None, 'current'):
                cs = sorted(now.get(h[2].get('doc_id'), []), key=lambda c: -c[0])
                covers = lambda *c: sum(weigh[t] for t in h[3] & set().union(*(x[3] for x in c))) >= 0.95 * sum(weigh[t] for t in h[3])
                best = next((c for c in cs if covers(c)), None) or (cs[0] if len(cs) > 1 and covers(*cs[:2]) else None)          # one passage, or cut into two in the new version
                if best and best[0] <= h[0]:
                    best[0] = h[0] * 1.001
    hits.sort(key=lambda h: -h[0])
    return qt, [tuple(h[:3]) for h in hits[:k]]


def coord(p):
    parts = [p['path']]
    if p.get('doc_id'):
        parts.append(f'{p.get("case_id") or p["doc_id"]} v{p["version"]}/{p["of"]} ({p["role"]}{"; a note says: " + p["warning"]["note_says"] if p.get("warning") else ""})' if p['version'] else 'set aside: has the name of a document, not its recorded content (not a version)')
    if p.get('section'):
        parts.append(f'§ {p["section"]}')
    if p.get('columns'):
        parts.append('columns ' + p['columns'][:90])
    if p.get('page'):
        parts.append(f'p.{p["page"]}')
    if p.get('para'):
        parts.append(f'¶{p["para"]}')
    if p.get('row'):
        parts.append(f'row {p["row"]}')
    if p.get('lines'):
        parts.append(f'lines {p["lines"]}')
    return ' · '.join(parts)


def analyse_question(st, kb, qid, q):
    qt, hits = search(kb, q)
    content = [t for t in dict.fromkeys(qt) if not t.isdigit()]
    top = [h[2] for h in hits if not h[2].get('about_lost')][:3]
    found = {t for t in content if any(t in p['wordbag'] for p in top)}
    zh = re.compile(r'[一-鿿]')
    lost = rfl.zh_missing(ZH_STOP.sub(' ', rfl.unicodedata.normalize('NFKC', q)), lambda b: any(b in p['wordbag'] for p in top))
    content = [t for t in content if t in found or not zh.search(t) or kb['df'].get(t) or any(t in w for w in lost)]      # a pair of characters across two known words is no word
    missing = [t for t in content if t not in found and not zh.search(t)] + lost
    seen = {n for p in top for n in numbers(p['text'] + ' ' + p['path'])} | {x for p in top for x in re.findall(r'\d{4}', p['text'] + ' ' + p['path'])}
    missing += [n for n in dict.fromkeys(re.findall(r'(?<![\w.-])\d{4}(?![\w.-])', q)) if n not in seen]                # a year or number asked for and found in no top passage
    N = kb['N'] or 1
    idf = lambda t: math.log(1 + (N - kb['df'].get(t, 0) + 0.5) / (kb['df'].get(t, 0) + 0.5))   # rare words decide; a word absent from the library weighs most
    coverage = round(sum(idf(t) for t in found) / sum(idf(t) for t in content), 2) if content else 0.0
    # conflicts: the same passage in different versions/files with different numbers
    conflicts = []
    rel = [h for h in hits if hits and h[0] >= 0.5 * hits[0][0]]
    for i, (_, _, a) in enumerate(rel):
        for _, _, b in rel[i + 1:]:
            if a['file'] == b['file']:
                continue
            ov = rfl.jacc(*(set(toks(x['text'] + ' ' + Path(x['path']).name)) for x in (a, b)))
            na, nb = numbers(a['text']), numbers(b['text'])
            apart = a.get('doc_id') != b.get('doc_id') and (len(na ^ nb) > 6 or ov < 0.5 and len(na ^ nb) > 4)      # two long texts full of numbers are no contradiction
            if ov >= 0.35 and na and nb and na != nb and not apart:
                conflicts.append({'a': a['pid'], 'b': b['pid'], 'same_document': a.get('doc_id') == b.get('doc_id'),
                                  'a_role': a.get('role'), 'b_role': b.get('role'), 'numbers_only_in_a': sorted(na - nb)[:6], 'numbers_only_in_b': sorted(nb - na)[:6],
                                  'note': 'versions of one document disagree: use the current one and say what changed' if a.get('doc_id') == b.get('doc_id')
                                  else 'two different files disagree: report both'})
    # the question asks for a registered document whose file is lost: its title or path has words of the question that the passages found do not have
    gone = [x for x in kb.get('lost_documents') or [] if set(toks(x['title'] + ' ' + re.sub(r'[/_.-]', ' ', x['path']))) & set(content) and any(m in x['title'] + x['path'] or set(toks(m)) & set(toks(x['title'] + ' ' + re.sub(r'[/_.-]', ' ', x['path']))) for m in missing)]
    named_docs = named = rfl.named_docs(kb['names'], q) if kb.get('names') else []
    if any(not x['lost'] for x in named):                       # the question names a document that is there
        gone = [x for x in gone if x['doc_id'] in {n['doc_id'] for n in named}]
    elif named:                                                 # it names only lost ones: passages of other documents answer another question
        gone += [x for x in kb['lost_documents'] if x['doc_id'] in {n['doc_id'] for n in named} and x not in gone]
    blocked = [f['path'] for f in kb['files'] if f['status'] != 'ok' or (not f['searchable'])]
    # a question names an unreadable file when it uses a word that only that file's path contains (nothing searchable has it)
    named = [f['path'] for f in kb['files'] if not f['searchable'] and (set(toks(f['path'].replace('/', ' '))) & set(content)) - set(kb['df'])]
    if named and coverage < 0.67:
        level = 'blocked'
    elif not hits or coverage < 0.4 or gone and not any(not x['lost'] for x in named_docs):
        level = 'insufficient'
    elif conflicts and any(not c['same_document'] for c in conflicts):
        level = 'conflicting'
    elif coverage < 0.7:
        level = 'partial'
    else:
        level = 'supported'
    return {'id': qid, 'question': q, 'terms': qt, 'coverage': coverage, 'missing_terms': missing, 'suggested_level': level,
            'blocked_files': blocked, 'blocked_files_named_by_question': named, **({'lost_documents_asked_for': gone} if gone else {}), 'conflicts': conflicts[:6],
            'evidence': [{'pid': p['pid'], 'score': round(s, 2), 'coordinate': coord(p), 'role': p.get('role'), 'also_in': p.get('also_in') or [],
                          'text': p['text'][:400], **({'raw_line': p['raw_line']} if p.get('raw_line') else {}), 'matched': [t for t in dict.fromkeys(qt) if t in p['wordbag']]} for s0, s, p in hits]}


# ============================================================================ draft answers from the evidence
def best_sentence(text, terms, pid=''):
    if re.search(r':row\d+$', pid):              # a table row is quoted whole (cells only mean something together)
        return text[:240]
    sents = [s.strip() for s in re.split(r'(?<=[.!?。！？；;])\s+|(?<=[。！？；])|;\s', text) if s.strip()]
    if not sents:
        return text[:200]
    ts = set(terms)
    best = max(sents, key=lambda s: (len(ts & set(toks(s))), -len(s)))
    return best[:240]


def draft(ev):
    """a starting answers.json built from the evidence: status from the suggested level, claims citing the best current
    passages with a verbatim sentence as quote, the older version's sentence when versions disagree. Marked draft: true —
    the agent rewrites the answer and the claims, then removes the flag."""
    out = []
    for e in ev:
        lvl = e['suggested_level']
        d = {'id': e['id'], 'question': e['question'], 'draft': True,
             'status': {'insufficient': 'no_evidence', 'blocked': 'blocked', 'conflicting': 'conflicting'}.get(lvl, 'answered'), 'claims': []}
        if d['status'] == 'blocked':
            d['answer'] = 'Cannot be answered from the readable files.'
            d['missing'] = 'unreadable file(s): ' + ', '.join(e.get('blocked_files_named_by_question') or e.get('blocked_files') or [])
        elif d['status'] == 'no_evidence':
            d['answer'] = 'The library has no passage that answers this.'
            d['missing'] = '; '.join([f'{x["doc_id"]} ({x["path"]}) is registered but its file is lost' for x in e.get('lost_documents_asked_for') or []] + (['no passage contains: ' + ', '.join(e['missing_terms'][:8])] if e['missing_terms'] else []))
        else:
            used_docs = set()
            for x in e['evidence'][:4]:
                if x['role'] not in ('current', None) or x['score'] < 0.5 * e['evidence'][0]['score'] or x['text'].startswith('#') and len(e['evidence']) > 1:      # a heading answers nothing
                    continue
                q = best_sentence(x['text'], x['matched'], x['pid'])
                d['claims'].append({'text': q, 'cites': [x['pid']], 'quote': q})
                used_docs.add(x['pid'].split(':')[0])
                if len(d['claims']) == 2:
                    break
            for c in e['conflicts'][:2]:
                if c['same_document']:
                    old = c['b'] if c['b_role'] != 'current' else c['a']
                    oldx = next((x for x in e['evidence'] if x['pid'] == old), None)
                    if oldx:
                        q = best_sentence(oldx['text'], oldx['matched'], old)
                        d['claims'].append({'text': f'An earlier version said: {q}', 'cites': [old], 'quote': q, 'about_old_version': True})
                        break
            d['answer'] = ' '.join(c['quote'] for c in d['claims'][:2] if not c.get('about_old_version')) or 'No passage found.'
            if lvl == 'partial':
                d['caveats'] = 'some words of the question were not found: ' + ', '.join(e['missing_terms'][:6])
        out.append(d)
    return out


# ============================================================================ checking an answer
def norm(s):
    return re.sub(r'\s+', ' ', rfl.unicodedata.normalize('NFKC', s or '').lower()).strip()


def by_place(kb, cite):
    """a citation written as a place ("data/x.csv line 4", "notes.md:12-14", "x.csv row 4"): the passages of that file that cover the first line named"""
    m = re.match(r'\[?(.+?)(?:\s+(?:lines?|rows?|L)\s*|\s*:\s*(?:L|lines? |rows? ?)?|\s*第\s*)(\d+)(?:\s*[-–~到至]\s*(\d+))?\s*[行\]]*$', str(cite).strip())
    if not m or m.group(1).strip() == 'case.json':
        return []
    f, a, b = m.group(1).strip(), int(m.group(2)), int(m.group(3) or m.group(2))
    files = {p['path'] for p in kb['passages'] if p['path'] == f} or {p['path'] for p in kb['passages'] if p['path'].endswith('/' + f)}
    if len(files) != 1:
        return []
    span = lambda p: tuple(int(x) for x in str(p['lines']).split('-')) if p.get('lines') else (p['row'], p['row']) if p.get('row') else (0, 0)
    return [p['pid'] for p in kb['passages'] if p['path'] in files and span(p)[0] <= b and span(p)[-1] >= a][:6]


def check_answers(st, kb, answers):
    P = {p['pid']: p for p in kb['passages']}
    ids = case_ids(st)
    byfile = defaultdict(list)
    for p in kb['passages']:
        byfile[p['file']].append(p)
    dates = set(DAY.findall(' '.join(re.sub(r'[/_]', ' ', p['path']) + ' ' + p['text'] for p in kb['passages'])))
    allnames = ' '.join(f'{f["path"]} {f.get("doc_id") or ""}' for f in kb['files']) + ' ' + ' '.join(str(x) for r in (st.get('registry') or {}).values() for x in (r['id'],)) + ' ' + ' '.join(str(x.get('alias') or '') for x in st.get('alias_map') or [])
    out, rows = [], []
    for a in answers:
        claims = a.get('claims') or []
        qstat = a.get('status') or 'answered'
        checked, said = [], values(a.get('question')) | values(a.get('caveats')) | values(a.get('missing'))
        for ci, c in enumerate(claims, 1):
            cites = c.get('cites') or c.get('citations') or []
            cites = [str(x) for x in (cites if isinstance(cites, list) else [cites])]
            cites = list(dict.fromkeys(y for x in cites for y in ([x] if x in P else by_place(kb, x) or [x])))
            if len(cites) > 1 and c.get('quote'):                 # several passages cover the place: those that hold the quote
                cites = [x for x in cites if x not in P or norm(c['quote']) in norm(P[x]['text'] + '\n' + (P[x].get('raw_line') or ''))] or cites
            res = {'claim': c.get('text') or c.get('claim'), 'cites': [], 'problems': []}
            seen = ' '.join(f'{P[str(x)]["text"]} {P[str(x)].get("raw_line") or ""} {coord(P[str(x)])}' for x in cites if str(x) in P)
            alien = values(res['claim']) - values(seen, True) - values(a.get('question'))
            whole = ' '.join(p['text'] for f in {P[str(x)]['file'] for x in cites if str(x) in P} for p in byfile[f])
            alien = {v for v in alien if v.count('.') < 2 or v not in whole}          # the version number of a cited document may stand elsewhere in it
            said |= {v for v in values(a.get('answer')) if v.count('.') > 1 and v in whole}
            for x, sisters in (wrong_names(res['claim'], seen, f'{allnames} {a.get("question")}') if seen else []):
                res['problems'].append(f'{x} stands in none of the cited passages, they have {", ".join(sisters)}: correct the name or cite the passage that has it')
            if c.get('computed'):
                res['computed'] = c['computed']                 # how the number was worked out: shown in the answer, not checked
            elif alien and seen:
                res['problems'].append(f'{", ".join(sorted(alien))} stands in none of the cited passages: correct the number, cite the passage that has it, or say how it was worked out in "computed"')
            said |= values(res['claim']) | values(seen, True) | values(str(c.get('computed') or ''))
            if not cites:
                res['problems'].append('no citation')
            for pid in cites:
                pid = str(pid)
                p = P.get(pid)
                if not p:
                    near = [x for x in P if x.startswith(pid.split(':')[0] + ':')][:3]
                    res['problems'].append(f'{pid} is not a passage id' + (f' (passages of that file: {near} …)' if near else ''))
                    continue
                cite = {'pid': pid, 'coordinate': coord(p), 'sha256': p.get('sha256'), 'role': p.get('role'), **({'raw_line': p['raw_line']} if p.get('raw_line') else {})}
                q = c.get('quote')
                if q:
                    cite['quote_found'] = norm(q) in norm(p['text']) or bool(p.get('raw_line')) and norm(q) in norm(p['raw_line'])
                    if not cite['quote_found']:
                        res['problems'].append(f'quote not found verbatim in {pid}')
                    cite['quote'] = q
                    if p.get('raw_line') and norm(q) not in norm(p['raw_line']):          # quoted as "column=value": the line of the file is the verbatim quote
                        cite.update(quote=p['raw_line'], quoted_by_the_agent=q)
                ov = len(set(toks(res['claim'] or '')) & set(p['wordbag'])) / max(1, len(set(toks(res['claim'] or ''))))
                cite['term_overlap'] = round(ov, 2)
                if ov < 0.2 and not q:
                    res['problems'].append(f'{pid} shares few words with the claim ({ov:.2f}): check it really supports it')
                if p.get('role') in ('older version', 'deprecated', 'damaged', 'displaced'):
                    cur = next((f for f in kb['files'] if f['id'] == (next((d['current'] for d in st['docs'] if d['doc_id'] == p.get('doc_id')), None))), None)
                    cite['version_warning'] = f'cites {p["role"]} {"v%s/%s" % (p["version"], p["of"]) if p["version"] else "content"} ({p.get("case_id") or p.get("doc_id")}); current version is {ids[cur["id"]] + " " if cur and cur["id"] in ids else ""}{cur["path"] if cur else "?"}'
                    if not c.get('about_old_version'):
                        res['problems'].append(cite['version_warning'] + ' (set "about_old_version": true if the claim is about that version)')
                if p.get('warning') and not re.search(r'withdraw|deprecat|obsolete|superseded|retract|damag|corrupt|作废|撤回|废弃|停用|失效|不再|损坏|残缺', f'{res["claim"]} {a.get("answer")} {a.get("caveats")} {a.get("missing")}', re.I):
                    cite['version_warning'] = f'{p.get("case_id") or p["path"]} is marked {p["warning"]["note_says"]} in {p["warning"]["at"]} and no other version exists'
                    res['problems'].append(cite['version_warning'] + ': say so in the answer or in "caveats"')
                res['cites'].append(cite)
                rows.append({'question': a.get('id'), 'claim': ci, 'pid': pid, 'file': p['path'], 'doc_id': p.get('doc_id'), 'version': p.get('version'),
                             'role': p.get('role'), 'page': p.get('page'), 'para': p.get('para'), 'row': p.get('row'), 'lines': p.get('lines'),
                             'sha256': p.get('sha256'), 'quote_found': cite.get('quote_found'), 'text': p['text'][:300]})
            checked.append(res)
        loose = values(DAY.sub(lambda m: ' ' if m.group(0) in dates else m.group(0), str(a.get('answer') or ''))) - said if claims else set()      # a source may be named by its date
        cited = ' '.join(f'{P[str(x)]["text"]} {P[str(x)].get("raw_line") or ""} {coord(P[str(x)])}' for c in claims for x in (c.get('cites') or c.get('citations') or []) if str(x) in P)
        for x, sisters in (wrong_names(str(a.get('answer') or ''), cited, f'{allnames} {a.get("question")} {a.get("caveats")} {a.get("missing")}') if cited else []):
            checked.append({'claim': '(whole answer)', 'cites': [], 'problems': [f'the answer says {x}, the cited passages have {", ".join(sisters)}: correct it']})
        if loose:
            checked.append({'claim': '(whole answer)', 'cites': [], 'problems': [f'the answer says {", ".join(sorted(loose))}, but no claim and no cited passage does: correct it or add the claim']})
        if a.get('draft'):
            checked.append({'claim': '(whole answer)', 'cites': [], 'problems': ['still the automatic draft: rewrite the answer/claims from the passages and remove "draft": true']})
        ok = all(not r['problems'] for r in checked) and bool([r for r in checked if r['cites']])
        level = ('supported_with_problems' if a.get('draft') else qstat if qstat in ('no_evidence', 'insufficient', 'conflicting', 'blocked') else
                 'supported' if ok else 'supported_with_problems' if checked else 'unanswered')
        out.append({'id': a.get('id'), 'question': a.get('question'), 'answer': a.get('answer'), 'level': level, 'claims': checked,
                    'missing': a.get('missing'), 'caveats': a.get('caveats'),
                    'problems': sum(len(r['problems']) for r in checked)})
    return out, rows


# ============================================================================ commands
def kb_path(a):
    return Path(a.work) / 'kb.json'


def cmd_start(a):
    rfl.start(a)                          # inventory, fields, versions, duplicates, notes, questions (rfl digest printed)
    st = rfl.load(a)
    if (st.get('plan') or {}).get('targets') or st.get('ops'):      # repair / work order: deliver the repaired library first, answer from it
        for k in ('plan', 'template', 'old_versions', 'duplicates'):
            if not hasattr(a, k):
                setattr(a, k, None)
        print('\n===== repair and work order')
        rfl.ingest(a)
        rfl.verify(a)
        if any(o['kind'] == 'archive' for o in st.get('ops') or []):
            rfl.archive(a)
        st = rfl.load(a)
        for w in rfl.rp.close_ops(st, Path(a.out)):
            print(f'  {w["op_id"]} {w.get("action")} {w.get("target") or ""}：{w["status"]}' + (f'；{w.get("result") or w.get("what") or ""}' if w.get('result') or w.get('what') else ''))
    kb = build_kb(st)
    kb_path(a).write_text(json.dumps(kb, ensure_ascii=False), encoding='utf-8')
    with open(Path(a.work) / 'passages.jsonl', 'w', encoding='utf-8') as fh:     # the full passage store stays in the work folder
        for p in kb['passages']:
            fh.write(json.dumps({k: v for k, v in p.items() if k != 'wordbag'}, ensure_ascii=False) + '\n')
    st['changes'].append({'at': rfl.NOW(), 'what': f'kbqa start: {kb["N"]} passages from {sum(1 for f in kb["files"] if f["passages"])} files'})
    rfl.save(a, st)
    write_result(a, st, kb)
    ns = [f for f in kb['files'] if not f['searchable']]
    print(f'段落索引：{kb["N"]} 段，来自 {sum(1 for f in kb["files"] if f["passages"])} 个文件；不能检索的 {len(ns)} 个：' + '；'.join(f'{f["path"]}（{f["how"]}）' for f in ns[:10]))
    print('下一步：ask --all（或 ask "问题"），然后写 /app/work/answers.json，再 answer')


def cmd_ask(a):
    st = rfl.load(a)
    kb = json.loads(kb_path(a).read_text(encoding='utf-8'))
    qs = [{'id': f'Q{i}', 'question': q} for i, q in enumerate(a.questions or [], 1)]
    if a.all or not qs:
        qs = [{'id': q['id'], 'question': q['question']} for q in st.get('questions') or []] + qs
    res = [analyse_question(st, kb, q['id'], q['question']) for q in qs]
    old = {r['id']: r for r in st.get('qa_evidence', [])}
    old.update({r['id']: r for r in res})
    st['qa_evidence'] = list(old.values())
    rfl.save(a, st)
    (Path(a.work) / 'ask.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    dp = Path(a.work) / 'answers.draft.json'
    if not getattr(a, 'keep_draft', False):
        was = json.loads(dp.read_text(encoding='utf-8')) if dp.exists() else {}
        old_d = {x['id']: x for x in (was.get('answers') or [] if isinstance(was, dict) else was)}
        old_d.update({x['id']: x for x in draft(res)})
        dp.write_text(json.dumps({'status_changes': was.get('status_changes') or [] if isinstance(was, dict) else [], 'answers': list(old_d.values())}, ensure_ascii=False, indent=1), encoding='utf-8')
    for r in res:
        print(f'\n[{r["id"]}] {r["question"]}')
        print(f'  覆盖 {r["coverage"]}（缺：{r["missing_terms"][:8]}）；建议等级 {r["suggested_level"]}' + (f'；不能检索的文件 {len(r["blocked_files"])}' if r['blocked_files'] else '')
              + (f'；问的是登记过但文件已丢失的 {[x["doc_id"] for x in r["lost_documents_asked_for"]]}：现有资料答不了' if r.get('lost_documents_asked_for') else '')
              + (f'；问题点名的文件读不了：{r["blocked_files_named_by_question"]}' if r['blocked_files_named_by_question'] else ''))
        for e in r['evidence'][:a.top]:
            print(f'  {e["score"]:>6} {e["pid"]} — {e["coordinate"]}' + (f' (= {", ".join(e["also_in"])})' if e['also_in'] else ''))
            print(f'         {e["text"][:a.chars]}' + (f'   原文行：{e["raw_line"][:200]}' if e.get('raw_line') else ''))
        for c in r['conflicts']:
            print(f'  冲突：{c["a"]} ({c["a_role"]}) vs {c["b"]} ({c["b_role"]})：数字 {c["numbers_only_in_a"]} vs {c["numbers_only_in_b"]} — {c["note"]}')
    write_result(a, st, kb)
    left = [{'op_id': w['op_id'], 'action': w.get('action'), 'target': w.get('target'), 'detail': w.get('what'), 'status': '', 'result': '', 'evidence': ''}
            for w in (rfl.rp.close_ops(st, Path(a.out)) if st.get('ops') else []) if w['status'] == 'needs_agent' and not re.search(r'search|answer|quer|检索|回答', str(w.get('action')), re.I)]
    if left:
        (Path(a.work) / 'ops.json').write_text(json.dumps(left, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print(f'\n工单里留给你做的条目：{[x["op_id"] for x in left]}，已列在 {Path(a.work) / "ops.json"}：做完填 status / result / evidence，最后 result --final --ops {Path(a.work) / "ops.json"}')
    if not st.get('registry'):
        print('\n===== status of every file')
        rfl.print_statuses(st)
    aj = Path(a.work) / 'answers.json'
    print(f'\n草稿：{dp}。复制成 {aj}，然后：\n'
          f' 1. status_changes：读上面的说明、日志、邮件原文和各文件的开头。谁替代谁、哪份撤回不用、哪份损坏（含只存下一部分、数据不可信、需要重测），只要和上面列的状态不一样，就写一条，格式 {rfl.STATUS_HELP}。'
          '那一行没写文件名（“那张汇总表”“11-05 那版”）也照写，由你判断指的是哪个文件。\n'
          f' 2. answers：每题已预填状态、引用段落和逐字引文；逐题改写答案和论断，删掉 "draft": true。\n'
          f' 然后 answer --answers {aj}：先按 status_changes 重排版本，再核对引用，不用重跑 auto。')


def cmd_auto(a):
    """one call: start (inventory, versions, passage index) + ask for every question of the case + answer draft"""
    cmd_start(a)
    a.questions, a.all, a.top, a.chars = [], True, a.top, a.chars
    print('\n===== ask')
    cmd_ask(a)


def cmd_answer(a):
    answers = json.loads(Path(a.answers).read_text(encoding='utf-8'))
    if isinstance(answers, dict) and rfl.add_relations(a, answers.get('status_changes') or []):
        before = rfl.load(a)
        with contextlib.redirect_stdout(io.StringIO()):           # versions, passages and evidence again with the agent's readings; passage ids stay the same
            cmd_start(a)
            cmd_ask(argparse.Namespace(**{**vars(a), 'questions': [], 'all': True, 'top': 3, 'chars': 200, 'keep_draft': True}))
        st = rfl.load(a)
        st.update({k: before[k] for k in ('fill', 'op_notes') if before.get(k) is not None})
        rfl.save(a, st)
        print('按 status_changes 重排了版本和状态：')
        rfl.told(st)
    st = rfl.load(a)
    kb = json.loads(kb_path(a).read_text(encoding='utf-8'))
    if isinstance(answers, dict):
        answers = answers.get('answers') or ([answers] if 'status_changes' not in answers else [])
    checked, rows = check_answers(st, kb, answers)
    st['qa_answers'], st['qa_rows'] = checked, rows
    st['answers'] = [{'id': c['id'], 'answer': c['answer'] or c['level']} for c in checked]   # rfl's completeness check
    st['changes'].append({'at': rfl.NOW(), 'what': f'answer: {len(checked)} answers, {sum(c["problems"] for c in checked)} citation problems'})
    rfl.save(a, st)
    out = Path(a.out)
    with open(out / 'evidence.csv', 'w', newline='', encoding='utf-8') as fh:
        cols = ['question', 'claim', 'pid', 'file', 'doc_id', 'version', 'role', 'page', 'para', 'row', 'lines', 'sha256', 'quote_found', 'text']
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: '' if r.get(k) is None else r.get(k) for k in cols})
    write_answers_md(out, checked)
    write_result(a, st, kb)
    for c in checked:
        print(f'[{c["id"]}] {c["level"]}；论断 {len(c["claims"])}，问题 {c["problems"]}')
        for r in c['claims']:
            for p in r['problems']:
                print(f'   - {(r["claim"] or "")[:60]}：{p}')
    print('有问题就改 answers.json 再 answer；没问题就 result --final')


def write_answers_md(out, checked):
    md = ['# 问答（每个论断后是引用的段落坐标）', '']
    for c in checked:
        md += [f'## {c["id"]} {c.get("question") or ""}', '', f'**等级：{c["level"]}**', '', c.get('answer') or '', '']
        for i, r in enumerate(c['claims'], 1):
            md.append(f'{i}. {r["claim"]}')
            for ct in r['cites']:
                md.append(f'   - [{ct["pid"]}] {ct["coordinate"]}' + (f'；原文：“{ct["quote"]}”' + ('' if ct.get('quote_found') else '（未在原文找到）') if ct.get('quote') else '')
                          + (f'；⚠ {ct["version_warning"]}' if ct.get('version_warning') else ''))
        if c.get('missing'):
            md.append(f'- 缺什么：{c["missing"]}')
        if c.get('caveats'):
            md.append(f'- 注意：{c["caveats"]}')
        md.append('')
    (out / 'answers.md').write_text('\n'.join(md), encoding='utf-8')


QA_ALIAS = [('unresolved', 'unresolved'), ('open', 'unresolved'), ('未解决', 'unresolved'), ('遗留', 'unresolved'), ('alias', 'aliases'), ('别名', 'aliases'), ('workorder', 'operations'), ('order', 'operations'), ('工单', 'operations'), ('action', 'operations'), ('restor', 'recovery'), ('gap', 'gaps'), ('缺', 'gaps'), ('missing', 'gaps'), ('insufficient', 'gaps'), ('enough', 'gaps'), ('no_evidence', 'gaps'), ('unanswer', 'gaps'),
            ('answer', 'answers'), ('回答', 'answers'), ('问答', 'answers'), ('qa', 'answers'), ('question', 'answers'), ('问题', 'answers'),
            ('citation', 'evidence'), ('cite', 'evidence'), ('引用', 'evidence'), ('evidence', 'evidence'), ('证据', 'evidence'), ('reference', 'evidence'),
            ('quote', 'evidence'), ('原文', 'evidence'), ('passage', 'evidence'), ('段落', 'evidence'), ('locat', 'evidence'), ('定位', 'evidence'), ('回链', 'evidence'), ('coordinate', 'evidence'),
            ('retriev', 'retrieval'), ('search', 'retrieval'), ('检索', 'retrieval'), ('query', 'retrieval'), ('recall', 'retrieval'), ('召回', 'retrieval'),
            ('confidence', 'uncertainty'), ('置信', 'uncertainty'), ('uncertain', 'uncertainty'), ('不确定', 'uncertainty'), ('limit', 'uncertainty'),
            ('chunk', 'index'), ('index', 'index'), ('索引', 'index'), ('分块', 'index'),
            ('catalog', 'catalog'), ('inventory', 'catalog'), ('清单', 'catalog'), ('盘点', 'catalog'), ('files', 'catalog'), ('文件', 'catalog'),
            ('metadata', 'metadata'), ('元数据', 'metadata'), ('version', 'versions'), ('版本', 'versions'), ('relation', 'version_relations'), ('版本关系', 'version_relations'), ('替代', 'version_relations'), ('supersed', 'version_relations'), ('duplicat', 'duplicates'), ('重复', 'duplicates'), ('去重', 'duplicates'),
            ('permission', 'permissions'), ('权限', 'permissions'), ('access', 'permissions'), ('hash', 'checksums'), ('哈希', 'checksums'), ('checksum', 'checksums'), ('校验', 'checksums'),
            ('fail', 'failures'), ('error', 'failures'), ('失败', 'failures'), ('skip', 'failures'), ('跳过', 'failures'), ('conflict', 'conflicts'), ('冲突', 'conflicts'), ('矛盾', 'conflicts'),
            ('recover', 'recovery'), ('恢复', 'recovery'), ('repair', 'recovery'), ('log', 'operations'), ('日志', 'operations'), ('operation', 'operations'), ('操作', 'operations'),
            ('provenance', 'provenance'), ('source', 'provenance'), ('来源', 'provenance'), ('director', 'directory'), ('目录', 'directory'), ('structure', 'directory'),
            ('manifest', 'manifest'), ('ingest', 'manifest'), ('入库', 'manifest'), ('archive', 'archive'), ('归档', 'archive'),
            ('status', 'status'), ('状态', 'status'), ('note', 'status_notes'), ('说明', 'status_notes'), ('change', 'change_records'), ('变更', 'change_records'), ('summary', 'summary'), ('摘要', 'summary')]


def words(s):
    s = re.sub(r'([a-z])([A-Z])', r'\1 \2', str(s))
    return [w for w in re.split(r'[^0-9A-Za-z\u4e00-\u9fff]+', s.lower()) if w]


def hits_in(text, ws, alias):
    if re.search(r'[\u4e00-\u9fff]', alias):
        return alias in text
    return any(w.startswith(alias) for w in ws)


def pick_sections(key, desc, res):
    """which result section(s) a contract field means: aliases matched on whole words (prefix) of the name (x2) and of
    its description (x1); ties go to the later word of the name (its head noun); two sections only when the name joins
    two things (a_and_b, A与B, a&b)"""
    kw, dtxt = words(key), json.dumps(desc, ensure_ascii=False).lower()
    dw = words(dtxt)
    if 'answers' in res and re.search(r'search|quer|检索|查询', key.lower()) and (any(w.startswith('answer') for w in dw) or re.search(r'答案|回答', dtxt)):
        return ['answers']                     # "search_results: answer, document and evidence per search" means the answers, not the ranking
    score, pos = Counter(), {}
    for alias, sec in QA_ALIAS:
        if sec not in res:
            continue
        if hits_in(key.lower(), kw, alias):
            score[sec] += 2
            idx = max([i for i, w in enumerate(kw) if w.startswith(alias)] or [len(kw)])
            pos[sec] = max(pos.get(sec, -1), idx)
        if hits_in(dtxt, dw, alias):
            score[sec] += 1
    if not score:
        return []
    generic = {'status_notes', 'summary'}
    ranked = sorted(score, key=lambda s: (-score[s], s in generic, -pos.get(s, -1)))
    joined = re.search(r'(^|_|\s|-)(and|with)(_|\s|-|$)|(?<=[a-z])(And|With)(?=[A-Z])|与|和|及|&|\+', key)
    if joined:
        named = [s for s in ranked if s in pos]
        return named[:2] if len(named) >= 2 else ranked[:1]
    return ranked[:1]


QA_KEEP = {'summary', 'answers', 'evidence', 'gaps', 'retrieval', 'uncertainty', 'conflicts', 'catalog', 'index', 'versions', 'duplicates',
           'permissions', 'failures', 'status_notes', 'change_records', 'tool', 'generated'}


def write_result(a, st, kb, final=False):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lay0 = rfl.build_result(a, st, final=final)            # library sections (inventory, versions, duplicates, …) from rfl
    base = json.loads((out / 'result.json').read_text(encoding='utf-8'))

    def resolve(k):
        """a section of rfl's result under its own name, following 见/同 pointers and merged compound fields"""
        v = base.get(k)
        for _ in range(3):
            if isinstance(v, str) and re.match(r'(见|同|see) ', v):
                holder = v.split(' ', 1)[1].split('（')[0].split(' (')[0].split(',')[0].strip()
                v = base.get(holder)
                if isinstance(v, dict) and k in v:
                    v = v[k]
            else:
                break
        return v
    inv = resolve('inventory') or []
    sec = {k: resolve(k) for k in ('summary', 'metadata', 'versions', 'duplicates', 'checksums', 'operations', 'provenance', 'permissions', 'failures',
                                   'recovery', 'directory', 'manifest', 'archive', 'rules_applied', 'change_records', 'aliases', 'unresolved', 'index_file', 'operation_log', 'alias_details', 'version_relations')}
    sec = {k: v for k, v in sec.items() if v is not None or k not in ('index_file', 'operation_log', 'alias_details', 'version_relations')}
    L = lambda zh, en: zh if st.get('lang', 'zh') == 'zh' else en
    lib_index = resolve('index') or {}
    if not sec.get('aliases'):
        sec.pop('aliases')
    if not isinstance(sec.get('unresolved'), list):
        sec.pop('unresolved')
    if not (st.get('ingest') or {}).get('rows'):
        for k in ('manifest', 'directory', 'checksums', 'operations', 'archive', 'rules_applied'):
            sec.pop(k, None)                   # nothing was copied: no library sections, only the catalog
    qa = st.get('qa_answers') or []
    ev = st.get('qa_evidence') or []
    put = {r['id']: 'library/' + r['target'] for r in (st.get('ingest') or {}).get('rows', []) if r.get('target')}
    ids = case_ids(st)
    src = {i['path']: i['id'] for i in st['items']}

    def delivered(ct):
        """a citation as the reader of the delivered library needs it: path there, the file it was read from when that is another one"""
        x = {k: v for k, v in ct.items() if k in ('pid', 'coordinate', 'quote', 'quote_found', 'raw_line', 'version_warning', 'sha256')}
        f, _, rest = str(x.get('coordinate') or '').partition(' · ')
        new = put.get(src.get(f))
        if new and new != f:
            x['coordinate'] = new + (' · ' + rest if rest else '')
            if not f.endswith(new):
                x['read_from'] = f
        return x
    ans = [{'id': c['id'], 'question': c.get('question') or next((e['question'] for e in ev if e['id'] == c['id']), None), 'answer': c.get('answer'), 'level': c['level'],
            # passages shown with a "not in the library" answer do not support an answer: they are named for what they are
            ('related_passages' if c['level'] in ('no_evidence', 'insufficient', 'blocked') and c['claims'] else 'claims'): [
                {'claim': r['claim'], 'citations': [delivered(ct) for ct in r['cites']], **({'computed': r['computed']} if r.get('computed') else {}), **({'problems': r['problems']} if r['problems'] else {})} for r in c['claims']],
            **({'missing': c['missing']} if c.get('missing') else {}), **({'caveats': c['caveats']} if c.get('caveats') else {})} for c in qa]
    for x in ans:                                        # the documents behind each answer, in the case's ids, with the delivered path
        fs = dict.fromkeys(r['file'] for r in st.get('qa_rows') or [] if r.get('question') == x['id'] and r.get('file'))
        fid = {i['path']: i['id'] for i in st['items']}
        docs = [{**({'doc_id': ids[fid[f]]} if fid[f] in ids else {}), 'path': put.get(fid[f]) or f} for f in fs if f in fid]
        if docs:
            x['documents'] = docs
    answered = {c['id'] for c in qa}
    for e in ev:
        if e['id'] not in answered:
            ans.append({'id': e['id'], 'question': e['question'], 'answer': None, 'level': 'not answered yet', 'suggested_level': e['suggested_level']})
    for q in st.get('questions') or []:
        if q['id'] not in answered and q['id'] not in {e['id'] for e in ev}:
            ans.append({'id': q['id'], 'question': q['question'], 'answer': None, 'level': 'not answered yet'})
    evidence = {'citations': [{k: {**r, 'file': put.get(src.get(r['file']), r['file'])}[k] for k in ('question', 'pid', 'file', 'page', 'para', 'row', 'lines', 'role', 'quote_found') if r.get(k) not in (None, '')}
                              for r in (st.get('qa_rows') or [])], 'file': 'evidence.csv (one row per citation with the passage text and the file hash)',
                'passages_file': 'passages.jsonl in the work folder (every passage with its id, file, version, page, paragraph, lines)',
                'coordinate_format': 'file · document vN/M (role) · p.page · ¶paragraph · lines a-b (rows for tables)'}
    retrieval = {'method': 'BM25 over passages (English words, Chinese character bigrams), current versions weighted 1.0, older 0.8, deprecated 0.6, damaged 0.5; identical copies folded into one passage set',
                 'per_question': [{'id': e['id'], 'terms': e['terms'][:12], 'coverage': e['coverage'], 'missing_terms': e['missing_terms'][:8], 'suggested_level': e['suggested_level'],
                                   'top': [f'{x["pid"]} ({x["score"]})' for x in e['evidence'][:3]], 'found_in': list(dict.fromkeys(x['coordinate'].split(' · p.')[0].split(' · ¶')[0].split(' · row')[0].split(' · lines')[0] for x in e['evidence'][:3])),
                                   **next(({'answer': rfl.clip(c.get('answer'), 240), 'level': c['level']} for c in qa if c['id'] == e['id']), {})} for e in ev]}
    conflicts = [{'question': e['id'], **c} for e in ev for c in e['conflicts']]
    levels = Counter(x['level'] for x in ans)
    unc = list(resolve('uncertainty') or []) if st.get('index_rebuilt') else []      # limits of the repair come first
    unc += [L('等级：supported = 每个论断都引到当前版本的段落且核对无误；supported_with_problems = 有引用问题（见 problems）；no_evidence = 资料不足，写明缺什么，related_passages 只是相关段落；conflicting = 来源互相矛盾；blocked = 相关文件不可读/无权限/无文字层',
              'levels: supported = every claim cites a passage of the current version and passed the check; supported_with_problems = see problems; no_evidence = the library has no answer, missing says what would be needed, related_passages are only related; conflicting = sources disagree; blocked = the file needed cannot be read'),
            L('检索按词项匹配（BM25），不理解同义改写；问题的关键词在资料里一个都找不到时判为缺证据，而不是硬答', 'retrieval matches words (BM25) and does not know synonyms; words of a question found nowhere are reported as missing evidence instead of being answered')]
    nos = [f for f in kb['files'] if not f['searchable']]
    if nos:
        unc.append(L('以下文件不能检索，答案可能因此不完整：', 'these files cannot be searched, answers may be incomplete: ') + '; '.join(f'{f["path"]} ({f["how"] or f["status"]})' for f in nos[:10]))
    notes = resolve('status_notes')
    notes = list(notes) if isinstance(notes, list) else []
    notes = [n for n in notes if '检索问题' not in n and 'have no answer yet' not in n and 'ingest' not in n]       # QA does not need the library to be copied
    notes = [n.replace('— 未入库，所以整体状态是 partial', '— 没有读到内容，答案里用不到它').replace('— not delivered, so the status is partial', '— content not read, no answer uses it') for n in notes]
    left = [x['id'] for x in ans if x['level'] == 'not answered yet']
    if left:
        notes.append(L(f'还没有回答的问题：{left}', f'questions without an answer: {left}'))
    bad = [x['id'] for x in ans if x['level'] == 'supported_with_problems']
    if bad:
        notes.append(L(f'引用核对有问题的回答：{bad}（见 answers[].claims[].problems）', f'answers with citation problems: {bad} (see claims[].problems)'))
    blocked_q = [x['id'] for x in ans if x['level'] == 'blocked']
    if blocked_q:
        notes.append(L(f'因文件不可读/无权限而无法回答的问题：{blocked_q}：拿到读取权限或可读副本后可以补答', f'questions blocked by unreadable files: {blocked_q}; they can be answered once a readable copy or read permission is there'))
    complete = bool(final and not left and not bad and not blocked_q and not (sec.get('unresolved') and st.get('ops')))      # questions decide the status; open library items count only when a work order asked for them
    gaps = [{'id': x['id'], 'question': x.get('question'), 'level': x['level'], **({'missing': x['missing']} if x.get('missing') else {}),
             **({'suggested_level': x['suggested_level']} if x.get('suggested_level') else {}),
             'missing_terms': next((e['missing_terms'] for e in ev if e['id'] == x['id']), None),
             'unreadable_files_named': next((e.get('blocked_files_named_by_question') for e in ev if e['id'] == x['id']), None)}
            for x in ans if x['level'] not in ('supported',)]
    search_index = {'passages': kb['N'], 'files_with_passages': sum(1 for f in kb['files'] if f['passages']), 'passages_per_file': {f['path']: f['passages'] for f in kb['files'] if f['passages']},
                    'not_searchable': [{k: f.get(k) for k in ('path', 'status', 'how')} for f in nos]}
    acc = (sec.get('permissions') or {}).get('access_scope')
    if isinstance(acc, dict) and acc.get('limited_documents'):           # an answer that quotes a restricted document passes its content on
        acc['limited_documents_cited'] = [{'question': x['id'], 'doc_id': d['doc_id']} for x in ans for d in x.get('documents') or [] if d.get('doc_id') in acc['limited_documents']] or 'none: no answer quotes a restricted document'
    res = {'case_id': st.get('case_id'), 'status': 'complete' if complete else 'partial',
           'summary': {'questions': len(ans), 'levels': dict(levels), 'passages_indexed': kb['N'], 'files': len(kb['files']),
                       'files_not_searchable': len(nos), 'documents': len(st['docs']), 'citations': len(st.get('qa_rows') or []), **(sec['summary'] or {})},
           'answers': ans, 'evidence': evidence, 'gaps': gaps, 'retrieval': retrieval, 'uncertainty': unc, 'conflicts': conflicts,
           'catalog': inv, 'index': lib_index if isinstance(lib_index, list) else {'search_index': search_index, **({'old_index_check': lib_index['old_index_check'].get('states')} if lib_index.get('old_index_check') else {})},
           **({'search_index': search_index} if isinstance(lib_index, list) else {}),
           **{k: v for k, v in sec.items() if k != 'summary'}, 'status_notes': notes, 'tool': f'kbqa {VERSION} + rfl {rfl.VERSION}', 'generated': rfl.NOW()}
    contract = st.get('contract') or {}
    fill = st.get('fill') or {}
    filled, lay, moved = {}, {'case_id': res['case_id'], 'status': res['status']}, {}
    for key in contract:
        if key in lay:
            filled[key] = 'same name'
            continue
        if key in res:
            lay[key], filled[key] = res[key], 'same name'
            moved[key] = key
            continue
        secs = pick_sections(key, contract.get(key), res)
        if not secs:
            lay[key], filled[key] = {'status': 'not_produced', 'reason': L('没有对应的产出；见 status_notes', 'nothing of this kind was produced; see status_notes')}, 'not produced'
        elif all(s in moved for s in secs):
            lay[key], filled[key] = f'{L("同", "see")} {", ".join(moved[s] for s in secs)}' + L('（同一份内容只写一次）', ' (same content, written once)'), '= ' + ' + '.join(secs)
        elif len(secs) == 1:
            lay[key], filled[key] = res[secs[0]], f'= {secs[0]}'
            moved[secs[0]] = key
        else:
            lay[key] = {s: (res[s] if s not in moved else f'{L("见", "see")} {moved[s]}') for s in secs[:3]}
            filled[key] = '= ' + ' + '.join(secs[:3])
            for s in secs[:3]:
                moved.setdefault(s, key)
    rfl.add_fill(lay, filled, fill if isinstance(fill, dict) else {}, contract)
    lay['contract_map'] = filled
    other = []
    for k, v in res.items():
        if k in lay:
            continue
        if k in moved:
            continue                           # written once, under the contract's name: contract_map says which
        if k in QA_KEEP or (st.get('ops') or (st.get('plan') or {}).get('targets')) and k in ('operations', 'recovery', 'aliases', 'unresolved', 'index_file', 'operation_log', 'alias_details', 'search_index'):
            lay[k] = v
        else:
            other.append(k)               # library bookkeeping the case did not ask for: kept out of result.json
    if other:
        lay['not_included'] = {'sections': other, 'why': 'the case contract does not ask for them; the questions are answered from the files in place'}
    lay = rfl.fit(lay, keep=set(st.get('contract') or {}))
    (out / 'result.json').write_text(rfl.pretty(lay) + '\n', encoding='utf-8')
    return lay


def cmd_result(a):
    st = rfl.load(a)
    kb = json.loads(kb_path(a).read_text(encoding='utf-8'))
    if a.fill:
        st['fill'] = json.loads(Path(a.fill).read_text(encoding='utf-8'))
    if a.ops:
        st['op_notes'] = json.loads(Path(a.ops).read_text(encoding='utf-8'))
    rfl.save(a, st)
    lay = write_result(a, st, kb, a.final)
    contract = st.get('contract') or {}
    miss = [k for k in contract if k not in lay]
    print(f'result.json：status={lay["status"]}；合同字段 {lay["contract_map"]}')
    issues = (['合同字段缺失 ' + str(miss)] if miss else []) + list(lay.get('status_notes') or [])[:6]
    print('自查：' + ('通过' if not issues and lay['status'] == 'complete' else '；'.join(issues or ['status partial（未加 --final 或仍有未完成项）'])))


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kbqa.py', description='source-linked QA over a research file library')
    ap.add_argument('--case', default=os.environ.get('RFL_CASE', '/input/case.json'))
    ap.add_argument('--task', default=os.environ.get('RFL_TASK'))
    ap.add_argument('--materials', default=os.environ.get('RFL_MATERIALS'))
    ap.add_argument('--work', default=os.environ.get('RFL_WORK', '/app/work'))
    ap.add_argument('--out', default=os.environ.get('RFL_OUT', '/app/output'))
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('start', help='inventory + versions + duplicates (rfl) and the passage index')
    p = sub.add_parser('auto', help='one call: start + ask for every question of the case + /app/work/answers.draft.json')
    p.add_argument('--top', type=int, default=4); p.add_argument('--chars', type=int, default=200)
    p = sub.add_parser('ask', help='evidence for each question: passages with coordinates, coverage, missing terms, conflicts')
    p.add_argument('questions', nargs='*'); p.add_argument('--all', action='store_true'); p.add_argument('--top', type=int, default=5); p.add_argument('--chars', type=int, default=220)
    p = sub.add_parser('answer', help='check the citations of answers.json and write answers.md / evidence.csv')
    p.add_argument('--answers', required=True)
    p = sub.add_parser('result', help='write result.json (case contract first)')
    p.add_argument('--fill'); p.add_argument('--final', action='store_true')
    p.add_argument('--ops', help='ops.json: [{"op_id": "W8", "status": "done", "result": "...", "evidence": "..."}] for work-order items left to you')
    a = ap.parse_args(argv)
    {'start': cmd_start, 'auto': cmd_auto, 'ask': cmd_ask, 'answer': cmd_answer, 'result': cmd_result}[a.cmd](a)
    return 0


if __name__ == '__main__':
    sys.exit(main())
