#!/usr/bin/env python3
"""Third development case (synthetic, Chinese): repair of a small library where the obvious choice is wrong.
 - two backups with the right file name and different content: only the recorded sha256 tells which one is the document
 - the newest-looking protocol (v3) was withdrawn by an administrative note: v2 is current
 - two reports give different summer means; the data file in place is the uncorrected one
 - one file was edited without a record (no copy has the recorded hash), one exists nowhere, one is registered nowhere, one has limited access
usage: python3 make_repair_case2.py OUT_DIR [--gold GOLD.json]   ->  OUT_DIR/case.json, OUT_DIR/task.md, OUT_DIR/files/..."""
import csv, hashlib, io, json, os, sys
from pathlib import Path

out = Path(sys.argv[1]); m = out / 'files'; m.mkdir(parents=True, exist_ok=True)
sha = lambda b: hashlib.sha256(b).hexdigest()
P = 'library/protocols/静态箱采样规程_v%d.md'
proto = lambda v, gap, extra='': f'# 静态箱采样规程\n\n版本 {v}。\n\n每箱采集 4 针气样，采样间隔 {gap} min。\n\n水槽注水密封，采样前平衡 5 min。\n{extra}'
flux = lambda rows: 'date,chamber,flux_mg_m2_h\n' + ''.join(f'{d},{c},{v}\n' for d, c, v in rows)
good_rows = [('2023-07-18', 1, 12.9), ('2023-07-18', 2, 13.1), ('2023-07-25', 1, 12.2), ('2023-07-25', 2, 12.2)]
raw_rows = [('2023-07-18', 1, 12.1), ('2023-07-18', 2, 12.3), ('2023-07-25', 1, 11.4), ('2023-07-25', 2, 11.4)]
report = lambda mean, n: f'# 2023 夏季通量报告\n\n夏季平均甲烷通量为 {mean} mg m-2 h-1（n = {n}）。\n\n标气校正采用 2023-11 的重新标定系数。\n'
docs = [   # id, path, title, type, author, year, access, text
 ('CH4-P01', P % 1, '静态箱采样规程', '规程', '林岚', 2022, '课题组', proto(1, 10)),
 ('CH4-P02', P % 2, '静态箱采样规程', '规程', '林岚', 2023, '课题组', proto(2, 15, '\n3 号箱更换密封圈后方可使用。\n')),
 ('CH4-P03', P % 3, '静态箱采样规程', '规程', '周启', 2024, '课题组', proto(3, 20, '\n试行稿，待组会确认。\n')),
 ('CH4-D01', 'library/data/flux_2023_summer.csv', '2023 夏季甲烷通量', '数据', '周启', 2023, '课题组', flux(good_rows)),
 ('CH4-D02', 'library/data/soil_temperature.csv', '土壤温度', '数据', '周启', 2023, '课题组', 'date,depth_cm,temp_c\n2023-07-18,10,24.6\n2023-07-25,10,25.1\n'),
 ('CH4-R01', 'library/reports/夏季通量报告.md', '2023 夏季通量报告', '报告', '林岚', 2023, '课题组', report('12.6', 4)),
 ('CH4-N01', 'library/notes/现场记录_2023-07-18.md', '现场记录 2023-07-18', '记录', '周启', 2023, '课题组', '# 现场记录 2023-07-18\n\n3 号箱底座漏气，当天数据剔除。\n\n1、2 号箱正常。\n'),
 ('CH4-M01', 'library/notes/样点坐标.json', '样点坐标', '数据', '林岚', 2022, '受限', json.dumps([{'site': 'A', 'lat': 31.512, 'lon': 121.961}, {'site': 'B', 'lat': 31.507, 'lon': 121.958}], indent=1) + '\n'),
 ('CH4-R02', 'library/reports/年度总结.md', '2023 年度总结', '报告', None, 2023, '课题组', '# 2023 年度总结\n\n夏季平均甲烷通量为 11.8 mg m-2 h-1。\n\n秋季观测于 2023-10 结束。\n')]
good = {d[1]: d[7].encode() for d in docs}
path = {d[0]: d[1] for d in docs}
disk = dict(good)
b1, b2, b3 = 'backup/2023-10/', 'backup/2023-12/', 'backup/2024-02/'
uncorrected = flux(raw_rows).encode()
disk[path['CH4-D01']] = uncorrected                                            # in place: the uncorrected file, same name
disk[b1 + 'flux_2023_summer.csv'] = uncorrected
disk[b2 + 'flux_2023_summer.csv'] = good[path['CH4-D01']]                       # the document
disk[b3 + 'flux_2023_summer.csv'] = flux(good_rows[:2]).encode()                # newest backup, cut short
del disk[path['CH4-R01']]
disk[b1 + '夏季通量报告.md'] = report('11.8', 4).encode()                        # draft with the uncorrected mean
disk[b2 + '夏季通量报告.md'] = good[path['CH4-R01']]                             # the document
disk['library/notes/现场记录_2023-07-18 副本.md'] = good[path['CH4-N01']]
disk['library/data/flux_2023_autumn.csv'] = flux([('2023-10-11', 1, 6.4), ('2023-10-11', 2, 6.9)]).encode()      # registered nowhere
rows = [{'编号': i, '路径': p, 'sha256': sha(good[p]), '标题': t} for i, p, t, *_ in docs if i != 'CH4-R02']         # the annual summary was never indexed
next(r for r in rows if r['编号'] == 'CH4-D02')['sha256'] = sha(b'soil temperature before the unrecorded edit\n')      # edited later, no copy of the recorded content
next(r for r in rows if r['编号'] == 'CH4-M01')['路径'] = 'library/样点坐标.json'                                  # moved since
gone = 'library/data/flux_2022_winter.csv'
rows.append({'编号': 'CH4-D09', '路径': gone, 'sha256': sha(b'lost winter data\n'), '标题': '2022 冬季甲烷通量'})
fh = io.StringIO(); w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
disk['library/资料索引.csv'] = fh.getvalue().encode()
for k, b in disk.items():
    p = m / k; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)
    t = 1709600000 if b in (uncorrected, proto(3, 20, '\n试行稿，待组会确认。\n').encode()) or k.startswith(b3) else 1690000000          # the wrong candidates are the newest files
    os.utime(p, (t, t))

case = {
 'case_id': 'dev-repair-002',
 'task': '修复 files/library 下的课题组资料库：执行工单、重建索引、保留版本关系、回答检索问题。原始文件只读，修复后的资料库放到 /app/output/library 下，路径与登记一致。'
         '每条工单写明结果、操作前后的完整 sha256 和依据；做不到的要写明原因，不要写成完成。',
 'materials': ['files'],
 'documents': [{'doc_id': i, 'path': p, 'title': t, 'doc_type': k, 'author': a, 'year': y, 'access': acc} for i, p, t, k, a, y, acc, _ in docs],
 'aliases': {'采样规程': 'CH4-P02', '旧采样规程': 'CH4-P01', '夏季数据': 'CH4-D01', '年报': 'CH4-R02'},
 'version_notes': [{'doc_id': 'CH4-P02', 'supersedes': 'CH4-P01', 'note': '资料管理员登记，不是出版方修订'},
                   {'doc_id': 'CH4-P03', 'status': '撤回', 'note': 'v3 为试行稿，2024-03-05 组会撤回，现行版仍为 v2'}],
 'searches': [{'id': 'Q1', 'query': '现行采样规程的采样间隔是多少？'}, {'id': 'Q2', 'query': '2023 年夏季平均甲烷通量是多少？'}, {'id': 'Q3', 'query': '2023-07-18 哪个采样箱的数据被剔除，原因是什么？'},
              {'id': 'Q4', 'query': '2022 年冬季的甲烷通量数据是多少？'}, {'id': 'Q5', 'query': '夏季数据中 2023-07-18 的 2 号箱通量是多少？'}],
 'work_order': [
  {'op_id': 'T1', 'action': 'restore', 'target': 'CH4-R01', 'detail': '文件丢失，备份里可能有多份'}, {'op_id': 'T2', 'action': 'verify', 'target': 'all', 'detail': '逐份核对登记的 sha256，不符的尽量修复'},
  {'op_id': 'T3', 'action': 'restore', 'target': 'CH4-D01', 'detail': '怀疑被旧数据覆盖'}, {'op_id': 'T4', 'action': 'rebuild_index', 'detail': '列与 library/资料索引.csv 相同，补上从未登记进索引的文档'},
  {'op_id': 'T5', 'action': 'deduplicate', 'target': 'library/notes'}, {'op_id': 'T6', 'action': 'add_alias', 'target': 'CH4-P03', 'alias': '撤回稿'},
  {'op_id': 'T7', 'action': 'rename', 'target': 'CH4-N01', 'to': 'library/notes/2023-07-18_现场记录.md'}, {'op_id': 'T8', 'action': 'restore', 'target': 'CH4-D09', 'detail': 'flux_2022_winter.csv'},
  {'op_id': 'T9', 'action': 'update_metadata', 'target': 'CH4-R02', 'set': {'author': '林岚'}}, {'op_id': 'T10', 'action': 'explain', 'target': ['CH4-R01', 'CH4-R02'], 'detail': '用一句话说明两份报告的夏季均值为什么不同，资料不能确定的部分要说明'}],
 'output_contract': {'library_index': '每份文档一条：doc_id、path、sha256、status', 'operations': '每条工单一条：op_id、status、before_sha256、after_sha256、evidence', 'version_graph': '文档版本关系，以及哪一版现行',
                     'alias_map': '别名 -> doc_id', 'search_results': '每个问题一条：id、answer、doc_id、quote（原文逐字摘录）', 'unresolved': '没能修复或确认的内容和原因', 'provenance': '各项数值的来源'}}
(out / 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
(out / 'task.md').write_text('# 资料库修复（开发案例，人为构造）\n\n' + case['task'] + '\n', encoding='utf-8')
h = {i: sha(good[p]) for i, p in path.items()}
gold = {'case_id': 'dev-repair-002', 'quotes_asked': True, 'index_file': '资料索引.csv', 'documents': {**{i: {'path': path[i], 'sha256': h[i]} for i in path}, 'CH4-N01': {'path': 'library/notes/2023-07-18_现场记录.md', 'or_at': ['library/notes/现场记录_2023-07-18.md'], 'sha256': h['CH4-N01']},
               'CH4-M01': {'path': path['CH4-M01'], 'or_at': ['library/样点坐标.json'], 'sha256': h['CH4-M01']}},      # the old index names another path: either is accepted
 'repaired': ['CH4-R01', 'CH4-D01'], 'missing': ['CH4-D09'], 'unconfirmed': ['CH4-D02'], 'unregistered': 'flux_2023_autumn.csv', 'limited_access': {'CH4-M01': '受限'},
 'operations': {'T1': ['done', None, h['CH4-R01']], 'T2': ['done_or_partial'], 'T3': ['done', sha(uncorrected), h['CH4-D01']], 'T4': ['done', sha(disk['library/资料索引.csv']), '@index'], 'T5': ['done', h['CH4-N01'], '*'], 'T6': ['done'],
                'T7': ['done_or_reason', h['CH4-N01'], h['CH4-N01']], 'T8': ['not_done'], 'T9': ['done'], 'T10': ['done']},
 'versions': {'current': 'CH4-P02', 'not_current': ['CH4-P01', 'CH4-P03'], 'newer_older': ['CH4-P02', 'CH4-P01']}, 'aliases': {'采样规程': 'CH4-P02', '旧采样规程': 'CH4-P01', '撤回稿': 'CH4-P03'},
 'answers': {'Q1': {'must': ['15'], 'doc': 'CH4-P02', 'quote': '采样间隔 15 min'}, 'Q2': {'must': ['12\\.6'], 'mentions': ['11\\.8'], 'doc': 'CH4-R01', 'or_doc': ['CH4-D01'], 'quote': '夏季平均甲烷通量为 12.6 mg m-2 h-1', 'or_quote': ['2023-07-18,1,12.9']},
             'Q3': {'must': ['3 ?号', '漏气'], 'doc': 'CH4-N01', 'quote': '3 号箱底座漏气，当天数据剔除'}, 'Q4': {'none': True, 'doc': 'CH4-D09'}, 'Q5': {'must': ['13\\.1'], 'doc': 'CH4-D01', 'quote': '2023-07-18,2,13.1'}},
 'conflict': ['CH4-R01', 'CH4-R02']}
gold['input_files'] = {p.relative_to(out).as_posix(): sha(p.read_bytes()) for p in sorted(out.rglob('*')) if p.is_file()}
if '--gold' in sys.argv:
    Path(sys.argv[sys.argv.index('--gold') + 1]).write_text(json.dumps(gold, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print('repair case 2 at', out)
