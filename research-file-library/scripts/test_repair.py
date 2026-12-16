"""repair.py tests on the repair case (dev/make_repair_case.py) and on other shapes of the same case.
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
    subprocess.run([sys.executable, str(HERE.parent / 'dev' / 'make_repair_case.py'), str(d / 'in')], check=True, capture_output=True)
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
        cls.ops = {w['op_id']: w for w in cls.res['operations']['work_order']}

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
        self.assertIn('removed from the rebuilt index', gone['index'])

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
        self.assertTrue(any('4/4' in n for n in r['status_notes']))                                  # untouched todo: nothing counts as done
        self.assertEqual({w['op_id']: w['status'] for w in r['operations']['work_order']}['W8'], 'needs_agent')
        for q in t['answers']:
            q['answer'] = 'see evidence'
        t['ops'][0].update(status='done', result='一句话摘要')
        (self.d / 't.json').write_text(json.dumps(t))
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(A + ['result', '--todo', str(self.d / 't.json'), '--final'])
        r = json.loads((out / 'result.json').read_text())
        self.assertFalse(any('4/4' in n for n in r['status_notes']))
        self.assertEqual({w['op_id']: w['status'] for w in r['operations']['work_order']}['W8'], 'done')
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
        self.assertEqual(ch['DOC-99'], 'removed from the index')
        self.assertEqual(ch['DOC-07'], 'added to the index')

    def test_one_index_record_per_document(self):
        """a trial run found library_index.csv with internal ids, listing the set-aside stub and the old index as documents"""
        rows = {r['doc_id']: r for r in csv.DictReader(open(self.d / 'o/library_index.csv', encoding='utf-8'))}
        self.assertEqual(sorted(rows), [f'DOC-0{i}' for i in range(1, 10)] + ['DOC-99'])
        for r in rows.values():
            if r['path']:
                self.assertEqual(sha(self.d / 'o' / r['path']), r['sha256'])
        self.assertEqual((rows['DOC-99']['status'], rows['DOC-99']['path'], rows['DOC-09']['author'], rows['DOC-02']['version']), ('missing', '', 'Wu Lan', 'current'))
        self.assertEqual([x['doc_id'] for x in self.res['library_index']['documents']], sorted(rows))

    def test_work_order_outcomes(self):
        self.assertEqual({k: w['status'] for k, w in self.ops.items()},
                         {'W1': 'done', 'W2': 'done_with_open_items', 'W3': 'done', 'W4': 'done', 'W5': 'done', 'W6': 'not_possible', 'W7': 'done', 'W8': 'needs_agent'})
        self.assertEqual(self.ops['W5']['before']['sha256'], self.ops['W5']['after']['sha256'])
        self.assertEqual(self.res['status'], 'partial')
        self.assertTrue(any('DOC-99' in u['what'] for u in self.res['unresolved']))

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
        ops = {w['op_id']: w for w in json.loads((self.d / 'o/result.json').read_text())['operations']['work_order']}
        self.assertEqual((ops['W8']['status'], ops['W8']['closed_by']), ('done', 'agent'))
        self.assertEqual(ops['W1']['status'], 'done')                        # what the tool did and checked is not overwritten


class Shapes(unittest.TestCase):
    def check(self, change, states, ops):
        d, _, _, st, res = build(change)
        try:
            got = {k: r['state'] for k, r in st['registry'].items()}
            for k, v in states.items():
                self.assertEqual(got.get(k), v, k)
            self.assertEqual([w['status'] for w in res['operations'].get('work_order', [])], ops)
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


if __name__ == '__main__':
    unittest.main()
