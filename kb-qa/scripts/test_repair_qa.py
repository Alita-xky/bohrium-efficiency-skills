"""kbqa.py on a library that needs repair first (benchmark/make_repair_case.py).
Run: python3 -m unittest scripts/test_repair_qa.py"""
import contextlib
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
import kbqa  # noqa: E402

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


class RepairThenAnswer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix='kbqa-repair-'))
        subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_repair_case.py'), str(cls.d / 'in')], check=True, capture_output=True)
        cls.before = {p: sha(p) for p in (cls.d / 'in').rglob('*') if p.is_file()}
        cls.A = ['--case', str(cls.d / 'in' / 'case.json'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o')]
        with contextlib.redirect_stdout(io.StringIO()):
            kbqa.main(cls.A + ['auto'])
        cls.draft = json.loads((cls.d / 'w' / 'answers.draft.json').read_text())
        cls.draft = cls.draft['answers'] if isinstance(cls.draft, dict) else cls.draft

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def finish(self, ops=None):
        ans = []
        for q in self.draft:
            q = {k: v for k, v in q.items() if k != 'draft'}
            ans.append(q)
        (self.d / 'a.json').write_text(json.dumps(ans, ensure_ascii=False))
        extra = []
        if ops:
            (self.d / 'ops.json').write_text(json.dumps(ops))
            extra = ['--ops', str(self.d / 'ops.json')]
        for cmd in (['answer', '--answers', str(self.d / 'a.json')], ['result', '--final'] + extra):      # one process per command, as an agent runs them
            subprocess.run([sys.executable, str(HERE / 'kbqa.py')] + self.A + cmd, check=True, capture_output=True)
        return json.loads((self.d / 'o' / 'result.json').read_text())

    def test_every_search_has_a_draft(self):
        self.assertEqual([q['id'] for q in self.draft], ['S1', 'S2', 'S3', 'S4'])

    def test_current_version_and_restored_file_are_cited(self):
        cites = {q['id']: json.dumps(q.get('claims'), ensure_ascii=False) for q in self.draft}
        self.assertIn('4000 rpm', cites['S1'])                       # version 2, reached through the alias "SOP"
        self.assertIn('19.4', cites['S2'])
        self.assertIn('Sensor S2 drifted', cites['S3'])              # only in the backup copy: the library file was a stub

    def test_nothing_in_the_library_is_said(self):
        s4 = next(q for q in self.draft if q['id'] == 'S4')
        self.assertIn(s4['status'], ('no_evidence', 'insufficient', 'partial'))

    def test_library_is_repaired_and_inputs_untouched(self):
        old = {e['id']: e['sha256'] for e in json.loads((self.d / 'in/files/library/index.json').read_text())['entries']}
        self.assertEqual(sha(self.d / 'o/library/protocols/encapsulation_sop.md'), old['DOC-08'])
        self.assertEqual(sha(self.d / 'o/library/reports/humidity_report.md'), old['DOC-06'])
        self.assertEqual(self.before, {p: sha(p) for p in (self.d / 'in').rglob('*') if p.is_file()})

    def test_result_reports_the_work_order_and_takes_ops_json(self):
        res = self.finish()
        contract = json.loads((self.d / 'in' / 'case.json').read_text())['output_contract']
        self.assertTrue(set(contract) <= set(res))
        self.assertNotIn('not produced', res['contract_map'].values())
        self.assertEqual([(e['newer'], e['older']) for e in res['version_graph']['edges']], [('DOC-02', 'DOC-01')])
        self.assertEqual([x['document'] for x in res['version_graph']['replaced_wrong_content']], ['DOC-06'])
        self.assertEqual(len(res['alias_map']), 4)
        self.assertEqual([x['doc_id'] for x in res['library_index']], [f'DOC-0{i}' for i in range(1, 10)] + ['DOC-99'])
        s3 = res['search_results'][2]
        self.assertIn({'doc_id': 'DOC-06', 'path': 'library/reports/humidity_report.md'}, s3['documents'])
        self.assertIn('DOC-06 v1/1 (current)', json.dumps(s3, ensure_ascii=False))                     # the stub is no version of it
        self.assertEqual([x['id'] for x in res['search_results']], ['S1', 'S2', 'S3', 'S4'])          # the answers, not the ranking
        self.assertTrue(res['search_results'][0]['claims'] and len(res['catalog']) == 12)
        self.assertEqual(json.loads((self.d / 'w' / 'ops.json').read_text())[0]['op_id'], 'W8')        # the to-do list for the agent
        w = {x['op_id']: x['status'] for x in res['operations']}
        self.assertEqual((w['W1'], w['W6'], w['W8']), ('done', 'not_possible', 'needs_agent'))
        self.assertEqual(res['status'], 'partial')                   # DOC-99 exists nowhere
        ct = [c for x in res['search_results'] for cl in x.get('claims', []) + x.get('related_passages', []) for c in cl['citations']]
        for c in ct:                                                  # every citation points into the delivered library and its hash is that file's hash
            f = self.d / 'o' / c['coordinate'].split(' · ')[0]
            self.assertTrue(c['coordinate'].startswith('case.json') or sha(f) == c['sha256'], c)
        self.assertTrue(any('backup/' in c.get('read_from', '') for c in ct))                          # and says where the restored text was read
        self.assertEqual(res['permissions']['access_scope']['limited_documents'], ['DOC-09'])
        self.assertTrue(all('before_sha256' in x and 'after_sha256' in x for x in res['operations']))
        self.assertTrue(any('administrative' in u for u in res['uncertainty']))
        self.assertTrue(any('DOC-99' in json.dumps(u) for u in res['unresolved']))
        # what the agent did itself is closed with --ops; what is impossible stays open
        res = self.finish([{'op_id': 'W8', 'status': 'done', 'result': 'one line', 'evidence': 'DOC-06'}])
        w = {x['op_id']: x['status'] for x in res['operations']}
        self.assertEqual((w['W8'], w['W6']), ('done', 'not_possible'))


if __name__ == '__main__':
    unittest.main()
