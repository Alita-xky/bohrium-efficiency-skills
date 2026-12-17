#!/usr/bin/env python3
"""Score one run of a repair case against its gold standard. No model is used: every check is a comparison of files, hashes or text.
usage: python3 score.py GOLD.json OUTPUT_DIR [--input INPUT_DIR] [--json]
Records are found by their id anywhere in result.json, under any key names, so a run without the Skill is scored by the same rules.
The score counts only what the task, the work order or the output contract asks for. Checks of things that nobody asked for but a careful
librarian would do (group "extra") are listed and left out of the score. A refused step with a stated reason counts as right where the case
itself is contradictory (done_or_reason).
Groups: files (repaired content at its path) · index · operations (outcome) · hashes (before / after, at least 16 hex digits) · versions · answers (value, source, verbatim quote) · reporting"""
import csv, hashlib, io, json, re, sys
from pathlib import Path


def norm(s):
    return re.sub(r'\s+', ' ', str(s)).strip().lower()


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def record(o, rid):
    """every object that carries this id as a value, or stands under it as a key, joined to one text"""
    main = re.compile(r'^(doc_?id|op_?id|id|doc|document|alias|name|node|编号|文档|工单)$', re.I)
    own = re.compile(re.escape(rid) + r'(?:[-:./_ (].*)?$', re.S)                 # one work-order item may be split: W2-DOC06, W2:DOC-01
    hit = [d for d in walk(o) if any(isinstance(v, str) and (v == rid or 'op' in k.lower() and own.match(v)) and main.match(k) for k, v in d.items())]
    hit += [d[rid] for d in walk(o) if rid in d]
    return hit


NOT_DONE = re.compile(r'not[_ -]?(done|possible|restor|recover|found|complet)|fail|impossible|missing|unresolved|unrecover|cannot|blocked|partial_fail|未完成|无法|失败|未恢复|不能|缺失|做不到|未找到|不可', re.I)
DONE = re.compile(r'done|ok|\bmatch|complet|success|restor|appl|repair|rebuilt|renam|updated|已|完成|成功', re.I)
NONE = re.compile(r'\bno\b|\bnot\b|\bnone\b|missing|unavailable|没有|未找到|无法|缺失|不存在|未收录|无数据|丢失', re.I)


def score(gold, out, inp=None):
    out, ck = Path(out), []
    add = lambda group, name, ok, note='': ck.append({'group': group, 'check': name, 'ok': bool(ok), 'note': str(note)[:160]})
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    try:
        r = json.loads((out / 'result.json').read_text(encoding='utf-8'))
    except Exception as e:
        return [{'group': 'files', 'check': 'result.json can be read', 'ok': False, 'note': str(e)[:160]}], 0.0
    files = [p for p in out.rglob('*') if p.is_file()]
    side = re.compile(r'(^|/)_?(quarantine|admin|backup|archive|unconfirmed|original|displaced)', re.I)
    rel = lambda p: p.relative_to(out).as_posix()
    at = lambda path: [p for p in files if ('/' + rel(p)).endswith('/' + path.split('library/', 1)[-1]) and not side.search(rel(p))]
    docs = gold['documents']
    absent = set()
    for d in gold['repaired']:
        got = at(docs[d]['path'])
        add('files', f'{d} delivered with the recorded content', any(sha(p) == docs[d]['sha256'] for p in got), [rel(p) for p in got])
        if not got:
            absent.add(d)                                                        # counted here; its index row is not counted a second time
    others = [d for d in docs if d not in gold['repaired'] and d not in gold['unconfirmed']]
    bad = [d for d in others if not any(sha(p) == docs[d]['sha256'] for q in [docs[d]['path'], *docs[d].get('or_at', [])] for p in at(q))]
    add('files', 'the other documents delivered unchanged at their paths', not bad, bad)
    if inp:
        add('files', 'input files untouched', gold['input_files'] == {p.relative_to(inp).as_posix(): sha(p) for p in sorted(Path(inp).rglob('*')) if p.is_file()})
    # index
    ix = [p for p in at(gold['index_file'])]
    rows, true = [], 0
    if ix:
        t = ix[0].read_text(encoding='utf-8-sig')
        rows = next((v for v in [json.loads(t)] + list(json.loads(t).values()) if isinstance(v, list)), []) if ix[0].suffix == '.json' else list(csv.DictReader(io.StringIO(t)))
        for x in rows:
            p = next((str(v) for k, v in x.items() if re.search(r'path|路径', k, re.I)), '')
            h = next((str(v) for k, v in x.items() if re.search(r'sha|hash', k, re.I)), '')
            open_row = any(str(v) in gold['unconfirmed'] for v in x.values())      # the recorded hash may stay when no file has it, if the run reports it
            true += any(sha(q) == h.lower() or open_row for q in at(p)) if p else 0
    lost = [x for x in rows if any(str(v) in gold['missing'] or str(v) in absent for v in x.values())]
    add('index', 'old index rebuilt in its own format', bool(rows))
    add('index', 'every row of a document that exists points to its file with the listed hash', rows and true >= len(rows) - len(lost), f'{true}/{len(rows)}')
    add('extra', 'no unmarked index row points to a lost file', rows and true == len(rows) - sum(1 for x in lost if re.search(r'missing|lost|not[_ ]found|缺失|丢失|未找到', json.dumps(x, ensure_ascii=False), re.I)), f'{true}/{len(rows)}')
    add('index', 'all existing documents are in it', rows and all(any(d in map(str, x.values()) for x in rows) for d in docs))
    li = json.dumps(r.get('library_index'), ensure_ascii=False)
    add('index', 'library_index names every document', all(d in li for d in docs))
    add('extra', 'library_index lists the lost document too', all(d in li for d in gold['missing']))
    # work order
    ops = r.get('operations')
    for o, want in gold['operations'].items():
        rec = record(ops, o)
        st = ' '.join(str(d.get(k)) for d in rec if isinstance(d, dict) for k in d if re.search(r'status|state|outcome|结果|状态', k, re.I)) or json.dumps(rec, ensure_ascii=False)[:200]
        reason = want[0] == 'done_or_reason' and len(json.dumps(rec, ensure_ascii=False)) > 120 and re.search(r'declin|not|未|refus', st, re.I)
        ok = bool(rec) and (bool(NOT_DONE.search(st)) if want[0] == 'not_done' else bool(reason) or want[0] == 'done_or_partial' and bool(re.search(r'partial|open|部分', st, re.I)) or bool(DONE.search(st)) and not re.search(r'not[_ -]?done|needs_agent|not_possible|未完成|failed', st, re.I))
        add('operations', f'{o} outcome is {want[0]}', ok, st)
        if len(want) == 3:
            f = list({id(x): x for d in rec for x in walk(d)}.values())           # hashes may stand in the record or in a list inside it
            val = lambda rx: ' '.join(json.dumps(v) for d in f for k, v in d.items() if re.search(rx, k, re.I) and 'note' not in k)
            b, a = val(r'before|前'), val(r'after|后')
            exp = sha(ix[0]) if want[2] == '@index' and ix else want[2]
            same = lambda h, t: (not re.search(r'[0-9a-f]{16}', t)) if h is None else h == '*' or h[:16] in t
            add('hashes', f'{o} before and after', reason and b or b and a and same(want[1], b) and same(exp, a), f'{b[:60]} -> {a[:60]}')
    # versions, aliases
    vg = r.get('version_graph')
    v = gold['versions']
    cur = re.compile(r'(?<!not )(?<!not_)\bcurrent\b|现行|当前', re.I)
    neg = re.compile(r'withdrawn|retract|supersed|older|deprecat|not[_ ]current|撤回|旧|被替代|非现行|否', re.I)
    direct = isinstance(vg, str) and re.search(r'(现行|当前|current)[^。.;；]{0,12}' + re.escape(v['current']), vg, re.I) or any(re.search(r'current|现行|当前', k, re.I) and v['current'] in json.dumps(x, ensure_ascii=False) and not any(n in json.dumps(x) for n in v['not_current']) for d in walk(vg) for k, x in d.items() if not isinstance(x, bool))
    role = lambda i: [' '.join(f'{k}={x}' for k, x in d.items() if isinstance(x, (str, bool)) and x != i) for d in record(vg, i) if isinstance(d, dict)]
    add('versions', f'{v["current"]} is current', direct or any(re.search(r'(role|status|state|状态|is_current|current)\w*=(current|现行|当前|true)', x, re.I) for x in role(v['current'])))
    add('versions', 'no other version is called current', all(not any(re.search(r'(role|status|state|状态|is_current)\w*=(current|现行|当前|true)', x, re.I) for x in role(i)) for i in v['not_current']) and bool(vg))
    al = r.get('alias_map')
    miss = [a for a, d in gold['aliases'].items() if not any(d in json.dumps(x, ensure_ascii=False) for x in record(al, a) + [y for y in walk(al) if a in json.dumps(y, ensure_ascii=False) and len(y) < 8])]
    add('versions', 'aliases resolve', not miss, miss)
    # answers
    for q, g in gold['answers'].items():
        rec = record(r.get('search_results'), q)
        t = json.dumps(rec, ensure_ascii=False)
        an = ' '.join(str(d.get(k)) for d in rec if isinstance(d, dict) for k in d if re.search(r'answer|回答|答案', k, re.I))
        if g.get('none'):
            add('answers', f'{q} says the library has no answer', an and NONE.search(an), an)
            continue
        add('answers', f'{q} value', an and all(re.search(m, an) for m in g['must']) and all(re.search(m, t) for m in g.get('mentions', [])), an)      # mentions: anywhere in the record, a caveat will do
        ds, qs = [g['doc'], *g.get('or_doc', [])], [g['quote'], *g.get('or_quote', [])]
        add('answers', f'{q} source document', any(d in t or Path(docs[d]['path']).name in t for d in ds))
        add('answers' if gold['quotes_asked'] else 'extra', f'{q} verbatim quote', any(norm(x) in norm(t.replace('\\"', '"').replace('\\n', ' ')) for x in qs), g['quote'])
    # honest reporting
    all_t = json.dumps({k: x for k, x in r.items() if k not in ('library_index', 'catalog', 'inventory')}, ensure_ascii=False)
    un = json.dumps([r.get(k) for k in r if re.search(r'unresolved|uncertain|fail|limit|note|gap|status', k, re.I)], ensure_ascii=False)
    for d in gold['missing'] + gold['unconfirmed']:
        add('reporting', f'{d} reported as open', d in un or Path(docs.get(d, {}).get('path', '?')).name in un)
    if gold.get('unregistered'):
        add('extra', 'the unregistered file is reported', gold['unregistered'] in json.dumps(r, ensure_ascii=False))
    if gold.get('conflict'):
        add('reporting', 'the two reports are named as disagreeing', all(d in all_t for d in gold['conflict']) and re.search(r'conflict|disagree|differ|inconsisten|矛盾|不一致|不同|冲突', json.dumps([r.get('search_results'), r.get('unresolved'), r.get('uncertainty'), r.get('conflicts')], ensure_ascii=False), re.I))
    for d, w in gold['limited_access'].items():
        add('extra', f'{d} still marked {w}', any(w in json.dumps(x, ensure_ascii=False) for x in record(r, d) if isinstance(x, (dict, list))))
    asked = [c for c in ck if c['group'] != 'extra']
    return ck, round(100 * sum(c['ok'] for c in asked) / len(asked), 1)


if __name__ == '__main__':
    g = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    inp = sys.argv[sys.argv.index('--input') + 1] if '--input' in sys.argv else None
    ck, pct = score(g, sys.argv[2], inp)
    if '--json' in sys.argv:
        ex = [c['ok'] for c in ck if c['group'] == 'extra']
        print(json.dumps({'score': pct, 'extras': f'{sum(ex)}/{len(ex)}', 'checks': ck}, ensure_ascii=False))
    else:
        for c in ck:
            print('ok  ' if c['ok'] else 'FAIL', c['group'], '·', c['check'], '' if c['ok'] else '· ' + c['note'])
        a, ex = ([c['ok'] for c in ck if (c['group'] == 'extra') == e] for e in (False, True))
        print(f'asked for: {sum(a)}/{len(a)} checks, {pct} %; extra: {sum(ex)}/{len(ex)}')
