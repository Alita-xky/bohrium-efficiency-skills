"""repair.py tests on the repair case (benchmark/make_repair_case.py) and on other shapes of the same case.
Run: python3 -m unittest scripts/test_repair.py"""
import contextlib
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repair  # noqa: E402
import rfl  # noqa: E402

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build(change=None):
    d = Path(tempfile.mkdtemp(prefix='rfl-repair-'))
    subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_repair_case.py'), str(d / 'in')], check=True, capture_output=True)
    if change:
        c = json.loads((d / 'in' / 'case.json').read_text())
        (d / 'in' / 'case.json').write_text(json.dumps(change(c, d / 'in') or c, ensure_ascii=False))
    A = ['--case', str(d / 'in' / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
    before = {str(p): sha(p) for p in (d / 'in').rglob('*') if p.is_file()}
    with contextlib.redirect_stdout(io.StringIO()):
        rfl.main(A + ['auto'])
    return d, A, before, json.loads((d / 'w' / 'state.json').read_text()), json.loads((d / 'o' / 'result.json').read_text())


class Repair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d, cls.A, cls.before, cls.st, cls.res = build()
        cls.ops = {w['op_id']: w for w in cls.res['operations']}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_document_states(self):
        s = {k: r['state'] for k, r in self.st['registry'].items()}
        self.assertEqual((s['DOC-06'], s['DOC-08'], s['DOC-07'], s['DOC-99']), ('restored_content', 'restored_missing', 'ok_no_recorded_hash', 'missing'))
        self.assertEqual([k for k, v in s.items() if v == 'ok'], ['DOC-01', 'DOC-02', 'DOC-03', 'DOC-04', 'DOC-05', 'DOC-09'])

    def test_a_hash_check_is_never_called_a_note(self):
        g = self.res['version_graph']
        self.assertEqual([(e['newer'], e['older'], e['evidence']) for e in g['edges']], [('DOC-02', 'DOC-01', 'note case.json version_notes[0]')])
        self.assertIn('not a publisher revision', g['edges'][0]['note_text'])                        # the real note, quoted
        self.assertEqual([w['document'] for w in g['replaced_wrong_content']], ['DOC-06'])           # a repair is not a version
        self.assertNotIn('note case.json documents', (self.d / 'o/versions.json').read_text())       # the case has no such note (two trial agents caught this)
        self.assertIn('hash check of DOC-06', (self.d / 'o/versions.json').read_text())
        gone = next(u for u in self.res['unresolved'] if 'DOC-99' in u['what'])
        self.assertIn('missing_entries', gone['index'])

    def test_todo_holds_what_is_left_for_the_agent(self):
        p = self.d / 'w' / 'todo.json'
        t = json.loads(p.read_text())
        self.assertEqual(([q['id'] for q in t['answers']], [o['op_id'] for o in t['ops']]), (['S1', 'S2', 'S3', 'S4'], ['W8']))
        self.assertTrue(all(q['answer'] == '' for q in t['answers']))
        self.assertIn('eqe', t['answers'][3]['words_in_no_file'])
        self.assertIn('restored from files/backup/2024-02/humidity_report (1).md', json.dumps(t['answers'][2]))
        out = self.d / 'o2'
        shutil.copytree(self.d / 'o', out); shutil.copytree(self.d / 'w', self.d / 'w2')
        A = self.A[:2] + ['--work', str(self.d / 'w2'), '--out', str(out)]
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(A + ['result', '--todo', str(p), '--final'])
        r = json.loads((out / 'result.json').read_text())
        self.assertTrue(any('have no answer yet' in n for n in r['status_notes']))                                  # untouched todo: nothing counts as done
        self.assertEqual({w['op_id']: w['status'] for w in r['operations']}['W8'], 'needs_agent')
        for q in t['answers']:
            q['answer'] = 'see evidence'
        t['ops'][0].update(status='done', result='一句话摘要')
        (self.d / 't.json').write_text(json.dumps(t))
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(A + ['result', '--todo', str(self.d / 't.json'), '--final'])
        r = json.loads((out / 'result.json').read_text())
        self.assertFalse(any('have no answer yet' in n for n in r['status_notes']))
        self.assertEqual({w['op_id']: w['status'] for w in r['operations']}['W8'], 'done')
        self.assertEqual(r['status'], 'partial')                                                     # DOC-99 is still gone

    def test_restored_files_have_the_recorded_hash(self):
        old = {e['id']: e['sha256'] for e in json.loads((self.d / 'in/files/library/index.json').read_text())['entries']}
        self.assertEqual(sha(self.d / 'o/library/protocols/encapsulation_sop.md'), old['DOC-08'])
        self.assertEqual(sha(self.d / 'o/library/reports/humidity_report.md'), old['DOC-06'])
        self.assertTrue((self.d / 'o/library/_quarantine/reports/humidity_report.md').exists())     # the stub is kept, not deleted

    def test_index_is_rebuilt_and_true(self):
        new = json.loads((self.d / 'o/library/index.json').read_text())
        self.assertEqual(new['library'], 'lab library')                      # the rest of the index file is untouched
        self.assertEqual({e['id'] for e in new['entries']}, {f'DOC-0{i}' for i in range(1, 10)})
        for e in new['entries']:
            self.assertEqual(sha(self.d / 'o' / e['path']), e['sha256'])
        ch = {r['id']: r['change'] for r in csv.DictReader(open(self.d / 'o/index_changes.csv', encoding='utf-8'))}
        self.assertIn('missing', ch['DOC-99'])
        self.assertEqual(ch['DOC-07'], 'added to the index')

    def test_one_index_record_per_document(self):
        """a trial run found library_index.csv with internal ids, listing the set-aside stub and the old index as documents"""
        rows = {r['doc_id']: r for r in csv.DictReader(open(self.d / 'o/library_index.csv', encoding='utf-8'))}
        self.assertEqual(sorted(rows), [f'DOC-0{i}' for i in range(1, 10)] + ['DOC-99'])
        for r in rows.values():
            if r['path']:
                self.assertEqual(sha(self.d / 'o' / r['path']), r['sha256'])
        self.assertEqual((rows['DOC-99']['status'], rows['DOC-99']['path'], rows['DOC-09']['author'], rows['DOC-02']['version']), ('missing', '', 'Wu Lan', 'current'))
        self.assertEqual([x['doc_id'] for x in self.res['library_index']], sorted(rows))

    def test_work_order_outcomes(self):
        self.assertEqual({k: w['status'] for k, w in self.ops.items()},
                         {'W1': 'done', 'W2': 'done_with_open_items', 'W3': 'done', 'W4': 'done', 'W5': 'done', 'W6': 'not_possible', 'W7': 'done', 'W8': 'needs_agent'})
        self.assertEqual(self.ops['W5']['before_sha256'], self.ops['W5']['after_sha256'])
        for w in self.ops.values():                                          # every item: hash before and after (or why there is none) and evidence, at the top
            self.assertTrue({'before_sha256', 'after_sha256'} <= set(w) and (w.get('evidence') or w['status'] == 'needs_agent'), w)
            self.assertTrue(w['before_sha256'] is not None and w['after_sha256'] is not None or w.get('hash_note'), w)
        self.assertEqual(self.ops['W1']['after_sha256'], sha(self.d / 'o/library/protocols/encapsulation_sop.md'))
        self.assertEqual(len(self.ops['W2']['before_sha256']), 10)
        self.assertIn('not verified', self.ops['W7']['limits'])
        self.assertEqual(self.res['status'], 'partial')
        self.assertTrue(any('DOC-99' in u['what'] for u in self.res['unresolved']))

    def test_contract_shapes_and_honest_records(self):
        r = self.res
        self.assertEqual(r['alias_map']['coating SOP'], 'DOC-02')
        self.assertEqual(r['permissions']['access_scope']['limited_documents'], ['DOC-09'])      # 'not stated in the case' was wrong
        pr = {x['doc_id']: x for x in r['failures']['documents']}
        self.assertTrue({'DOC-03', 'DOC-06', 'DOC-07', 'DOC-08', 'DOC-99'} == set(pr) and pr['DOC-99']['open'] and not pr['DOC-06']['open'])
        self.assertEqual(r['version_graph']['edges'][0]['basis'], 'administrative note')
        ix = json.loads((self.d / 'o/library/index.json').read_text())
        self.assertEqual(([e['id'] for e in ix['missing_entries']], len(ix['entries'])), (['DOC-99'], 9))
        self.assertTrue(all('date' not in m for m in r['metadata'] if m['doc_id'] == 'DOC-02'))       # the note's date is not the document's
        self.assertEqual({m['doc_id'] for m in r['metadata']}, {f'DOC-0{i}' for i in range(1, 10)})
        self.assertEqual(next(m for m in r['metadata'] if m['doc_id'] == 'DOC-06')['author'], 'He Jun')  # belongs to the restored file, not to the stub
        self.assertTrue(all(m['version'] is None for m in r['manifest'] if '_quarantine' in str(m['library_path'])))
        self.assertEqual({x['doc_id'] for x in r['provenance']['documents']}, {f'DOC-0{i}' for i in range(1, 10)} | {'DOC-99'})

    def test_answers_carry_only_their_own_evidence(self):
        a = [{'id': 'S1', 'answer': '4000 rpm for 30 s (version 2); version 1 said 3000 rpm.'}, {'id': 'S3', 'answer': 'No document explains it: the report only gives the drift, 1.5 %RH.'},
             {'id': 'S4', 'answer': 'Not in the library: no file contains an EQE spectrum.'}]
        got = {x['id']: x for x in rfl.tidy_answers(self.st, a)}
        self.assertTrue(got['S1']['evidence'] and all('Spin at' in e for e in got['S1']['evidence']), got['S1'])
        self.assertTrue(any('1.5 %RH' in e for e in got['S3']['evidence']))
        self.assertTrue(all((self.d / 'o' / f['path']).is_file() for x in got.values() for f in x['files']))
        self.assertEqual((got['S4']['level'], got['S4']['evidence'], got['S4']['files']), ('not_in_library', [], []))

    def test_inline_metadata_aliases_and_notes(self):
        it = next(i for i in self.st['items'] if i['path'].endswith('iv_curves_batch3.csv'))
        self.assertEqual(it['chosen']['author']['value'], 'Wu Lan')
        self.assertIn('case.json', it['chosen']['author']['from'])
        self.assertIn(('coating SOP', 'DOC-02'), {(a['alias'], a['doc_id']) for a in self.st['alias_map']})
        d = next(d for d in self.st['docs'] if len(d['versions']) == 2 and any('coating' in i['path'] for i in self.st['items'] if i['id'] in d['members']))
        self.assertIn('version_notes', d['supersedes'][0]['evidence'])

    def test_recovery_was_really_tried(self):
        self.assertTrue(all(x['hash_after_restore_matches'] for x in self.st['verify']['recovery_drill']))
        self.assertEqual(len(self.st['verify']['recovery_drill']), 2)

    def test_search_ranks_and_reports_absent_words(self):
        s = {q['id']: q for q in self.st['search']}
        self.assertEqual(s['S1']['candidates'][0]['doc_id'], 'DOC-02')
        self.assertEqual(s['S2']['candidates'][0]['doc_id'], 'DOC-07')
        self.assertIn('eqe', s['S4']['words_in_no_file'])

    def test_inputs_untouched(self):
        self.assertEqual(self.before, {str(p): sha(p) for p in (self.d / 'in').rglob('*') if p.is_file()})

    def test_agent_closes_the_rest(self):
        (self.d / 'ops.json').write_text(json.dumps([{'op_id': 'W8', 'status': 'done', 'result': '湿度箱 96 h 保持 85±2 %RH', 'evidence': 'DOC-06 line 3'}, {'op_id': 'W1', 'status': 'failed'}]))
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(self.A + ['result', '--ops', str(self.d / 'ops.json'), '--final'])
        ops = {w['op_id']: w for w in json.loads((self.d / 'o/result.json').read_text())['operations']}
        self.assertEqual((ops['W8']['status'], ops['W8']['closed_by']), ('done', 'agent'))
        self.assertEqual(ops['W1']['status'], 'done')                        # what the tool did and checked is not overwritten


class Shapes(unittest.TestCase):
    def check(self, change, states, ops):
        d, _, _, st, res = build(change)
        try:
            got = {k: r['state'] for k, r in st['registry'].items()}
            for k, v in states.items():
                self.assertEqual(got.get(k), v, k)
            self.assertEqual([w['status'] for w in res['operations']], ops)
            self.assertTrue({'library_index', 'alias_map', 'unresolved'} <= set(res))
            self.assertEqual(st['index_rebuilt']['check']['ok'], st['index_rebuilt']['check']['rows'])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_everything_in_side_files(self):
        def change(c, root):
            adm = root / 'files/admin'
            adm.mkdir()
            for k in ('documents', 'aliases', 'version_notes'):
                (adm / f'{k}.json').write_text(json.dumps({k: c.pop(k)}))
            with open(adm / 'work_order.csv', 'w', newline='') as f:
                w = csv.DictWriter(f, fieldnames=['op_id', 'action', 'target', 'to', 'detail'], extrasaction='ignore')
                w.writeheader()
                w.writerows(c.pop('work_order')[:6])
            c['output_contract'] = [{'name': k} for k in c['output_contract']]
        self.check(change, {'DOC-06': 'restored_content', 'DOC-08': 'restored_missing'}, ['done', 'done_with_open_items', 'done', 'done', 'done', 'not_possible'])

    def test_work_order_in_sentences(self):
        def change(c, root):
            c['work_order'] = ['Restore DOC-08 from the backup', 'Rebuild the index', 'Rename DOC-05 to library/notes/group_meeting.md', 'Ask the instrument company for a quote']
            c['output_contract'] = {'format': 'json', 'required_fields': list(c['output_contract'])}
        self.check(change, {'DOC-08': 'restored_missing'}, ['done', 'done', 'done', 'needs_agent'])

    def test_documents_written_inside_the_case(self):
        def change(c, root):
            for x in c['documents']:
                f = root / 'files' / x['path']
                x['content'] = f.read_text() if f.exists() else ''
            shutil.rmtree(root / 'files')
            c.pop('materials')
            c['work_order'] = c['work_order'][:1]
        self.check(change, {'DOC-01': 'ok_no_recorded_hash', 'DOC-08': 'missing'}, ['not_possible'])


class RealFiles(unittest.TestCase):
    """faults that only real files showed: libraries hold data files that look like registers, templates used twice, prose that names other files"""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory()
        d = cls.d = Path(cls.t.name)
        sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
        template = '# Sample form\n\n' + 'Write the date, the operator, the instrument and the batch number in this form. ' * 4 + '\n'
        old = 'Cooling rate 3 K/min, hold for 20 min, then open the valve slowly and record the pressure every minute.\n'
        new = 'Cooling rate 5 K/min, hold for 20 min, then open the valve slowly and record the pressure every minute.\n'
        other = 'Cooling rate 8 K/min, hold for 20 min, then open the valve slowly and record the pressure every minute. See also cooling_a.txt.\n'
        cls.spec = json.dumps({'panels': [{'id': 'P1', 'file': 'left.png', 'title': 'Left panel'}, {'id': 'P2', 'file': 'right.png', 'title': 'Right panel'}, {'id': 'P3', 'path': 'TODO', 'title': 'Third panel'}]})
        docs = [('A1', 'library/forms/form_site_a.md', template), ('A2', 'library/forms/form_site_b.md', template), ('B1', 'library/methods/cooling_a.txt', new), ('B2', 'library/methods/cooling_b.txt', other), ('C1', 'library/figures/layout.json', cls.spec)]
        cls.want = {i: (p, sha(t)) for i, p, t in docs}
        disk = {p: t for i, p, t in docs if i not in ('A2', 'B1')}                    # A2 lost: the only file with its content stands at the path of A1
        disk['backup/2021-04/cooling_a.txt'], disk['backup/2023-01/cooling_a.txt'] = new, old
        disk['backup/2021-04/index.csv'] = 'doc_id,path,sha256\nB1,library/methods/cooling_a.txt,' + sha(old) + '\n'     # an old index with an old hash
        disk['library/index.csv'] = 'doc_id,path,sha256,title\n' + ''.join(f'{i},{p},{sha(t)},Title of {i}\n' for i, p, t in docs)
        for k, t in disk.items():
            (d / 'in/files' / k).parent.mkdir(parents=True, exist_ok=True)
            (d / 'in/files' / k).write_text(t, encoding='utf-8')
        (d / 'in/case.json').write_text(json.dumps({'case_id': 'real', 'task': 'Repair the library and rebuild the index.', 'materials': ['files'], 'documents': [{'doc_id': i, 'path': p, 'title': f'Title of {i}'} for i, p, _ in docs],
                                                    'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}], 'output_contract': {'library_index': 'one record per document', 'version_graph': 'relations', 'unresolved': 'open'}}), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(['--case', str(d / 'in/case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'auto'])
        cls.res = json.loads((d / 'o/result.json').read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.t.cleanup()

    def test_a_data_file_with_file_columns_is_no_register(self):
        self.assertEqual(sorted(x['doc_id'] for x in self.res['library_index']), sorted(self.want))
        self.assertEqual(self.res['unresolved'], 'nothing left open')

    def test_every_document_is_delivered_at_its_own_path(self):
        for i, (p, h) in self.want.items():
            self.assertEqual(hashlib.sha256((self.d / 'o' / p).read_bytes()).hexdigest(), h, i)
            row = next(x for x in self.res['library_index'] if x['doc_id'] == i)
            self.assertEqual((row['path'], row['sha256'], row['title']), (p, h, f'Title of {i}'))
        self.assertEqual(self.res['version_graph']['documents_with_the_same_content'][0]['doc_ids'], ['A1', 'A2'])

    def test_similar_text_is_no_version_relation(self):
        self.assertFalse(isinstance(self.res['version_graph']['edges'], list), self.res['version_graph']['edges'])

    def test_the_date_of_a_backup_folder_is_not_the_year_of_the_document(self):
        self.assertNotEqual(next(x for x in self.res['library_index'] if x['doc_id'] == 'B1').get('year'), 2021)


class Large(unittest.TestCase):
    """a library that is too large for result.json, its index without hashes: lists are shortened in the result only"""

    def test_long_lists_are_cut_without_losing_documents(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'files/library/data').mkdir(parents=True)
            docs = [{'doc_id': f'D{n:03d}', 'path': f'library/data/series_{n:03d}.csv', 'title': f'Series {n}'} for n in range(60)]
            for n, x in enumerate(docs):
                if n % 2:
                    (d / 'files' / x['path']).write_text(f'sample,value\nS{n},{n}.5\n', encoding='utf-8')
            (d / 'files/library/index.csv').write_text('doc_id,path,sha256,title\n' + ''.join(f'{x["doc_id"]},{x["path"]},,{x["title"]}\n' for x in docs), encoding='utf-8')
            (d / 'case.json').write_text(json.dumps({'case_id': 'large', 'task': 'Repair the library and rebuild the index.', 'materials': ['files'], 'documents': docs,
                                                     'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}, {'op_id': 'W2', 'action': 'rebuild_index'}],
                                                     'output_contract': {'library_index': 'one record per document', 'unresolved': 'what is open'}}), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                rfl.main(['--case', str(d / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'auto'])
            res = json.loads((d / 'o/result.json').read_text(encoding='utf-8'))
            self.assertEqual({x['doc_id'] for x in res['library_index']}, {x['doc_id'] for x in docs})
            self.assertTrue(all(len(x['sha256']) == 64 for x in res['library_index'] if x['status'] != 'missing'))
            self.assertEqual(sum(1 for x in docs if x['doc_id'] in json.dumps(res['unresolved'])), 30)


class AgentText(unittest.TestCase):
    """what the agent writes completes the tool's records, it does not replace them; every number of an answer gets its line"""

    def run_case(self, d, answers, fill=None):
        (d / 'files/library').mkdir(parents=True)
        (d / 'files/library/log.md').write_text('# Log\n\nThe reader dropped lines with brackets.\nThe value 36 h (corrected time axis) was lost.\nThe old 48 h came first.\n\n6 questions, 48 h and 36 h differ.\n', encoding='utf-8')
        (d / 'files/library/other.md').write_text('# Reader\n\nReader version 1.5.1 reads lines with brackets.\n', encoding='utf-8')
        docs = [{'doc_id': 'K1', 'path': 'library/log.md', 'title': 'Trial log'}, {'doc_id': 'K2', 'path': 'library/other.md', 'title': 'Reader note'}, {'doc_id': 'K3', 'path': 'library/gone.md', 'title': 'Glovebox guide'}]
        (d / 'case.json').write_text(json.dumps({'case_id': 'text', 'task': 'Repair the library and answer the searches.', 'materials': ['files'], 'documents': docs,
                                                 'searches': [{'id': 'A', 'query': 'Which value was dropped by the faulty reader 1.5.1 for lines with brackets?'}, {'id': 'B', 'query': 'How many tests does the Glovebox guide name?'}],
                                                 'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}],
                                                 'output_contract': {'library_index': 'one record per document', 'version_graph': 'versions', 'search_results': 'answers', 'unresolved': 'open points'}}), encoding='utf-8')
        args = ['--case', str(d / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(args + ['auto'])
            (d / 'a.json').write_text(json.dumps(answers), encoding='utf-8')
            (d / 'f.json').write_text(json.dumps(fill or {}), encoding='utf-8')
            rfl.main(args + ['result', '--answers', str(d / 'a.json'), '--fill', str(d / 'f.json'), '--final'])
        return json.loads((d / 'o/result.json').read_text(encoding='utf-8'))

    def test_the_line_with_the_number_is_quoted(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_case(Path(d), [{'id': 'A', 'answer': '36 h, the corrected time axis (K1, lines 3-5); the word brackets is missing in no file.'}, {'id': 'B', 'answer': 'The file of K3 is lost, the library does not answer this.'}])
            a, b = ({x['id']: x for x in r['search_results']}[i] for i in 'AB')
            st = {'items': [], 'docs': [], 'search': [{'id': 'C', 'question': 'EQE of batch 2', 'candidates': [], 'words_in_no_file': ['eqe']}]}
            for text, level in (('Not in the materials: the file is registered but missing, none of the 48 files has it.', 'not_in_library'), ('No.', 'supported')):
                c = rfl.tidy_answers({**st, 'items': [{'id': 'F1', 'path': 'a.md', 'status': 'ok', '_text': 'the files number 48 in batch 2'}]}, [{'id': 'C', 'answer': text, 'evidence': ['written by the agent']}])[0]
                self.assertEqual(c['level'], level)
            self.assertIn('K1 library/log.md: line 4:', ' '.join(a['evidence']))
            self.assertNotIn('line 7', ' '.join(a['evidence']))
            self.assertEqual(a['level'], 'supported')
            self.assertEqual((b['level'], b.get('evidence') or []), ('not_in_library', []))

    def test_level_of_an_answer_that_says_no(self):
        no = ['not in the materials. the registered file is missing; the summer reports give 12.6 for 2023.', '材料里没有 2022 年冬季甲烷通量数据，「冬季」一词在整个资料库中都没出现。', '材料中找不到。其他数值都是 2023 年夏季的。']
        yes = ['36 h (corrected time axis); the old value is missing.', '资料里没有“修掉”“丢掉”这两个词；对照记录写的是 36 h。', 'the word drought is not found; the value is 41 ng/g.']
        self.assertEqual([rfl.says_no(x) for x in no + yes], [True] * 3 + [False] * 3)

    def test_fill_adds_and_never_removes(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_case(Path(d), [{'id': 'A', 'answer': '36 h (K1)'}], {'version_graph': 'no versions here', 'unresolved': [{'what': 'document K3', 'why': 'gone'}, {'what': 'hash source', 'why': 'nobody signed the register'}], 'remark': 'seen by the agent'})
            self.assertIsInstance(r['version_graph'], dict)
            self.assertEqual(r['agent_notes']['version_graph'], 'no versions here')
            self.assertEqual(r['agent_notes']['remark'], 'seen by the agent')
            self.assertTrue(any(x.get('what') == 'hash source' for x in r['unresolved']))
            self.assertEqual(sum('K3' in json.dumps(x) for x in r['unresolved']), sum('K3' in json.dumps(x) for x in r['unresolved'] if x.get('why') != 'gone'))


class Questions(unittest.TestCase):
    """a question that names a lost document says so; the longest short name counts"""

    def test_table_rows_that_match_equally_are_all_quoted(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'files/library').mkdir(parents=True)
            (d / 'files/library/aba.csv').write_text('day,treatment,root_aba\n0,Well-watered,12\n0,Drought,12\n14,Well-watered,12\n14,Drought,41\n', encoding='utf-8')
            (d / 'case.json').write_text(json.dumps({'case_id': 'rows', 'task': '修复资料库并回答检索问题。', 'materials': ['files'], 'documents': [{'doc_id': 'K1', 'path': 'library/aba.csv', 'title': '根部 ABA 时间序列'}],
                                                     'searches': [{'id': 'A', 'query': '干旱处理第 14 天，根部 ABA 是多少？'}], 'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}]}, ensure_ascii=False), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                rfl.main(['--case', str(d / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'auto'])
            ev = json.dumps(json.loads((d / 'w/todo.json').read_text(encoding='utf-8'))['answers'][0]['evidence'])
            self.assertIn('14,Drought,41', ev)
            self.assertIn('14,Well-watered,12', ev)

    def test_named_and_lost(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'files/library').mkdir(parents=True)
            (d / 'files/library/furnace.md').write_text('# Furnace\n\nThe limit for the tube is 900 C.\n', encoding='utf-8')
            (d / 'files/library/furnace_old.md').write_text('# Furnace\n\nThe limit for the tube is 850 C.\n', encoding='utf-8')
            docs = [{'doc_id': 'K1', 'path': 'library/furnace.md', 'title': 'Furnace guide 2024'}, {'doc_id': 'K2', 'path': 'library/furnace_old.md', 'title': 'Furnace guide 2019'},
                    {'doc_id': 'K3', 'path': 'library/glovebox.md', 'title': 'Glovebox guide'}]
            (d / 'case.json').write_text(json.dumps({'case_id': 'named', 'task': 'Repair the library and answer the searches.', 'materials': ['files'], 'documents': docs, 'aliases': {'furnace sheet': 'K1', 'old furnace sheet': 'K2'},
                                                     'searches': [{'id': 'A', 'query': 'limit for the tube in the old furnace sheet'}, {'id': 'B', 'query': 'limit for the tube in the Glovebox guide'}],
                                                     'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}]}), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                rfl.main(['--case', str(d / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'auto'])
            todo = {x['id']: x for x in json.loads((d / 'w/todo.json').read_text(encoding='utf-8'))['answers']}
            self.assertIn('850', json.dumps(todo['A']['evidence'][0]))
            self.assertNotIn('named_document_is_lost', todo['A'])
            self.assertEqual([x['doc_id'] for x in todo['B']['named_document_is_lost']], ['K3'])


if __name__ == '__main__':
    unittest.main()
