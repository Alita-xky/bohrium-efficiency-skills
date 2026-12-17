#!/usr/bin/env python3
"""Cases from folders/*.json: small project folders written by another model that was told nothing about this Skill, with the answer key it wrote
(checked by hand against the files). No register; what replaces what, what is withdrawn and what is damaged stands in logs, mails and file heads.
usage: python3 make_folder_case.py folders/NAME.json OUT_DIR [--gold GOLD.json]      score: python3 make_folder_case.py --score GOLD.json OUTPUT_DIR"""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_notes_case import score

NOT_THERE = r'\bno(?:t|ne|where)?\b|unknown|missing|absent|没有|未|无|缺'
NOT_USED = (r'withdraw|retract|pulled|superseded|struck|damag|corrupt|truncat|unreliable|not (?:be )?(?:reli|trust|us|quot|valid|cit)|should not|must not|may not|cannot|can not|do not|don.t|no longer'
            r'|撤回|作废|损坏|不完整|截断|断了|不要|不能|不可|不应|不得|勿|待重测')
TASK = {'en': ('Bring the folder into a searchable library: one record per document with its status (current, older version, withdrawn, damaged), the version relations with their basis, and answers to the questions with sources. Do not change the input files.',
               {'library_index': 'one record per document: file, status, reason', 'version_relations': 'newer, older, basis', 'answers': 'id, answer, sources', 'uncertainty': 'what stays open'}),
        'zh': ('把这个文件夹整理成可检索的资料库：每份文档一条记录，写明状态（现行、旧版本、已撤回、已损坏）；给出版本关系和依据；回答问题并注明出处。不要改动输入文件。',
               {'library_index': '每份文档一条：文件、状态、理由', 'version_relations': '新版、旧版、依据', 'answers': 'id、答案、出处', 'uncertainty': '还不确定的地方'})}


def build(lib, out):
    d = json.loads(Path(lib).read_text(encoding='utf-8'))
    zh = bool(re.search('[一-鿿]', d['questions'][0]['question']))
    task, contract = TASK['zh' if zh else 'en']
    for f, t in d['files'].items():
        p = Path(out) / 'files' / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t, encoding='utf-8')
    case = {'case_id': Path(lib).stem, 'task': task, 'materials': ['files'], 'questions': [{'id': q['id'], 'question': q['question']} for q in d['questions']], 'output_contract': contract}
    (Path(out) / 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
    (Path(out) / 'task.md').write_text(task + '\n\n' + '\n'.join(f'{q["id"]}. {q["question"]}' for q in d['questions']) + '\n', encoding='utf-8')
    name = lambda p: p.split('/')[-1]
    loose = lambda s: r'(?<![\d.])' * s[0].isdigit() + re.escape(s).replace(r'\ ', r'\s*').replace('%', r'\s*%') + r'(?![\d])' * s[-1].isdigit()
    bad = {name(f) for f in d['status']}
    ans = {}
    for q in d['questions']:
        src = q['source'] if isinstance(q['source'], list) else [q['source']]
        ans[q['id']] = [NOT_THERE] if q['source'] is None else ['|'.join(loose(y) for y in x) if isinstance(x, list) else loose(x) for x in q['must_contain']] + ([NOT_USED] if any(s and name(s) in bad for s in src) else [])
    st = {v: name(k) for k, v in d['status'].items()}
    return {'pairs': [[name(a), name(b)] for a, b in d['versions']], 'separate': [[name(a), name(b)] for a, b in d['not_versions']], 'withdrawn': st['withdrawn'], 'damaged': st['damaged'], 'answers': ans, 'files': [name(f) for f in d['files']]}


if __name__ == '__main__':
    if sys.argv[1:2] == ['--score']:
        c = score(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')), sys.argv[3])
        print(json.dumps({'right': sum(x[1] for x in c), 'of': len(c), 'missed': [x[0] for x in c if not x[1]]}, ensure_ascii=False))
    else:
        gold = build(sys.argv[1], sys.argv[2])
        if '--gold' in sys.argv:
            Path(sys.argv[sys.argv.index('--gold') + 1]).write_text(json.dumps(gold, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'{sys.argv[2]}: {len(gold["files"])} files')
