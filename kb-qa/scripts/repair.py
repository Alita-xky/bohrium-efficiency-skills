"""repair.py (kb-qa copy) — used by rfl.py and kbqa.py: what the case itself declares, the state of every declared document, and the work order.

1. records()    tables, alias maps and notes written INSIDE case.json (or any JSON file of the case), with a pointer for every row
2. resolve()    each declared document (id + path, recorded hash) against the files present: ok, restored from a copy with the
                recorded hash, moved, restored by name only, changed without a good copy, missing
3. find_ops()/plan_ops()/close_ops()   the work order, item by item: what was done, hash before and after, evidence, or why not
4. rebuild_index()   the old index with the same columns, every row checked against the delivered library, every change listed
5. drill()      recovery.sh is really run on delivered files: delete, restore, compare the hash
Nothing here deletes or changes an input file."""
import copy
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ID_COL = re.compile(r'^(doc_?id|document_?id|id|item_?id|record_?id|file_?id|entry_?id|uid|编号|文档编号|资料编号|文件编号)$', re.I)
PATH_COL = re.compile(r'^(path|file_?path|rel_?path|relative_?path|location|file|filename|file_?name|current_?path|library_?path|stored_?as|源文件|文件|文件名|文件路径|路径|位置)$', re.I)
HASH_COL = re.compile(r'sha-?256|sha-?1|md5|hash|checksum|digest|校验|哈希', re.I)
TEXT_COL = re.compile(r'^(content|text|body|full_?text|正文|内容)$', re.I)
ALIAS_KEY = re.compile(r'alias|\baka\b|别名|曾用名|synonym|short_?name|简称|nickname', re.I)
OPS_KEY = re.compile(r'work_?order|operation|^ops?$|^actions?$|task_?list|^tasks$|^steps$|repair|^requests?$|^todo|^jobs?$|recover|工单|操作|任务列表|步骤|修复|恢复', re.I)
SEARCH_KEY = re.compile(r'question|quer|search|检索|问题|提问|lookup|retriev', re.I)
SKIP_KEY = re.compile(r'^(output_?contract|contract|schema|output_?schema|rubric|scoring)$', re.I)
INDEX_NAME = re.compile(r'index|catalog|registry|索引|目录|清单|台账', re.I)
BACKUP = re.compile(r'(^|/)(_?backups?|bak|old[ _-]?drive|archive[ds]?|trash|recycle|recovered|snapshots?|备份|回收站)(/|[-_ ]|$)', re.I)
REPAIR_RX = re.compile(r'repair|restor|recover|rebuild|re-?index|修复|恢复|重建|找回', re.I)


# ---------------------------------------------------------------------------- 1. what the case declares
def flat(row):
    """one level of nested dicts merged into the row; lists of scalars kept"""
    out = {}
    for k, v in row.items():
        if isinstance(v, dict) and all(not isinstance(x, (dict, list)) for x in v.values()):
            for k2, v2 in v.items():
                out.setdefault(str(k2), v2)
        else:
            out[str(k)] = v
    return out


def records(o, at='', key='', depth=0, parent=None):
    """yield (kind, key, rows) for every table-like value: kind rows -> [(pointer, dict)], map -> [(pointer, name, value)], strings -> [(pointer, text)]"""
    if depth > 6:
        return
    if isinstance(o, dict):
        vals = list(o.values())
        if depth and vals and all(isinstance(v, dict) for v in vals) and (set.intersection(*[set(v) for v in vals]) if len(vals) > 1 else path_of(flat(vals[0]))):
            yield 'rows', key, [(f'{at}.{k}', {'id': k, **flat(v)} if not any(ID_COL.match(str(x)) for x in v) else flat(v)) for k, v in o.items()]
        elif depth and vals and ALIAS_KEY.search(key) and all(isinstance(v, (str, int, list)) for v in vals):
            yield 'map', key, [(f'{at}.{k}', str(k), v) for k, v in o.items()]
        for k, v in o.items():
            if not SKIP_KEY.match(str(k)):
                yield from records(v, f'{at}.{k}' if at else str(k), str(k), depth + 1, parent)
    elif isinstance(o, list) and o:
        if all(isinstance(x, dict) for x in o):
            rows = []
            for i, x in enumerate(o):
                r = flat(x)
                if parent and not any(ID_COL.match(c) for c in r):
                    r['doc_id'] = parent
                rows.append((f'{at}[{i}]', r))
            yield 'rows', key, rows
            for i, x in enumerate(o):
                pid = next((str(v) for c, v in x.items() if ID_COL.match(str(c)) and isinstance(v, (str, int))), None)
                for k, v in x.items():
                    if isinstance(v, list) and v and all(isinstance(y, dict) for y in v):
                        yield from records(v, f'{at}[{i}].{k}', str(k), depth + 1, pid)
        elif all(isinstance(x, str) for x in o):
            yield 'strings', key, [(f'{at}[{i}]', x) for i, x in enumerate(o)]


def named(o, rx, at='', depth=0):
    """(key, pointer, value) for every key matching rx, not searching inside a match"""
    if depth > 4 or not isinstance(o, dict):
        return
    for k, v in o.items():
        p = f'{at}.{k}' if at else str(k)
        if SKIP_KEY.match(str(k)):
            continue
        if rx.search(str(k)) and isinstance(v, (list, dict, str)):
            yield str(k), p, v
        elif isinstance(v, dict):
            yield from named(v, rx, p, depth + 1)


def contract_fields(c):
    """output_contract as {field: description}, whatever shape the case uses"""
    meta = {'format', 'type', 'schema', 'file', 'filename', 'description', 'path', 'notes', 'title'}
    inner = {'fields', 'required_fields', 'required', 'properties', 'keys', 'sections', 'result_fields'}
    if isinstance(c, str):
        return {}
    if isinstance(c, list):
        out = {}
        for x in c:
            if isinstance(x, str):
                out[x] = ''
            elif isinstance(x, dict):
                n = x.get('name') or x.get('field') or x.get('key') or x.get('id')
                if n:
                    out[str(n)] = x.get('description') or x.get('desc') or ''
        return out
    if not isinstance(c, dict):
        return {}
    ins = [k for k in c if k.lower() in inner and isinstance(c[k], (list, dict))]
    if ins and all(k in ins or k.lower() in meta for k in c):
        out = {}
        for k in ins:
            for n, d in contract_fields(c[k]).items():
                out.setdefault(n, d)
        return out
    return dict(c)


def norm_path(p):
    return re.sub(r'^\./', '', str(p or '').strip().replace('\\', '/')).strip('/')


def at_path(items, listed):
    """files standing at a listed path: the same path, or the path below the materials folder; a bare name matches by name"""
    p = norm_path(listed)
    if not p:
        return []
    hit = [i for i in items if i['path'] == p or i['path'].endswith('/' + p)]
    return hit


def id_of(row):
    return next((str(v).strip() for k, v in row.items() if ID_COL.match(str(k)) and isinstance(v, (str, int)) and str(v).strip()), None)


def path_of(row):
    return next((str(v).strip() for k, v in row.items() if PATH_COL.match(str(k)) and isinstance(v, str) and v.strip()), None)


def hash_of(row):
    return next((str(v).strip().lower().replace('sha256:', '') for k, v in row.items() if HASH_COL.search(str(k)) and isinstance(v, str) and re.fullmatch(r'(?:sha256:)?[0-9a-fA-F]{32,64}', v.strip())), None)


def about_library(rows, names, items, declared, exact):
    """is a table found in a file about the files of this library? Many data files have columns called path, file, name or id.
    At least half of its rows (a third when the file is called index, catalog...) must name a file that is here, a recorded hash that a file
    has, or a document that the case itself declares"""
    have, hashes = {i['name'].lower() for i in items}, {i.get('sha256') for i in items}
    n, hit, index = 0, 0, bool(INDEX_NAME.search(names))
    for _, r in rows:
        p, h, d = path_of(r), hash_of(r), id_of(r)
        cells = [str(v) for v in r.values() if isinstance(v, (str, int)) and str(v).strip()]
        if not cells:
            continue
        n += 1
        hit += bool(h and h in hashes) or bool(p and (Path(norm_path(p)).name.lower() in have or norm_path(p) in declared)) or (not p or index) and (d in declared or any(exact(c) for c in cells))
    return hit > 0 and hit >= n * (0.33 if index else 0.5)


DECLARED = ('title', 'author', 'year', 'type', 'doc_type', 'access')


def register(reg, row, at, src, is_index):
    """a table row that names a document (id and path, or only a path) goes into the registry"""
    rid, p, h = id_of(row), path_of(row), hash_of(row)
    if not p or (re.search(r'\s', p) and not re.search(r'\.\w{1,5}$', p)):
        return None
    if not rid:
        rid = next((k for k, r in reg.items() if any(norm_path(x['path']) == norm_path(p) for x in r['paths'])), norm_path(p))
    r = reg.setdefault(rid, {'id': rid, 'paths': [], 'hashes': [], 'rows': []})
    r['paths'].append({'path': norm_path(p), 'at': at, 'index': is_index})
    if h:
        r['hashes'].append({'hash': h, 'at': at})
    r['rows'].append(at)
    for k, v in row.items():                     # what the row says about the document: kept for a document whose file is missing
        if str(k).lower() in DECLARED and v not in (None, '', [], {}):
            r.setdefault('declared', {}).setdefault(str(k).lower(), v)
    return rid


def lang(st):
    """texts written into the result follow the language of the case"""
    return (lambda zh, en: zh) if st.get('lang') == 'zh' else (lambda zh, en: en)


# ---------------------------------------------------------------------------- 2. every declared document against the files
def digest_of(it, n, cache):
    if n == 64:
        return it.get('sha256')
    k = (it['id'], n)
    if k not in cache:
        cache[k] = hashlib.new('md5' if n == 32 else 'sha1', Path(it['_abs']).read_bytes()).hexdigest()
    return cache[k]


def resolve(st):
    """state of every registered document; st['registry'][id] gets path, file, state, evidence, before"""
    items = [i for i in st['items'] if i.get('sha256')]
    allit, L = st['items'], lang(st)
    cache, serves = {}, Counter(i['id'] for r in st['registry'].values() for p in r['paths'] for i in at_path(allit, p['path']))
    for r in st['registry'].values():
        order = [p for p in r['paths'] if not p['index']] + [p for p in r['paths'] if p['index']]
        want = [h['hash'] for h in r['hashes']]
        good = [i for i in items if any(digest_of(i, len(h), cache) == h for h in want)]
        gid = {i['id'] for i in good}
        pick = None
        for p in order:                          # a listed path that holds the right content wins; then the case's own path, then the index path
            here = at_path(allit, p['path'])
            if here and (not want or any(i['id'] in gid for i in here)):
                pick = p
                break
        pick = pick or next((p for p in order if at_path(allit, p['path'])), None) or order[0]
        here = at_path(allit, pick['path'])
        r['path'], r['path_at'] = pick['path'], pick['at']
        r['other_paths'] = sorted({p['path'] for p in r['paths']} - {pick['path']})
        hash_at = r['hashes'][0]['at'] if r['hashes'] else None
        ok_here = [i for i in here if i['id'] in gid]
        base = Path(pick['path']).name
        r['before'] = {'path': here[0]['path'] if here else None, 'sha256': here[0].get('sha256') if here else None}
        if here and here[0]['status'] != 'ok' and not good:
            r.update(state='unreadable', file=None, evidence=f'{here[0]["path"]}: {"; ".join(here[0]["problems"]) or here[0]["status"]}')
        elif ok_here:
            r.update(state='ok', file=ok_here[0]['id'], evidence=L(f'哈希与 {hash_at} 登记的一致', f'hash equals the one recorded at {hash_at}'))
        elif here and not want:
            r.update(state='ok_no_recorded_hash', file=here[0]['id'], evidence=L(f'在 {pick["at"]} 给出的路径上；案例没有登记它的哈希', f'present at the path given at {pick["at"]}; the case records no hash for it'))
        elif good:
            g = sorted(good, key=lambda i: (i['name'].lower() != base.lower(), serves[i['id']] > 0, bool(BACKUP.search(i['path'])), len(i['path'])))[0]      # its own copy before the file of another document with the same content
            serves[g['id']] += 1
            if here:
                r.update(state='restored_content', file=g['id'], wrong_file=here[0]['id'],
                         evidence=L(f'{here[0]["path"]} 与 {hash_at} 登记的哈希不符；{g["path"]} 与之一致', f'{here[0]["path"]} does not have the hash recorded at {hash_at}; {g["path"]} has it'))
            else:
                r.update(state='restored_missing' if BACKUP.search(g['path']) else 'moved', file=g['id'],
                         evidence=L(f'{pick["path"]} 处没有文件；{g["path"]} 与 {hash_at} 登记的哈希一致', f'nothing at {pick["path"]}; {g["path"]} has the hash recorded at {hash_at}'))
        elif here:
            r.update(state='changed_no_good_copy', file=here[0]['id'],
                     evidence=L(f'{here[0]["path"]} 与 {hash_at} 登记的哈希不符，输入文件里也没有任何一份与之一致：原样保留', f'{here[0]["path"]} differs from the hash recorded at {hash_at} and no input file has that hash: kept as it is'))
        else:
            same = [i for i in items if i['name'].lower() == base.lower() or re.sub(r'[ _-]*(\(\d+\)|copy|副本)$', '', Path(i['name']).stem, flags=re.I).lower() + i['ext'] == base.lower()]
            if same and not want:
                r.update(state='restored_by_name', file=same[0]['id'], evidence=L(f'{pick["path"]} 处没有文件；{same[0]["path"]} 同名，但没有登记哈希可以确认', f'nothing at {pick["path"]}; {same[0]["path"]} has the same file name; no recorded hash to confirm it'))
            elif same:
                r.update(state='candidate_not_confirmed', file=None, candidate=same[0]['id'], candidates=[i['id'] for i in same],
                         evidence=L(f'{same[0]["path"]} 同名，但与 {hash_at} 登记的哈希不符：没有当作该文档使用', f'{same[0]["path"]} has the same name but not the hash recorded at {hash_at}: not used as the document'))
            else:
                r.update(state='missing', file=None, evidence=L(f'{pick["path"]} 处没有文件；{len(items)} 个可读的输入文件里没有一份的哈希或文件名与登记相符', f'nothing at {pick["path"]}; none of the {len(items)} readable input files has the recorded hash or name'))
    # files with the name of a document and another content: a name (or a newer date) does not make them the document
    used = {r.get('file') for r in st['registry'].values()}
    copy_mark = lambda n: re.sub(r'[ _-]*(\(\d+\)|copy|副本)$', '', Path(n).stem, flags=re.I).lower() + Path(n).suffix.lower()
    for r in st['registry'].values():
        if r.get('file') and r['hashes'] and r['state'] != 'changed_no_good_copy':
            h = next(i['sha256'] for i in items if i['id'] == r['file'])
            same = [i for i in items if i['id'] not in used and i['sha256'] != h and i['id'] != r.get('wrong_file') and copy_mark(i['name']) == copy_mark(Path(r['path']).name)]
            if same:
                r['rejected'] = [i['id'] for i in same]
                r['evidence'] += L('；同名但 sha256 不同、没有采用：', '; not used, same name but another sha256: ') + ', '.join(i['path'] for i in same[:4])
        elif r['state'] == 'changed_no_good_copy':
            r['candidates'] = [i['id'] for i in items if i['id'] not in used and copy_mark(i['name']) == copy_mark(Path(r['path']).name)]
    # two documents with the same content and one file left: each gets the content at its own path
    seen = {}
    for r in st['registry'].values():
        f = r.get('file')
        if f in seen and norm_path(r['path']) != norm_path(seen[f]['path']):
            twin = copy.deepcopy(next(i for i in items if i['id'] == f))
            twin.update(id=f'{f}-{r["id"]}', copy_for=r['id'])
            st['items'].append(twin)
            r['file'] = twin['id']
        elif f:
            seen.setdefault(f, r)
    at = {i['id']: i['path'] for i in st['items']}
    for r in st['registry'].values():
        if r.get('file') and r['state'] == 'moved':
            q = next((q for q in st['registry'].values() if q is not r and q.get('file') and q['state'] == 'ok' and at[q['file']] == at[r['file']]), None)
            if q:                                      # nothing was moved: the file belongs to the other document
                r.update(state='restored_missing', evidence=L(f'{r["path"]} 处没有文件。{r["id"]} 与 {q["id"]} 登记的 sha256 相同，说明两份的内容本来就一样：用 {q["id"]} 的文件 {at[q["file"]]} 复制一份放回，{q["id"]} 不动；如果是登记时抄错了哈希，{r["id"]} 原来的内容就无从得知',
                                                              f'nothing at {r["path"]}. {r["id"]} and {q["id"]} are registered with the same sha256, so their content is the same: a copy of {at[q["file"]]}, the file of {q["id"]}, is delivered here; {q["id"]} stays as it is. If the hash was copied wrongly when {r["id"]} was registered, its original content is unknown'))
    return st['registry']


def own_rows_first(st, by, colname, field):
    """two documents may hold the same content, so a hash finds both: what a document's own rows say about it wins on its file"""
    doc_of = {at: r['id'] for r in st['registry'].values() for at in r['rows']}
    for r in st['registry'].values():
        f = by.get(r.get('file'))
        for k, v in (r.get('declared') or {}).items() if f else ():
            key = 'meta_' + colname(k)
            cur = f['fields'].get(key)
            if cur is None or str(cur['value']) != str(v):
                where, _, ptr = r['rows'][0].partition(' ')
                f['fields'][key] = field(v, where, f'{ptr} column "{k}"')
    row = lambda at: next((d for p, d in doc_of.items() if at == p or at.startswith(p + ' ') or at.endswith(' ' + p)), None)
    st['meta_conflicts'] = [c for c in st['meta_conflicts'] if len({d for d in map(row, c['at']) if d}) < 2]


def repair_mode(st, case, task):
    reg = st['registry']
    if len(reg) < 2 or (st.get('rules') or {}).get('layout'):
        return False
    found = sum(1 for r in reg.values() if r.get('file'))
    text = json.dumps({k: v for k, v in case.items() if k != 'output_contract'}, ensure_ascii=False)[:200000] + task
    return found >= max(2, 0.4 * len(reg)) and bool(st.get('ops') or REPAIR_RX.search(text))      # a question-only case is not repaired, its stale index is only reported


def strip_lib(p):
    return re.sub(r'^library/', '', norm_path(p))


def targets(st):
    """where every file goes in repair mode: the document's own path; displaced content to _quarantine, admin files to _admin"""
    by = {i['id']: i for i in st['items']}
    pre = Counter(by[r['file']]['path'][:-len(r['path'])] for r in st['registry'].values() if r.get('file') and by[r['file']]['path'].endswith(r['path']))
    pre = pre.most_common(1)[0][0] if pre else ''
    rel = lambda p: strip_lib((p[len(pre):] if pre and p.startswith(pre) else p).replace('!/', '_contents/'))
    t, role = {}, {}
    for r in st['registry'].values():
        if r.get('file'):
            if r['file'] in t:                   # two records, one file
                r['shares_file_with'] = next(x['id'] for x in st['registry'].values() if x is not r and x.get('file') == r['file'])
                continue
            t[r['file']], role[r['file']] = strip_lib(r.get('new_path') or r['path']), r['id']
    used = {by[f]['sha256'] for f in t}
    admin = {x['id'] for x in st['tables'] if x.get('id')} | set(st.get('ops_files', [])) | set(st.get('old_index_files', []))
    noted = {c['at'].split(' line ')[0] for c in st.get('claims', [])}
    adm_name = re.compile(r'note|readme|log|alias|metadata|work_?order|工单|说明|记录|别名', re.I)
    new = 0
    for i in st['items']:
        if i['id'] in t or i['status'] != 'ok':
            continue
        wrong = next((r for r in st['registry'].values() if r.get('wrong_file') == i['id'] or i['id'] in r.get('rejected', [])), None)
        cand = next((r for r in st['registry'].values() if i['id'] in r.get('candidates', [])), None)
        if wrong or i['id'] in st.get('quarantine', []):
            t[i['id']], role[i['id']] = '_quarantine/' + rel(i['path']), ('displaced: ' if not wrong or wrong.get('wrong_file') == i['id'] else 'rejected candidate for ') + (wrong['id'] if wrong else 'work order')
        elif i.get('sha256') in used:
            continue                             # recorded as an identical copy of a delivered document
        elif i['id'] in admin or re.search(r'(^|/)_?admin/', i['path']) or (adm_name.search(i['name']) and i['path'] in noted):
            t[i['id']], role[i['id']] = '_admin/' + rel(i['path']), 'administrative file'
        else:
            t[i['id']] = ('_unconfirmed/' if cand else '') + rel(i['path'])
            role[i['id']] = f'candidate for {cand["id"]}, not confirmed' if cand else 'not registered'
            if not cand:
                new += 1
                st.setdefault('unregistered', {})[i['id']] = f'NEW-{new:02d}'
    return t, role


# ---------------------------------------------------------------------------- 3. work order
KINDS = [('restore', r'restor|recover|undelete|恢复|找回'), ('index', r'index|索引'), ('dedupe', r'dedup|duplicat|去重|重复'), ('alias', r'alias|别名'),
         ('rename', r'renam|move|relocat|重命名|改名|移动|归位'), ('quarantine', r'quarantine|delete|remove|discard|隔离|删除|移除'), ('verify', r'verif|check|validat|checksum|hash|audit|校验|核对|检查'),
         ('version', r'version|supersed|lineage|版本|替代'), ('metadata', r'metadata|update|set\b|correct|complete|fill|tag|access|permission|元数据|补全|更正|权限|字段'),
         ('archive', r'archiv|packag|export|归档|打包'), ('search', r'search|quer|answer|find|检索|查询|回答')]
COL = {'op_id': r'^(op_?id|id|step|no|number|order|seq|编号|序号)$', 'action': r'^(action|operation|op|type|kind|verb|command|动作|操作|类型)$',
       'target': r'^(targets?|doc_?ids?|documents?|docs?|files?|paths?|items?|subject|object|对象|目标|文档|文件)$',
       'to': r'^(to|new_?path|new_?name|destination|dest|rename_?to|move_?to|目标路径|新路径|新名称)$', 'set': r'^(set|fields|values?|updates?|metadata|changes)$',
       'source': r'^(from|source|backup|来源|备份)$', 'field': r'^(field|key|字段)$', 'alias': r'^(alias(es)?|name|别名)$'}


def find_ops(case, items, read, extra=None):
    """the work order: a list of operations inside case.json or in a JSON/CSV file named like one; plain sentences are kept as text"""
    out, files = [], []

    def add(v, at):
        seq = v if isinstance(v, list) else next((x for x in v.values() if isinstance(x, list) and x), None) if isinstance(v, dict) else None
        if seq is None and isinstance(v, dict) and v and all(isinstance(x, (str, dict)) for x in v.values()):
            seq = [{'op_id': k, **(x if isinstance(x, dict) else {'detail': x})} for k, x in v.items()]
        for n, x in enumerate(seq or [], 1):
            if isinstance(x, str) and x.strip():
                x = {'detail': x.strip()}
            if not isinstance(x, dict):
                continue
            op = {'raw': x, 'at': f'{at}[{n - 1}]'}
            for c, rx in COL.items():
                k = next((k for k in x if re.match(rx, str(k), re.I) and k not in op.get('_used', [])), None)
                if k is not None and x[k] not in (None, ''):
                    op[c] = x[k]
                    op.setdefault('_used', []).append(k)
            op['op_id'] = str(op.get('op_id') or f'op{n}')
            used = op.pop('_used', [])
            op['detail'] = '; '.join(str(v2) for k2, v2 in x.items() if k2 not in used and isinstance(v2, (str, int, float)))[:400]
            out.append(op)
    for k, at, v in named(case, OPS_KEY):
        if not SEARCH_KEY.search(k):
            add(v, f'case.json {at}')
    if extra and Path(extra).exists():              # written by the agent from a work order in running text
        add(json.loads(Path(extra).read_text(encoding='utf-8')), Path(extra).name)
    for it in items:
        if it['status'] == 'ok' and re.search(r'work_?order|operation|repair|recover|todo|工单|操作|修复|恢复', it['name'], re.I) and it.get('type') in ('json', 'csv', 'tsv'):
            try:
                t = read(it['_abs'])
                v = json.loads(t) if it['type'] == 'json' else list(csv.DictReader(io.StringIO(t), delimiter='\t' if it['type'] == 'tsv' else ','))
            except Exception:
                continue
            if isinstance(v, dict):
                v = next((x for x in v.values() if isinstance(x, list)), [])
            if v and isinstance(v[0], dict) and any(re.match(COL['action'], str(c), re.I) for c in v[0]):
                add(v, it['path'])
                files.append(it['id'])
    return out, files


def kind_of(op):
    for t in (str(op.get('action') or ''), op.get('detail') or ''):
        for k, rx in KINDS:
            if re.search(rx, t, re.I):
                return k
    return 'agent'


def docs_of(st, v, lookup_exact):
    """registered documents a target value names: ids, aliases, paths, or everything"""
    reg = st['registry']
    vals = v if isinstance(v, list) else re.split(r'\s*[,;，；、]\s*', str(v)) if isinstance(v, str) else [str(v)]
    out, unknown = [], []
    for x in vals:
        x = str(x.get('doc_id') or x.get('path') or x) if isinstance(x, dict) else str(x).strip()
        if re.fullmatch(r'all|everything|\*|全部|所有(文件|文档)?|library|全库', x, re.I):
            return list(reg), []
        low = x.lower()
        hit = [k for k in reg if k.lower() == low] or [k for k, r in reg.items() if any(norm_path(p['path']).lower() == norm_path(x).lower() for p in r['paths'])] \
            or [a['doc_id'] for a in st.get('alias_map', []) if a['alias'].lower() == low and a.get('doc_id') in reg]
        if not hit:
            ids = lookup_exact(x)
            hit = [k for k, r in reg.items() if r.get('file') in ids or r.get('wrong_file') in ids]
        if not hit and re.search(r'\w/|/\w|^\w+$', x):
            hit = [k for k, r in reg.items() if norm_path(r['path']).lower().startswith(norm_path(low).rstrip('/') + '/')]
        out += hit or []
        if not hit:
            unknown.append(x)
    return list(dict.fromkeys(out)), unknown


def plan_ops(st, lookup_exact, colname, F):
    """effects that must be known before files are delivered: new paths, metadata values, aliases, displaced files"""
    by = {i['id']: i for i in st['items']}
    for op in st['ops']:
        op['kind'] = kind_of(op)
        if op.get('target') in (None, ''):           # a sentence: the ids, aliases and paths it mentions are the targets
            low = ' ' + str(op.get('detail') or '') + ' '
            names = {**{k: k for k in st['registry']}, **{a['alias']: a['doc_id'] for a in st.get('alias_map', []) if a.get('doc_id')}, **{r['path']: k for k, r in st['registry'].items() if r.get('path')}}
            hit = [v for k, v in names.items() if len(k) > 1 and re.search(r'(?<![\w-])' + re.escape(k) + r'(?![\w-])', low, re.I)]
            if hit:
                op['target'] = list(dict.fromkeys(hit))
        if op['kind'] == 'rename' and not op.get('to'):
            m = re.search(r'(?:\bto\b|->|→|为|到)\s*[`"“]?([\w./-]+/[\w./-]*|[\w-]+\.\w{1,5})', str(op.get('detail') or ''))
            if m:
                op['to'] = m.group(1)
        op['docs'], op['unknown'] = docs_of(st, op['target'], lookup_exact) if op.get('target') not in (None, '') else ([], [])
        if not op['docs'] and op.get('target') in (None, '') and op['kind'] in ('restore', 'verify', 'dedupe', 'version'):
            op['docs'] = [k for k, r in st['registry'].items() if op['kind'] != 'restore' or r['state'] not in ('ok', 'ok_no_recorded_hash')]
        if op['kind'] == 'restore' and op['docs'] and all(st['registry'][d]['state'] == 'restored_by_name' for d in op['docs']) and isinstance(op.get('source'), str):
            src = at_path(st['items'], op['source'])
            if src and src[0].get('sha256'):
                for d in op['docs']:
                    st['registry'][d].update(file=src[0]['id'], evidence=lang(st)(f'工单（{op["at"]}）指定来源 {src[0]["path"]}；没有登记哈希可以确认', f'the work order ({op["at"]}) names {src[0]["path"]} as the source; no recorded hash to confirm it'))
        if op['kind'] == 'rename' and op.get('to') and len(op['docs']) == 1:
            r = st['registry'][op['docs'][0]]
            to = norm_path(op['to'])
            op['old_path'] = r.get('new_path') or r['path']
            if '/' not in to:
                to = str(Path(op['old_path']).parent / to)
            if not Path(to).suffix or str(op['to']).endswith('/'):
                to = to + '/' + Path(op['old_path']).name
            r['new_path'] = op['new_path'] = norm_path(to)
        if op['kind'] == 'metadata':
            vals = op.get('set') if isinstance(op.get('set'), dict) else {str(op['field']): op.get('set') if op.get('set') is not None else op.get('to')} if op.get('field') else {}
            op['applied'] = []
            for d in op['docs']:
                f = by.get(st['registry'][d].get('file'))
                for k, v in vals.items():
                    if f is None or v in (None, ''):
                        continue
                    key = 'meta_' + colname(str(k))
                    old = (f['fields'].get(key) or {}).get('value')
                    f['fields'][key] = F(v, op['at'], f'work order {op["op_id"]}')
                    seen = str(v).lower() in (f.get('_text') or '').lower()
                    op['applied'].append({'doc_id': d, 'field': k, 'before': old, 'after': v, 'in_file': seen, 'evidence': lang(st)('工单给出的值；' + ('文件正文里有' if seen else '文件本身没有写明') + '；只改资料库记录，文件字节不变', 'value given by the work order; ' + ('the file text contains it' if seen else 'the file itself does not state it') + '; library record only, file bytes unchanged')})
        if op['kind'] == 'alias':
            names = op.get('alias')
            names = names if isinstance(names, list) else [names] if names else []
            for n in names:
                if len(op['docs']) == 1 and not any(a['alias'] == n for a in st['alias_map']):
                    st['alias_map'].append({'alias': str(n), 'doc_id': op['docs'][0], 'at': op['at']})
                    op.setdefault('applied', []).append(str(n))
        if op['kind'] == 'quarantine':
            for d in op['docs']:
                f = st['registry'][d].get('file')
                if f:
                    st.setdefault('quarantine', []).append(f)
                    st['registry'][d].update(quarantined=True)


def hx(h):
    return h or None                            # full hash: a shortened one cannot be compared


def op_hashes(st, op, rec, det, after):
    """before_sha256 / after_sha256 (one value, or one per document) and evidence at the top of every work-order record"""
    reg, k = st['registry'], op['kind']
    by = {i['id']: i for i in st['items']}
    pair, note, L = {}, None, lang(st)
    if k in ('restore', 'verify'):
        pair = {d: (hx(reg[d]['before']['sha256']), after(d)['sha256']) for d in op['docs']}
        if k == 'verify' and op['docs']:
            rec['recorded_sha256'] = {d: (reg[d]['hashes'][0]['hash'] if reg[d]['hashes'] else None) for d in op['docs']}
        if any(v == (None, None) for v in pair.values()):
            note = L('before、after 为空：资料里没有这个内容的文件', 'null before and after: no file with this content exists in the materials') + (L('；before 为空：原来缺失', '; null before: the file was missing') if any(v[0] is None and v[1] for v in pair.values()) else '')
        elif any(v[0] is None for v in pair.values()):
            note = L('before 为空：文件原来缺失', 'null before: the file was missing')
    elif k == 'index':
        ix = st.get('index_rebuilt') or {}
        pair = {'index': (ix.get('old_sha256'), ix.get('sha256'))}
    elif k == 'dedupe':
        pair = {x['copy']: (x.pop('_h'), None) for x in det if '_h' in x}
        note = L('after 为空：副本不再放进资料库，保留的那份哈希相同，原始文件未动', 'null after: the copy is not delivered; the kept file has the same hash, the input file is untouched') if pair else None
    elif k == 'rename' and op['docs'] and op.get('new_path'):
        pair = {op['docs'][0]: (hx((by.get(reg[op['docs'][0]].get('file')) or {}).get('sha256')), after(op['docs'][0])['sha256'])}
    else:
        docs = [d for d in op['docs'] if after(d)['sha256']]
        pair = {d: (after(d)['sha256'],) * 2 for d in docs}
        note = {'metadata': L('文件字节不变，只改了资料库记录（见 record_changes）', 'file bytes unchanged: only the library record changed (record_changes)'), 'quarantine': L('文件移到隔离区，字节不变', 'the file was moved, its bytes are unchanged')}.get(k, L('这一步不改动文件', 'this step changes no file')) if docs else L('这一步不针对单个文件', 'this step works on no single file')
    for n, key in enumerate(('before_sha256', 'after_sha256')):
        rec[key] = None if not pair else next(iter(pair.values()))[n] if len(pair) == 1 else {d: v[n] for d, v in pair.items()}
    if note:
        rec['hash_note'] = note
    if not rec.get('evidence'):
        ev = list(dict.fromkeys(str(x['evidence']) for x in det if isinstance(x, dict) and x.get('evidence')))
        rec['evidence'] = (L('重新计算每份文件的 sha256，与登记值（recorded_sha256）逐份比较；不符的见 items', 'sha256 of every file computed again and compared with the recorded one (recorded_sha256); differences: items') if k == 'verify' else '; '.join(ev)[:700]) or rec.get('result') or None
    return rec


def close_ops(st, out):
    """outcome of every work-order item, from what is really in the delivered library now"""
    rows = {r['id']: r for r in (st.get('ingest') or {}).get('rows', [])}
    by, L = {i['id']: i for i in st['items']}, lang(st)
    notes = {str(x.get('op_id') or x.get('id')): x for x in st.get('op_notes') or [] if isinstance(x, dict)}
    recs = []

    def after(d):
        r = st['registry'][d]
        row = rows.get(r.get('file') or r.get('shared')) or {}
        p = Path(out) / 'library' / (row.get('target') or '?')
        return {'path': 'library/' + row['target'], 'sha256': hx(hashlib.sha256(p.read_bytes()).hexdigest())} if row.get('target') and p.exists() else {'path': None, 'sha256': None}
    for op in st.get('ops') or []:
        k, reg = op['kind'], st['registry']
        rec = {'op_id': op['op_id'], 'action': op.get('action') or op.get('detail', '')[:80], 'target': op.get('target'), 'status': None}
        det = []
        if not rows and k != 'agent':
            rec['status'] = 'planned'
        elif k == 'restore':
            for d in op['docs']:
                r = reg[d]
                s = {'restored_content': 'done', 'restored_missing': 'done', 'moved': 'done', 'restored_by_name': 'done_not_hash_confirmed', 'ok': 'already_ok', 'ok_no_recorded_hash': 'already_ok'}.get(r['state'], 'not_possible')
                det.append({'doc_id': d, 'status': s, 'path_before': r['before']['path'], 'path_after': after(d)['path'], 'restored_from': by[r['file']]['path'] if r.get('file') and s.startswith('done') else None, 'evidence': r['evidence']})
        elif k == 'verify':
            c = Counter(reg[d]['state'] for d in op['docs'])
            bad = [d for d in op['docs'] if reg[d]['state'] not in ('ok', 'ok_no_recorded_hash')]
            det = [{'doc_id': d, 'state': reg[d]['state'], 'evidence': reg[d]['evidence']} for d in bad]
            left = [d for d in bad if not reg[d].get('file') or reg[d]['state'] == 'changed_no_good_copy']
            rec['result'] = L(f'核对 {len(op["docs"])} 份文档：', f'{len(op["docs"])} documents checked: ') + ', '.join(f'{a} {b}' for a, b in c.items())
            rec['status'] = 'done' if not left else 'done_with_open_items'
            rec['open_items'] = left
        elif k == 'index':
            ix = st.get('index_rebuilt')
            rec['status'] = 'done' if ix and ix['check']['ok'] == ix['check']['rows'] else 'failed' if ix else 'not_possible'
            if ix:
                rec.update(result=L(f'{ix["file"]}：{ix["check"]["ok"]}/{ix["check"]["rows"]} 行都指向交付的文件且哈希一致；相对旧索引有 {len(ix["changes"])} 处变化', f'{ix["file"]}: {ix["check"]["ok"]}/{ix["check"]["rows"]} rows point to a delivered file with the listed hash; {len(ix["changes"])} changes against the old index') + (L(f'；{", ".join(ix["missing_entries"])} 缺失，单独列出', f'; {", ".join(ix["missing_entries"])} kept apart as missing') if ix.get('missing_entries') else ''), index_file=ix['file'], evidence=L('逐行重读并与交付的文件比较；每行的变化见 index_changes.csv', 'every row re-read and compared with the delivered file; row by row: index_changes.csv'))
        elif k == 'dedupe':
            base = norm_path(op['target']) if isinstance(op.get('target'), str) and '/' in op['target'] else ''
            det = [{'copy': r['source'], '_h': r['sha256_source'], 'kept': by[r['duplicate_of']]['path'], 'evidence': L(f'{r["source"]} 与 {by[r["duplicate_of"]]["path"]} 的 sha256 相同：{r["sha256_source"]}', f'{r["source"]} and {by[r["duplicate_of"]]["path"]} have the identical sha256 {r["sha256_source"]}'), 'outcome': L('只登记，不再复制进资料库；原始文件未动', 'recorded, not copied into the library; the input file is untouched')}
                   for r in rows.values() if r.get('duplicate_of') and (not base or base in r['source'] or base in by[r['duplicate_of']]['path'])]
            rec['status'], rec['result'] = ('done', L(f'{len(det)} 份内容相同的副本', f'{len(det)} identical copies')) if det else ('already_ok', L('那里没有内容相同的文件（按 sha256 比较）', 'no identical files there (compared by sha256)'))
        elif k == 'rename':
            if op.get('new_path') and op['docs']:
                r = reg[op['docs'][0]]
                a = after(op['docs'][0])
                rec.update(status='done' if a['path'] else 'not_possible', path_before=op['old_path'], path_after=a['path'], evidence=L('前后哈希相同；索引和别名跟随文档编号', 'same hash before and after; index and alias rows follow the document id'))
        elif k == 'metadata':
            det = op.get('applied') or []
            rec['status'] = 'done' if det else None
        elif k == 'alias':
            if op.get('applied'):
                rec.update(status='done', result=f'alias {op["applied"]} -> {op["docs"][0]}')
        elif k == 'version':
            docs = [d for d in st['docs'] if len(d['versions']) > 1 and (not op['docs'] or any(reg[x].get('file') in d['members'] for x in op['docs']))]
            det = [{'chain': [next((r['id'] for r in reg.values() if r.get('file') == v['representative']), by[v['representative']]['path']) + (' (current)' if v['representative'] == d['current'] else '') for v in d['versions']],
                    'evidence': [s['evidence'] for s in d['supersedes']]} for d in docs]
            rec['status'], rec['result'] = ('done', f'{len(det)} version chain(s)') if det else (None, None)
        elif k == 'quarantine':
            det = [{'doc_id': d, 'after': after(d), 'outcome': 'moved to _quarantine in the delivered library, not deleted'} for d in op['docs']]
            rec['status'] = 'done' if det else None
        elif k == 'archive' and st.get('archive'):
            rec.update(status='done', result=f'{st["archive"].get("file")}: every member re-read and compared')
        elif k == 'search':
            rec.update(status='done' if st.get('answers') or st.get('qa_answers') else 'needs_agent', result='see the answers section')
        if det:
            rec['items'] = det
            ss = {x.get('status') for x in det if x.get('status')}
            if ss and not rec['status']:
                rec['status'] = ss.pop() if len(ss) == 1 else 'done_with_open_items' if any(s.startswith(('done', 'already')) for s in ss) else 'not_possible'
        if op['unknown'] and not op['docs']:
            rec['status'], rec['evidence'] = 'not_possible', L(f'{op["unknown"]} 不是案例里已知的文档编号、别名或路径', f'{op["unknown"]} is not a document id, alias or path known to the case')
        if not rec['status']:
            rec['status'] = 'needs_agent'
            rec['what'] = (op.get('detail') or str(op.get('action')))[:200]
        if rows or k == 'agent':
            op_hashes(st, op, rec, det, after)
        if k == 'metadata' and det:
            rec['record_changes'] = rec.pop('items', None)
            if any(x.get('in_file') is False for x in det):
                rec['limits'] = L('这个值只来自工单，文件本身没有写明，未能核实', 'the value comes from the work order only; the file itself does not state it, so it is not verified')
        if k == 'version' and det:
            rec['limits'] = L('先后顺序的可靠程度取决于依据：见 version_graph.edges[].basis', 'the order is as good as its basis: see version_graph.edges[].basis')
        one = rec.get('items') or []
        if k == 'restore' and len(one) == 1:              # one document: no list inside the record
            rec.update({a: b for a, b in rec.pop('items')[0].items() if a not in ('doc_id', 'status', 'evidence')})
        n = notes.get(op['op_id'])
        if n and n.get('status') and rec['status'] in ('needs_agent', 'not_possible', 'done_with_open_items'):
            rec.update({a: b for a, b in n.items() if a not in ('op_id', 'id', 'detail', 'action', 'target') and b not in (None, '')}, closed_by='agent')
            rec.setdefault('limits', L('由 Agent 撰写，未经人工审核', 'written by the agent, not reviewed by a person'))
            of = Path(out) / str(n.get('output') or n.get('output_file') or '?')
            if of.is_file():
                rec['after_sha256'], rec['hash_note'] = hashlib.sha256(of.read_bytes()).hexdigest(), f'after = the file {n.get("output") or n.get("output_file")} written by this step'
        rec['from'] = op['at']
        first = ('op_id', 'action', 'target', 'status', 'result', 'before_sha256', 'after_sha256', 'hash_note', 'evidence', 'limits')
        rec = {**{a: rec[a] for a in first if a in rec}, **{a: b for a, b in rec.items() if a not in first}}
        recs.append({a: b for a, b in rec.items() if b not in (None, [], '') or a in ('before_sha256', 'after_sha256')})
    return recs


def doc_graph(st, by):
    """versions in the case's own document ids: real version relations, replaced wrong content and identical copies are three different things"""
    reg, L = st['registry'], lang(st)
    rid = {r['file']: r['id'] for r in reg.values() if r.get('file')}
    rows = {r['id']: r for r in (st.get('ingest') or {}).get('rows', [])}
    name = lambda f: rid.get(f) or by[f]['path']
    lib = lambda f: 'library/' + rows[f]['target'] if rows.get(f, {}).get('target') else None
    text = {c['at']: c['text'] for c in st.get('claims', [])}
    nodes, edges, wrong, copies, loose = [], [], [], [], []
    for d in st['docs']:
        vs = [v for v in d['versions'] if v.get('role') != 'displaced']
        for v in d['versions']:
            f = v['representative']
            if v.get('role') == 'displaced':
                wrong.append({'document': next((r['id'] for r in reg.values() if r.get('wrong_file') == f or f in r.get('rejected', [])), None), 'found_as': L('文档路径上的内容', 'content at the document path') if any(r.get('wrong_file') == f for r in reg.values()) else L('另一份同名文件', 'another copy with the same name'), 'wrong_content': by[f]['path'], 'wrong_sha256': by[f]['sha256'], 'set_aside_as': lib(f), **next(({'used_instead': by[r['file']]['path'], 'used_sha256': by[r['file']]['sha256']} for r in reg.values() if r.get('file') and (r.get('wrong_file') == f or f in r.get('rejected', []))), {}),
                              'evidence': L('采用的文件与登记哈希一致，这一份不一致；这是修复，不是新版本', 'the used file has the recorded hash, the wrong one has not; this is a repair, not a newer version')})
                continue
            if f in rid:
                cur = v['representative'] == d['current']
                nodes.append({'doc_id': rid[f], 'path': lib(f) or by[f]['path'], 'role': ('current' if cur else 'withdrawn' if v.get('role') == 'deprecated' else v.get('role')) if len(vs) > 1 or v.get('role') == 'deprecated' and not cur else 'only version'})
                if v.get('warning'):
                    nodes[-1].update(role=v['warning']['note_says'], evidence=f'note {v["warning"]["at"]}', note_text=v['warning']['text'])
            if len(v['files']) > 1:
                copies.append({'kept': name(f), 'identical_copies': [by[x]['path'] for x in v['files'] if x != f], 'sha256': by[f]['sha256']})
        for a, b in zip(vs, vs[1:]):
            s = next((s for s in d['supersedes'] if s['newer'] == b['representative'] and s['older'] == a['representative']), {})
            ev = str(s.get('evidence') or 'order by date or name, no note')
            adm = ev.startswith('note ')
            gone = next((c for c in st.get('claims', []) if c['kind'] == 'deprecated' and b['representative'] in c['files']), None) if b.get('role') == 'deprecated' else None
            if gone:                                 # a later number that was withdrawn supersedes nothing
                edges.append({'newer': name(b['representative']), 'older': name(a['representative']), 'relation': L('编号更高但已撤回，不替代前一版', 'later version, withdrawn: does not supersede'), 'basis': L('行政说明', 'administrative note'), 'evidence': f'note {gone["at"]}', 'note_text': gone['text'][:240]})
                continue
            basis = 'administrative note' if adm else 'version number or date in the file name' if re.match(r'(version|date)_in_name|final', ev) else 'statement or date in a file' if re.match(r'version_in_note|date_in_note|embedded', ev) else 'file modification time only (weak)' if ev.startswith('mtime') else 'no ordering evidence'
            if basis.startswith(('file modification', 'no ')):      # no relation is claimed where nothing states one
                loose.append({'files': [name(a['representative']), name(b['representative'])], 'evidence': ev if basis.startswith('file') else L('内容相近，先后没有依据', 'similar content, nothing states an order')})
                continue
            basis = L({'administrative note': '行政说明', 'version number or date in the file name': '文件名里的版本号或日期', 'statement or date in a file': '文件内的说明或日期', 'file modification time only (weak)': '只有修改时间（弱）'}.get(basis, '没有先后依据'), basis)
            edges.append({'newer': name(b['representative']), 'older': name(a['representative']), 'relation': 'supersedes', 'basis': basis, 'evidence': ev, **({'note_text': text[ev[5:]][:240]} if adm and ev[5:] in text else {}), **({'limits': L('先后关系只依据这条说明，不是出版方的修订记录', 'the relation rests on this note; it is not a publisher revision')} if adm else {}),
                          **({'first_difference': s['difference']['first_change']} if (s.get('difference') or {}).get('first_change') else {})})
    nodes += [{'doc_id': r['id'], 'path': r['path'], 'role': r['state']} for r in reg.values() if not r.get('file')]
    same = defaultdict(list)
    for f, i in rid.items():
        same[by[f]['sha256']].append(i)
    twins = [{'doc_ids': sorted(v), 'sha256': h, 'note': L('两个编号登记了相同的内容，各自保留自己的路径', 'registered under different ids: each keeps its own path')} for h, v in same.items() if len(v) > 1]
    return {'documents': sorted(nodes, key=lambda x: str(x['doc_id'])), 'edges': edges or L('登记的文档之间没有版本关系', 'no version relation between registered documents'), **({'replaced_wrong_content': wrong} if wrong else {}),
            **({'identical_copies': copies} if copies else {}), **({'documents_with_the_same_content': twins} if twins else {}), **({'similar_files_order_not_known': loose} if loose else {}), 'full_record': 'versions.json'}


# ---------------------------------------------------------------------------- 4. index
def index_records(st):
    """one record per document in the case's own ids; wrong content set aside and the old index file are no documents, a missing document stays listed"""
    reg, by = st['registry'], {i['id']: i for i in st['items']}
    rows = {r['id']: r for r in (st.get('ingest') or {}).get('rows', [])}
    role = {n['doc_id']: n['role'] for n in doc_graph(st, by)['documents']}
    out = []
    for rid, f, state, r in [(r['id'], r.get('file'), r['state'], r) for r in reg.values()] + [(n, f, 'not_registered_provisional_id', {}) for f, n in (st.get('unregistered') or {}).items()]:
        tgt = rows.get(f, {}).get('target')
        ch, dec = by[f].get('chosen', {}) if f else {}, r.get('declared', {})
        val = lambda *ks: next((v for v in [(ch.get(k) or {}).get('value') for k in ks] + [dec.get(k) for k in ks] if v not in (None, '', [])), None)
        x = {'doc_id': rid, 'path': f'library/{tgt}' if tgt else None, 'sha256': rows[f].get('sha256_target') if tgt else None, 'status': state, 'title': val('title'), 'type': val('type', 'doc_type'),
             'author': val('author'), 'year': val('year'), 'access': val('access'), 'version': role.get(rid), 'taken_from': by[f]['path'] if f else None}
        names = [a['alias'] for a in st.get('alias_map') or [] if a.get('doc_id') == rid]
        if names:
            x['aliases'] = names
        if not tgt:
            x.update(registered_path=r.get('path'), recorded_sha256=r['hashes'][0]['hash'] if r.get('hashes') else None, evidence=r.get('evidence'))
        elif state not in ('ok', 'not_registered_provisional_id'):
            x['evidence'] = r.get('evidence')
        if state == 'not_registered_provisional_id':
            x['evidence'] = lang(st)('资料里有、但哪里都没有登记：编号是临时的', 'present in the materials, registered nowhere: the id is provisional')
        out.append({k: v for k, v in x.items() if v is not None or k in ('path', 'sha256')})
    return sorted(out, key=lambda x: str(x['doc_id']))


def problems_of(st):
    """what was wrong with the registered documents before the repair, and what was done about it"""
    zh = {'restored_content': ('文档路径上的内容不对', '换成与登记哈希一致的那份；原内容保留在 library/_quarantine'), 'restored_missing': ('文件丢失', '用与登记哈希一致的副本恢复'),
          'moved': ('文件不在登记的路径上', '按登记哈希找到，并放回登记的路径'), 'restored_by_name': ('文件丢失，且没有登记哈希', '用同名文件恢复：未确认'), 'candidate_not_confirmed': ('文件丢失', '同名文件的哈希不同：单独存放，没有当作该文档'),
          'changed_no_good_copy': ('内容与登记哈希不符', '原样保留：没有与登记哈希一致的副本'), 'unreadable': ('文件读不了', '没有交付'), 'missing': ('文件丢失', '没有找回：资料里没有副本')}
    L = lang(st)
    act = zh if st.get('lang') == 'zh' else {'restored_content': ('wrong content at the document path', 'replaced by the copy with the recorded hash; the wrong content is kept in library/_quarantine'),
           'restored_missing': ('file lost', 'restored from a copy with the recorded hash'), 'moved': ('file not at its listed path', 'found by its recorded hash and delivered at the listed path'),
           'restored_by_name': ('file lost, no recorded hash', 'restored from a file of the same name: not confirmed'), 'candidate_not_confirmed': ('file lost', 'a file of the same name has another hash: set apart, not used as the document'),
           'changed_no_good_copy': ('content differs from the recorded hash', 'kept as it is: no copy with the recorded hash exists'), 'unreadable': ('file cannot be read', 'not delivered'), 'missing': ('file lost', 'not recovered: no copy in the materials')}
    out = []
    for r in st['registry'].values():
        if r['state'] in act:
            out.append({'doc_id': r['id'], 'problem': act[r['state']][0], 'path': r['path'], 'handling': act[r['state']][1], 'open': r['state'] in ('restored_by_name', 'candidate_not_confirmed', 'changed_no_good_copy', 'unreadable', 'missing'), 'evidence': r['evidence']})
    for c in (st.get('index_rebuilt') or {}).get('changes') or []:
        if c['change'].startswith(('path corrected', 'added')) and not c['evidence'].startswith(('renamed by', '工单 ')):
            out.append({'doc_id': c['id'], 'problem': L('旧索引的路径不对', 'old index row points to a wrong path') if c['change'].startswith('path') else L('旧索引里没有这份文档', 'document missing from the old index'), 'path': c['old_path'] or c['new_path'], 'handling': L('路径已更正' if c['change'].startswith('path') else '已加入索引', c['change']), 'open': False, 'evidence': c['evidence']})
    return out


def sources_of(st):
    """per document: where its path, hash and every metadata value came from"""
    by, out = {i['id']: i for i in st['items']}, []
    for r in st['registry'].values():
        f = by.get(r.get('file')) or {}
        src = {}
        for k, v in (f.get('chosen') or {}).items():
            if k in ('title', 'author', 'year', 'type', 'access', 'date', 'version') and v.get('from'):
                src.setdefault(re.sub(r' column "[^"]*"$', '', str(v['from'])).replace(' · ', ' '), []).append(k)
        out.append({'doc_id': r['id'], 'path': r['path_at'], 'content': f.get('path'), 'sha256': (lang(st)('由文件计算', 'computed from the file') if f else lang(st)('没有文件', 'no file')) + (lang(st)(f'；登记值在 {r["hashes"][0]["at"]}', f'; recorded at {r["hashes"][0]["at"]}') if r['hashes'] else lang(st)('；案例没有登记', '; none recorded in the case')), 'metadata': {', '.join(v): k for k, v in src.items()} or None})
    return sorted(out, key=lambda x: str(x['doc_id']))


def rebuild_index(st, out, colname=str.lower):
    """the old index (same format and columns) with every row pointing to a delivered file and its real hash"""
    tabs = [t for t in st['tables'] if 'index' in t['roles'] and t.get('id')]
    by = {i['id']: i for i in st['items']}
    rows = {r['id']: r for r in st['ingest']['rows']}
    reg = st['registry']
    libp = lambda f: 'library/' + rows[f]['target'] if rows.get(f, {}).get('target') else None
    old = by[tabs[0]['id']] if tabs else None
    data, recs, put = None, [], None
    if old and old.get('type') == 'json':
        data = json.loads(Path(old['_abs']).read_text(encoding='utf-8-sig'))
        if isinstance(data, list):
            recs, put = data, lambda v: v
        else:
            k = next((k for k, v in data.items() if isinstance(v, list) and v and isinstance(v[0], dict) and path_of(v[0])), None)
            if k is None:
                return None
            recs, put = data[k], lambda v: {**data, k: v}
    elif old:
        recs = st.get('index_raw') or []
    cols = list(recs[0]) if recs else ['doc_id', 'path', 'sha256', 'title', 'type', 'year', 'author']
    pcol = next((c for c in cols if PATH_COL.match(c)), 'path')
    hcol = next((c for c in cols if HASH_COL.search(c)), None)
    icol = next((c for c in cols if ID_COL.match(c)), None)
    style = lambda f: libp(f) if not recs or str(recs[0].get(pcol, '')).startswith('library/') else rows[f]['target']
    hlen = next((len(str(x[hcol])) for x in recs if x.get(hcol)), 64) if hcol else 64
    dig = lambda f: by[f]['sha256'] if hlen not in (32, 40) else hashlib.new('md5' if hlen == 32 else 'sha1', Path(by[f]['_abs']).read_bytes()).hexdigest()
    new, changes, seen, gone = [], [], set(), []

    def change(i, what, a, b, ha, hb, ev):
        changes.append({'id': i, 'change': what, 'old_path': a, 'new_path': b, 'old_hash': ha, 'new_hash': hb, 'evidence': ev})
    for x in recs:
        rid = str(x[icol]) if icol and x.get(icol) not in (None, '') else None
        r = reg.get(rid) or next((r for r in reg.values() if any(norm_path(p['path']) == norm_path(x.get(pcol)) for p in r['paths'])), None)
        f = r.get('file') if r else None
        if not f or not libp(f) or (r or {}).get('quarantined'):
            if not (r or {}).get('quarantined'):
                gone.append({**x, 'status': 'missing', 'evidence': r['evidence'] if r else 'no file found'})
            change(rid or x.get(pcol), 'kept apart as missing (no file to point to)' if not (r or {}).get('quarantined') else 'removed from the index', x.get(pcol), None, x.get(hcol) if hcol else None, None, r['evidence'] if r else 'no file found')
            continue
        y = copy.deepcopy(x)
        y[pcol] = style(f)
        if hcol:
            y[hcol] = dig(f)
        what = []
        if norm_path(x.get(pcol)) != y[pcol]:
            what.append('path corrected')
        if hcol and str(x.get(hcol) or '').lower() != y[hcol]:
            what.append('hash added' if not x.get(hcol) else 'hash corrected' if r['state'] != 'changed_no_good_copy' else 'hash of the file in place listed, the recorded content was not found (open)')
        if r['state'].startswith('restored'):
            what.append('file restored')
        for op in st.get('ops') or []:
            for ap in op.get('applied') or []:
                if isinstance(ap, dict) and ap['doc_id'] == r['id'] and ap['field'] in y and y[ap['field']] != ap['after']:
                    y[ap['field']] = ap['after']
                    what.append(f'{ap["field"]} set')
        if what:
            ren = next((op['op_id'] for op in st.get('ops') or [] if op.get('new_path') and op.get('docs') == [r['id']]), None)
            change(r['id'], ', '.join(what), x.get(pcol), y[pcol], x.get(hcol) if hcol else None, y.get(hcol) if hcol else None, (lang(st)(f'工单 {ren} 改名；', f'renamed by work order {ren}; ') if ren else '') + r['evidence'] + (lang(st)('；新索引写的是文件的实际哈希', '; the new index lists the actual hash') if any(w.startswith('hash') for w in what) else ''))
        seen.add(f)
        new.append(y)
    add = [(r['id'], r['file']) for r in reg.values() if r.get('file') and r['file'] not in seen and libp(r['file']) and not r.get('quarantined')] + \
          [(n, f) for f, n in (st.get('unregistered') or {}).items() if f not in seen and libp(f)]
    for rid, f in add:
        ch = by[f].get('chosen', {})
        y = {}
        for c in cols:
            lc = c.lower()
            lc = colname(c) if colname(c) in ('title', 'author', 'year', 'type', 'date', 'project', 'access', 'version') else lc
            y[c] = rid if c == icol else style(f) if c == pcol else dig(f) if c == hcol else by[f].get('size') if lc in ('size', 'bytes', 'size_bytes') else (ch.get('category' if lc in ('type', 'doc_type', 'category') else lc) or {}).get('value')
        if recs and old:
            change(rid, 'added to the index', None, y[pcol], None, y.get(hcol) if hcol else None, lang(st)('案例里有登记，旧索引里没有', 'listed in the case, not in the old index') if rid in reg else lang(st)('资料里有、但没有任何登记：临时编号', 'present in the input, not registered anywhere: provisional id'))
        seen.add(f)
        new.append(y)
    name = rows[old['id']]['target'].replace('_admin/', '', 1) if old and rows.get(old['id'], {}).get('target') else 'index.csv'
    if old and old.get('type') not in ('json', 'csv', 'tsv'):
        name = str(Path(name).with_suffix('.csv'))
    p = Path(out) / 'library' / name
    if p.exists() and name not in st.get('generated_files', []):
        name = str(Path(name).with_name(Path(name).stem + '_rebuilt' + Path(name).suffix))
        p = Path(out) / 'library' / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if put:
        whole = put(new)
        if gone and isinstance(whole, dict):     # a lost document is no row of the index, and is not forgotten either
            whole['missing_entries'] = gone
        p.write_text(json.dumps(whole, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    else:
        with open(p, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction='ignore', delimiter='\t' if name.endswith('.tsv') else ',')
            w.writeheader()
            w.writerows(new)
    ok = 0
    for y in new:                                # read back: each row against the delivered file
        q = Path(out) / y[pcol] if str(y[pcol]).startswith('library/') else Path(out) / 'library' / y[pcol]
        n = len(str(y[hcol])) if hcol else 0
        ok += q.exists() and (not hcol or hashlib.new({32: 'md5', 40: 'sha1'}.get(n, 'sha256'), q.read_bytes()).hexdigest() == y[hcol])
    with open(Path(out) / 'index_changes.csv', 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=['id', 'change', 'old_path', 'new_path', 'old_hash', 'new_hash', 'evidence'])
        w.writeheader()
        w.writerows(changes)
    st['generated_files'] = [name]
    st['index_rebuilt'] = {'file': 'library/' + name, 'sha256': hx(hashlib.sha256(p.read_bytes()).hexdigest()), 'old_index': old['path'] if old else None, 'old_sha256': hx(old['sha256']) if old else None, 'columns': cols,
                           'check': {'rows': len(new), 'ok': ok, 'how': lang(st)('从新索引逐行重读，并与交付的文件比较', 'every row re-read from the new index and compared with the delivered file')},
                           **({'missing_entries': [str(x.get(icol) or x.get(pcol)) for x in gone]} if gone else {}),
                           'changes': [{**c, 'old_hash': hx(c['old_hash']), 'new_hash': hx(c['new_hash'])} for c in changes]}
    return st['index_rebuilt']


# ---------------------------------------------------------------------------- 5. recovery drill
def drill(st, out, limit=2):
    """delete a delivered file, run recovery.sh for it, compare the hash; restored documents first"""
    rows = [r for r in (st.get('ingest') or {}).get('rows', []) if r.get('action') in ('copied', 'already_present') and r.get('target')]
    first = {r.get('file') for r in (st.get('registry') or {}).values() if str(r.get('state', '')).startswith('restored')}
    rows.sort(key=lambda r: r['id'] not in first)
    res = []
    for r in rows[:limit]:
        p = Path(out) / 'library' / r['target']
        if not p.exists():
            continue
        keep = p.read_bytes()
        p.unlink()
        try:
            subprocess.run(['sh', str(Path(out) / 'recovery.sh'), 'restore', r['id']], check=True, capture_output=True, timeout=60)
            ok = p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == r['sha256_source']
            err = None
        except Exception as e:
            ok, err = False, str(e)[:160]
        if not ok:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(keep)
        res.append({'file': 'library/' + r['target'], 'test': f'deleted, then "sh recovery.sh restore {r["id"]}"', 'hash_after_restore_matches': ok, **({'error': err} if err else {})})
    return res
