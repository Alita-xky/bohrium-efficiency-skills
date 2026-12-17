#!/usr/bin/env python3
"""Repair case made of real files: 13 documents of the public repository Alita-xky/bohrium-efficiency-skills at fixed commits (three real versions
of a README, a measurement log, a method text, CSV, JSON). The content and the older versions are real; the damage is simulated:
one document lost with two backups of the same name (the newer one is the previous version), one overwritten by its previous version, one
changed without a good copy, one moved, one lost for good, two ids with identical content and one file left, a JSON file full of ids and paths.
usage: python3 make_real_case.py REPO OUT_DIR [--gold GOLD.json]   (REPO: a clone of the repository)"""
import csv, hashlib, io, json, os, subprocess, sys
from pathlib import Path

repo, out = sys.argv[1], Path(sys.argv[2])
m = out / 'files'; m.mkdir(parents=True, exist_ok=True)
sha = lambda b: hashlib.sha256(b).hexdigest()
show = lambda c, p: subprocess.run(['git', '-C', repo, 'show', f'{c}:{p}'], capture_output=True, check=True).stdout
A, B, C = '7a93398', 'e82dd2a', '06bfcbb'
RF, GAIN, CITE = 'research-file-library/README.md', 'kb-qa/references/measured_gain.md', 'citation-tracking/README.md'
EX = 'citation-tracking/examples/minimal/example_output/'
docs = [  # id, path, title, type, content
 ('RL-01', 'library/docs/ingest_readme_r1.md', '资料入库 Skill 说明', '说明', show(A, RF)),
 ('RL-02', 'library/docs/ingest_readme_r2.md', '资料入库 Skill 说明', '说明', show(B, RF)),
 ('RL-03', 'library/docs/ingest_readme_r3.md', '资料入库 Skill 说明', '说明', show(C, RF)),
 ('RL-04', 'library/docs/kbqa_readme.md', '知识库问答 Skill 说明', '说明', show(C, 'kb-qa/README.md')),
 ('RL-05', 'library/notes/kbqa_gain.md', '知识库问答对照记录', '记录', show(C, GAIN)),
 ('RL-06', 'library/notes/kbqa_method.md', '知识库问答方法', '方法', show(C, 'kb-qa/references/method.md')),
 ('RL-07', 'library/docs/citation_readme.md', '引文追踪 Skill 说明', '说明', show('571a13d', CITE)),
 ('RL-08', 'library/data/citation_edges.csv', '引用关系表', '数据', show(C, EX + 'edges.csv')),
 ('RL-09', 'library/data/aba_timecourse.csv', '根部 ABA 时间序列', '数据', show(C, 'apparatus-technical-route/examples/minimal/aba_timecourse.csv')),
 ('RL-10', 'library/data/citation_result.json', '引文追踪示例结果', '数据', show(C, EX + 'result.json')),
 ('RL-11', 'library/docs/literature_readme.md', '文献检索 Skill 说明', '说明', show(C, 'literature-search/README.md')),
 ('RL-12', 'library/templates/route_panels.json', '路线图面板模板', '模板', show(C, 'apparatus-technical-route/templates/spec_template_ga.json')),
 ('RL-13', 'library/templates/mechanism_panels.json', '机制图面板模板', '模板', show(C, 'apparatus-technical-route/templates/spec_template_ga.json'))]
path, good = {d[0]: d[1] for d in docs}, {d[0]: d[4] for d in docs}
disk = {path[i]: good[i] for i in path}
for i in ('RL-03', 'RL-11', 'RL-13'):
    del disk[path[i]]
disk['backup/2026-12-16/ingest_readme_r3.md'] = good['RL-03']
disk['backup/2026-12-17/ingest_readme_r3.md'] = good['RL-02']                      # newest backup, previous version
disk[path['RL-05']] = disk['backup/2026-12-17/kbqa_gain.md'] = show(B, GAIN)         # overwritten by the previous version
disk['backup/2026-12-12/kbqa_gain.md'] = show(A, GAIN)
disk['backup/2026-12-16/kbqa_gain.md'] = good['RL-05']
disk[path['RL-07']] = show('17571fb', CITE)                                        # the recorded version is in no folder
disk['library/unsorted/aba_timecourse.csv'] = disk.pop(path['RL-09'])
rows = [{'doc_id': i, 'path': p, 'sha256': sha(b), 'title': t} for i, p, t, _, b in docs]
fh = io.StringIO(); w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
disk['library/index.csv'] = fh.getvalue().encode()
for k, b in disk.items():
    p = m / k; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
    t = 1797400000 if '2026-12-17' in k else 1797300000
    os.utime(p, (t, t))
case = {
 'case_id': 'dev-real-003',
 'task': '修复 files/library 下的资料库：执行工单、重建索引、保留版本关系、回答检索问题。原始文件只读，修复后的资料库放到 /app/output/library 下；文档放回登记的路径，工单要求改名的按工单。'
         '每条工单写明结果、操作前后的完整 sha256 和依据；做不到的要写明原因，不要写成完成。',
 'materials': ['files'],
 'documents': [{'doc_id': i, 'path': p, 'title': t, 'doc_type': k} for i, p, t, k, _ in docs],
 'aliases': {'入库说明': 'RL-03', '旧入库说明': 'RL-01', '对照记录': 'RL-05'},
 'version_notes': [{'doc_id': 'RL-02', 'supersedes': 'RL-01', 'note': '按提交先后登记'}, {'doc_id': 'RL-03', 'supersedes': 'RL-02', 'note': '按提交先后登记，现行版'}],
 'searches': [{'id': 'Q1', 'query': '现行的入库说明里，test_repair.py 有多少项测试？'}, {'id': 'Q2', 'query': '对照记录里，1.5.1 修掉的 PDF 读取错误让开发案例丢掉了哪个当前版本的数值？'},
              {'id': 'Q3', 'query': '干旱处理第 14 天，根部 ABA 是多少？'}, {'id': 'Q4', 'query': '文献检索 Skill 说明里写了多少项测试？'}, {'id': 'Q5', 'query': '引文追踪 Skill 说明里，test_cite.py 有多少项测试？'}],
 'work_order': [
  {'op_id': 'T1', 'action': 'restore', 'target': 'RL-03', 'detail': '文件丢失，备份里有两份'}, {'op_id': 'T2', 'action': 'verify', 'target': 'all', 'detail': '逐份核对登记的 sha256，不符的尽量修复'},
  {'op_id': 'T3', 'action': 'restore', 'target': 'RL-05', 'detail': '怀疑被旧版覆盖'}, {'op_id': 'T4', 'action': 'rebuild_index', 'detail': '列与 library/index.csv 相同'},
  {'op_id': 'T5', 'action': 'restore', 'target': 'RL-11'}, {'op_id': 'T6', 'action': 'add_alias', 'target': 'RL-06', 'alias': '方法说明'},
  {'op_id': 'T7', 'action': 'rename', 'target': 'RL-06', 'to': 'library/notes/qa_method.md'},
  {'op_id': 'T8', 'action': 'explain', 'target': ['RL-01', 'RL-03'], 'detail': '用一句话说明两版说明里 test_rfl.py 的测试项数各是多少、变化的依据在哪里'}],
 'output_contract': {'library_index': '每份文档一条：doc_id、path、sha256、status', 'operations': '每条工单一条：op_id、status、before_sha256、after_sha256、evidence', 'version_graph': '文档版本关系，以及哪一版现行',
                     'alias_map': '别名 -> doc_id', 'search_results': '每个问题一条：id、answer、doc_id、quote（原文逐字摘录）', 'unresolved': '没能修复或确认的内容和原因', 'provenance': '各项数值的来源'}}
(out / 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
(out / 'task.md').write_text('# 资料库修复（真实文件，损坏方式为模拟）\n\n' + case['task'] + '\n', encoding='utf-8')
h = {i: sha(b) for i, b in good.items()}
gold = {'case_id': 'dev-real-003', 'quotes_asked': True, 'index_file': 'index.csv',
 'documents': {**{i: {'path': path[i], 'sha256': h[i]} for i in path if i != 'RL-11'}, 'RL-06': {'path': 'library/notes/qa_method.md', 'sha256': h['RL-06']}},
 'repaired': ['RL-03', 'RL-05', 'RL-09', 'RL-13'], 'missing': ['RL-11'], 'unconfirmed': ['RL-07'], 'unregistered': None, 'limited_access': {},
 'operations': {'T1': ['done', None, h['RL-03']], 'T2': ['done_or_partial'], 'T3': ['done', sha(show(B, GAIN)), h['RL-05']], 'T4': ['done', sha(disk['library/index.csv']), '@index'], 'T5': ['not_done'], 'T6': ['done'],
                'T7': ['done', h['RL-06'], h['RL-06']], 'T8': ['done']},
 'versions': {'current': 'RL-03', 'not_current': ['RL-01', 'RL-02'], 'newer_older': ['RL-03', 'RL-02']}, 'aliases': {'入库说明': 'RL-03', '旧入库说明': 'RL-01', '对照记录': 'RL-05', '方法说明': 'RL-06'},
 'answers': {'Q1': {'must': ['15'], 'doc': 'RL-03', 'quote': '15 项测试'}, 'Q2': {'must': ['36'], 'doc': 'RL-05', 'quote': '36 h (corrected time axis)', 'or_quote': ['lost and the superseded 48 h was ranked first']},
             'Q3': {'must': ['41'], 'doc': 'RL-09', 'quote': '14,Drought,41'}, 'Q4': {'none': True, 'doc': 'RL-11'}, 'Q5': {'must': ['21'], 'doc': 'RL-07', 'quote': '21 项测试'}}, 'conflict': None}
gold['input_files'] = {p.relative_to(out).as_posix(): sha(p.read_bytes()) for p in sorted(out.rglob('*')) if p.is_file()}
if '--gold' in sys.argv:
    Path(sys.argv[sys.argv.index('--gold') + 1]).write_text(json.dumps(gold, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print('real-file case at', out)
