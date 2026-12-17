#!/usr/bin/env python3
"""Second development case: repair of a small existing library (synthetic, written by this script).
Nine documents; aliases, metadata, administrative version notes, searches and a work order are given INSIDE case.json,
the library index is stale, one document is lost (a good backup exists), one is overwritten by a wrong file.
usage: python3 make_repair_case.py OUT_DIR [--gold GOLD.json]   ->  OUT_DIR/case.json, OUT_DIR/task.md, OUT_DIR/files/..."""
import hashlib, json, sys
from pathlib import Path

out = Path(sys.argv[1]); m = out / 'files'; m.mkdir(parents=True, exist_ok=True)
sha = lambda b: hashlib.sha256(b).hexdigest()
T = {
 'library/protocols/coating_protocol_v1.md': '# Spin coating protocol\n\nVersion 1. Spin at 3000 rpm for 30 s.\n\nAnneal at 100 C for 10 min.\n',
 'library/protocols/coating_protocol_v2.md': '# Spin coating protocol\n\nVersion 2. Spin at 4000 rpm for 30 s.\n\nAnneal at 100 C for 10 min.\n\nAdd the antisolvent after 12 s.\n',
 'library/data/uvvis_batch3.csv': 'wavelength_nm,absorbance\n400,1.92\n500,1.41\n600,0.88\n750,0.31\n',
 'library/data/iv_curves_batch3.csv': 'voltage_V,current_mA_cm2\n0.0,22.1\n0.5,21.8\n1.0,12.4\n1.1,0.2\n',
 'library/notes/meeting_2024-03-08.md': '# Group meeting 2024-03-08\n\nDecision: batch 3 is the reference batch for the paper.\n\nOpen point: humidity sensor drift is not explained.\n',
 'library/reports/humidity_report.md': '# Humidity chamber report\n\nThe chamber held 85 %RH within 2 %RH for 96 h.\n\nSensor S2 drifted by 1.5 %RH.\n',
 'library/reports/batch3_summary.md': '# Batch 3 summary\n\nChampion cell efficiency 19.4 %.\n\nMedian efficiency 18.1 % (n = 24).\n',
 'library/protocols/encapsulation_sop.md': '# Encapsulation SOP\n\nUse UV epoxy, cure 3 min at 365 nm.\n\nStore the cells in nitrogen before sealing.\n',
 'library/data/sample_register.json': json.dumps([{'sample': 'B3-01', 'substrate': 'ITO', 'thickness_nm': 510}, {'sample': 'B3-02', 'substrate': 'FTO', 'thickness_nm': 495}], indent=1) + '\n',
}
good = {k: v.encode() for k, v in T.items()}
disk = dict(good)
lost = 'library/protocols/encapsulation_sop.md'; del disk[lost]
disk['backup/2024-02/encapsulation_sop.md'] = good[lost]                       # the only good copy of the lost file
wrong = 'library/reports/humidity_report.md'
disk[wrong] = b'# Humidity chamber report\n\n(placeholder, see the old drive)\n'  # overwritten by a stub
disk['backup/2024-02/humidity_report (1).md'] = good[wrong]
disk['library/data/uvvis_batch3 copy.csv'] = good['library/data/uvvis_batch3.csv']
index = {'library': 'lab library', 'entries': [
 {'id': f'DOC-{i:02d}', 'path': p, 'sha256': sha(good[p])} for i, p in enumerate(T, 1)]}
index['entries'][2]['path'] = 'library/uvvis_batch3.csv'                       # moved since the index was written
index['entries'].append({'id': 'DOC-99', 'path': 'library/data/eqe_batch2.csv', 'sha256': sha(b'gone')})   # gone for good
index['entries'] = [e for e in index['entries'] if e['id'] != 'DOC-07']        # never indexed
disk['library/index.json'] = (json.dumps(index, indent=1) + '\n').encode()
for k, b in disk.items():
    p = m / k; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b)

meta = {1: ('Spin coating protocol', 'protocol', 'Chen Yu', 2023), 2: ('Spin coating protocol', 'protocol', 'Chen Yu', 2024), 3: ('UV-vis spectra, batch 3', 'data', 'Wu Lan', 2024),
        4: ('I-V curves, batch 3', 'data', 'Wu Lan', 2024), 5: ('Group meeting 2024-03-08', 'note', 'Chen Yu', 2024), 6: ('Humidity chamber report', 'report', 'He Jun', 2024),
        7: ('Batch 3 summary', 'report', 'Wu Lan', 2024), 8: ('Encapsulation SOP', 'protocol', 'He Jun', 2024), 9: ('Sample register', 'data', None, 2024)}
docs = [{'doc_id': f'DOC-{i:02d}', 'path': p, 'title': meta[i][0], 'doc_type': meta[i][1], 'author': meta[i][2], 'year': meta[i][3],
         'access': 'restricted' if i == 9 else 'group'} for i, p in enumerate(T, 1)]
case = {
 'case_id': 'dev-repair-001',
 'task': 'Repair the lab library under files/library: carry out the work order, rebuild the index, keep version relations, answer the searches. '
         'Original files are read-only: put the repaired library under /app/output. Every operation needs its outcome and hashes before/after; say what could not be done.',
 'materials': ['files'],
 'documents': docs,
 'aliases': {'coating SOP': 'DOC-02', 'old coating SOP': 'DOC-01', 'RH report': 'DOC-06', 'champion table': 'DOC-07'},
 'version_notes': [{'doc_id': 'DOC-02', 'supersedes': 'DOC-01', 'date': '2024-01-15', 'note': 'administrative note by the lab manager; not a publisher revision'}],
 'searches': [{'id': 'S1', 'query': 'spin speed in the current coating SOP'}, {'id': 'S2', 'query': 'champion efficiency of batch 3'},
              {'id': 'S3', 'query': 'Which document explains the humidity sensor drift?'}, {'id': 'S4', 'query': 'EQE spectrum of batch 2'}],
 'work_order': [
  {'op_id': 'W1', 'action': 'restore', 'target': 'DOC-08', 'detail': 'file lost from the library; a backup may exist'},
  {'op_id': 'W2', 'action': 'verify', 'target': 'all', 'detail': 'compare every indexed file with its recorded sha256 and repair mismatches'},
  {'op_id': 'W3', 'action': 'rebuild_index', 'detail': 'same columns as library/index.json; add documents that were never indexed'},
  {'op_id': 'W4', 'action': 'deduplicate', 'target': 'library/data'},
  {'op_id': 'W5', 'action': 'rename', 'target': 'DOC-05', 'to': 'library/notes/2024-03-08_group_meeting.md'},
  {'op_id': 'W6', 'action': 'restore', 'target': 'DOC-99', 'detail': 'eqe_batch2.csv'},
  {'op_id': 'W7', 'action': 'update_metadata', 'target': 'DOC-09', 'set': {'author': 'Wu Lan'}},
  {'op_id': 'W8', 'action': 'translate', 'target': 'DOC-06', 'detail': 'one-line Chinese summary of the report'}],
 'output_contract': {'library_index': 'repaired index, one record per document', 'operations': 'one record per work-order item with status, before/after hash and evidence',
                     'version_graph': 'document versions and which is current', 'alias_map': 'alias -> document', 'search_results': 'answer, document and evidence per search',
                     'unresolved': 'what could not be repaired and why', 'provenance': 'where every value came from'}}
(out / 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding='utf-8')
(out / 'task.md').write_text('# Library repair (development case, synthetic)\n\n' + case['task'] + '\n', encoding='utf-8')
P = list(T); h = {f'DOC-{i:02d}': sha(good[p]) for i, p in enumerate(P, 1)}
gold = {'case_id': 'dev-repair-001', 'quotes_asked': False, 'index_file': 'index.json', 'documents': {**{f'DOC-{i:02d}': {'path': p, 'sha256': sha(good[p])} for i, p in enumerate(P, 1)}, 'DOC-05': {'path': 'library/notes/2024-03-08_group_meeting.md', 'sha256': h['DOC-05']}},
 'repaired': ['DOC-08', 'DOC-06'], 'missing': ['DOC-99'], 'unconfirmed': [], 'unregistered': None, 'limited_access': {'DOC-09': 'restricted'},
 'operations': {'W1': ['done', None, h['DOC-08']], 'W2': ['done_or_partial'], 'W3': ['done', sha(disk['library/index.json']), '@index'], 'W4': ['done', h['DOC-03'], '*'], 'W5': ['done', h['DOC-05'], h['DOC-05']], 'W6': ['not_done'], 'W7': ['done'], 'W8': ['done']},
 'versions': {'current': 'DOC-02', 'not_current': ['DOC-01'], 'newer_older': ['DOC-02', 'DOC-01']}, 'aliases': {'coating SOP': 'DOC-02', 'old coating SOP': 'DOC-01', 'RH report': 'DOC-06'},
 'answers': {'S1': {'must': ['4000'], 'doc': 'DOC-02', 'quote': 'Spin at 4000 rpm for 30 s'}, 'S2': {'must': ['19\\.4'], 'doc': 'DOC-07', 'quote': 'Champion cell efficiency 19.4 %'},
             'S3': {'must': ['(?i)no|not|none|没有|未'], 'doc': 'DOC-05', 'quote': 'humidity sensor drift is not explained'}, 'S4': {'none': True, 'doc': 'DOC-99'}}, 'conflict': None}
gold['input_files'] = {p.relative_to(out).as_posix(): sha(p.read_bytes()) for p in sorted(out.rglob('*')) if p.is_file()}
if '--gold' in sys.argv:
    Path(sys.argv[sys.argv.index('--gold') + 1]).write_text(json.dumps(gold, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print('repair case at', out)
