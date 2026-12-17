"""rfl.py tests on the synthetic development case (benchmark/make_dev_case.py): every planted situation must be handled
and written down. Run: python3 -m unittest scripts/test_rfl.py"""
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rfl  # noqa: E402


class DevCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix='rfl-'))
        subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_dev_case.py'), str(cls.d / 'in')], check=True, capture_output=True)
        cls.A = ['--case', str(cls.d / 'in' / 'case.json'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o')]
        for cmd in (['start'], ['ingest'], ['verify'], ['ask', '--all'], ['archive']):
            rfl.main(cls.A + cmd)
        cls.st = json.loads((cls.d / 'w' / 'state.json').read_text())
        cls.by = {i['path'].split('materials/')[-1]: i for i in cls.st['items']}
        cls.rows = {r['source'].split('materials/')[-1]: r for r in cls.st['ingest']['rows']}

    @classmethod
    def tearDownClass(cls):
        for p in cls.d.rglob('*'):
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_every_file_has_a_fate(self):
        self.assertEqual(len(self.rows), len(self.st['items']))
        self.assertEqual(self.rows['restricted/restricted_raw.dat']['action'], 'skipped')
        self.assertIn('permission', self.rows['restricted/restricted_raw.dat']['reason'])

    def test_duplicates_by_content_not_name(self):
        r = self.rows['shared/from_Zhang/perovskite_draft_v2 (1).pdf']
        self.assertEqual(r['action'], 'not_copied_duplicate')
        self.assertEqual(r['duplicate_of'], self.by['manuscripts/perovskite_draft_v2.pdf']['id'])
        self.assertEqual(self.rows['backup/report_final_copy.docx']['duplicate_of'], self.by['reports/项目结题报告.docx']['id'])

    def test_version_chain_and_current(self):
        doc = next(d for d in self.st['docs'] if self.by['manuscripts/perovskite_submitted_final.pdf']['id'] in d['members'])
        order = [self.st['items'][int(v['representative'][1:]) - 1]['name'] for v in doc['versions']]
        self.assertEqual(order, ['perovskite_draft_v1.pdf', 'perovskite_draft_v2.pdf', 'perovskite_draft_v3_broken.pdf', 'perovskite_submitted_final.pdf'])
        self.assertEqual(doc['current'], self.by['manuscripts/perovskite_submitted_final.pdf']['id'])
        roles = {self.st['items'][int(v['representative'][1:]) - 1]['name']: v['role'] for v in doc['versions']}
        self.assertEqual(roles['perovskite_draft_v3_broken.pdf'], 'deprecated')
        xrd = next(d for d in self.st['docs'] if self.by['raw/XRD_2023-05-12.csv']['id'] in d['members'])
        self.assertEqual(xrd['current'], self.by['raw/XRD_2023-05-12_fixed.csv']['id'])
        self.assertTrue(xrd['supersedes'][0]['evidence'].startswith('note'))

    def test_damaged_files_found(self):
        self.assertTrue(any('truncated' in p for p in self.by['manuscripts/perovskite_draft_v3_broken.pdf']['problems']))
        self.assertTrue(any('IEND' in p for p in self.by['figures/fig2_xrd.png']['problems']))      # header-only PNG

    def test_skipped_file_keeps_status_partial(self):
        ans = [{'id': q['id'], 'answer': 'x'} for q in self.st['questions']]
        (self.d / 'ans.json').write_text(json.dumps(ans))
        rfl.main(self.A + ['result', '--answers', str(self.d / 'ans.json'), '--final'])
        res = json.loads((self.d / 'o' / 'result.json').read_text())
        self.assertEqual(res['status'], 'partial')                # restricted_raw.dat could not be ingested
        self.assertTrue(any('restricted_raw.dat' in n for n in res['status_notes']))

    def test_template_and_versions_folder(self):
        self.assertEqual(self.rows['manuscripts/perovskite_submitted_final.pdf']['target'], 'PV-2023-07/2023/manuscript/perovskite_submitted_final.pdf')
        self.assertEqual(self.rows['manuscripts/perovskite_draft_v1.pdf']['target'], 'PV-2023-07/2023/manuscript/_versions/perovskite_draft_v1__v1.pdf')
        self.assertTrue(all(r.get('verified') for r in self.rows.values() if r['action'] == 'copied'))

    def test_metadata_sources(self):
        ch = self.by['raw/XRD_2023-05-12_fixed.csv']['chosen']
        self.assertEqual(ch['instrument']['value'], 'Rigaku SmartLab')
        self.assertIn('metadata.csv', ch['instrument']['from'])
        self.assertEqual(self.by['reports/项目结题报告.docx']['chosen']['author']['value'], 'Zhang Min')

    def test_archive_members_and_archive_input(self):
        self.assertEqual(self.st['archive']['bad'], [])
        self.assertTrue(any(i['path'].endswith('!/supplement/table_S1.csv') for i in self.st['items']))

    def test_old_index_states(self):
        states = self.st['reconcile']['states']
        self.assertEqual(states, {'ok': 1, 'moved_or_renamed': 1, 'changed': 1, 'missing': 1})

    def test_search_finds_current_manuscript(self):
        q = self.st['search'][0]
        self.assertTrue(q['candidates'][0]['file'].endswith('perovskite_submitted_final.pdf'))
        self.assertTrue(q['candidates'][0]['is_current'])

    def test_result_contract_first_and_status(self):
        res = json.loads((self.d / 'o' / 'result.json').read_text())
        contract = json.loads((self.d / 'in' / 'case.json').read_text())['output_contract']
        self.assertEqual(list(res)[:2], ['case_id', 'status'])
        self.assertTrue(set(contract) <= set(res))
        self.assertEqual(res['status'], 'partial')              # no answers yet -> never "complete"
        self.assertIn('recovery', res['failures_and_recovery'])
        self.assertIn('failures', res['failures_and_recovery'])
        self.assertLess((self.d / 'o' / 'result.json').stat().st_size, 45000)   # 1.2: small enough to be read whole
        self.assertFalse(re.search(r'[0-9a-f]{40}', (self.d / 'o' / 'result.json').read_text()))  # full hashes only in the side files

    def test_rerun_is_idempotent(self):
        rfl.main(self.A + ['ingest'])
        st = json.loads((self.d / 'w' / 'state.json').read_text())
        self.assertEqual(st['ingest']['counts'].get('copied', 0), 0)
        self.assertGreater(st['ingest']['counts'].get('already_present', 0), 10)


class Auto(unittest.TestCase):
    def test_auto_then_new_template(self):
        d = Path(tempfile.mkdtemp(prefix='rfl-auto-'))
        try:
            subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_dev_case.py'), str(d / 'in')], check=True, capture_output=True)
            A = ['--case', str(d / 'in' / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
            rfl.main(A + ['auto'])
            st = json.loads((d / 'w' / 'state.json').read_text())
            self.assertEqual(st['verify']['ok'], st['verify']['checked'])
            self.assertEqual(st['archive']['bad'], [])
            self.assertEqual(len(st['search']), 3)
            rfl.main(A + ['ingest', '--template', '{category}/{name}'])
            rfl.main(A + ['verify'])
            st = json.loads((d / 'w' / 'state.json').read_text())
            self.assertEqual(st['verify']['extra'], [])                # the old layout was taken back
            self.assertEqual(st['verify']['ok'], st['verify']['checked'])
        finally:
            for q in d.rglob('*'):
                try:
                    os.chmod(q, 0o700)
                except OSError:
                    pass
            shutil.rmtree(d, ignore_errors=True)

    def test_questions_from_task_text(self):
        qs = rfl.find_questions({'task': '请回答：Q1: 最终稿是哪一份？\nQ2: 原始数据用哪个版本？'}, '', [], Path('.'))
        self.assertEqual([q['id'] for q in qs], ['Q1', 'Q2'])


class Units(unittest.TestCase):
    def test_core_stem(self):
        self.assertEqual(rfl.core_stem('Report_v2_final (1).docx'), rfl.core_stem('report_2023-05-01.docx'))

    def test_sniff_by_content(self):
        d = Path(tempfile.mkdtemp())
        p = d / 'fake.pdf'
        p.write_text('hello')
        it = rfl.inventory_one(p, d)
        self.assertEqual(it['type'], 'text')
        self.assertTrue(any('extension says pdf' in x for x in it['problems']))

    def test_unsafe_archive_member_refused(self):
        self.assertFalse(rfl.safe_member('../etc/passwd'))
        self.assertFalse(rfl.safe_member('/abs/path'))
        self.assertTrue(rfl.safe_member('a/b.txt'))



class OldPython(unittest.TestCase):
    def test_no_nested_same_quotes_in_f_strings(self):
        """Python < 3.12 cannot read f'..{x['k']}..': 1.3.0 / kb-qa 1.5.0 were released with one such line"""
        import io
        import tokenize
        if not hasattr(tokenize, 'FSTRING_START'):
            return                                     # an old Python would have failed at import already
        for p in sorted(HERE.glob('*.py')) + sorted((HERE.parent / 'benchmark').glob('*.py')):
            stack = []
            for t in tokenize.generate_tokens(io.StringIO(p.read_text(encoding='utf-8')).readline):
                if t.type == tokenize.FSTRING_START:
                    q = t.string.lstrip('rRfFbB')
                    self.assertNotIn(q, stack, f'{p.name} line {t.start[0]}')
                    stack.append(q)
                elif t.type == tokenize.FSTRING_END:
                    stack.pop()
                elif t.type == tokenize.STRING and stack:
                    self.assertNotIn(t.string.lstrip('rRbBuU')[0], [x[0] for x in stack if len(x) == 1], f'{p.name} line {t.start[0]}')
                    self.assertNotIn('\\', t.string, f'{p.name} line {t.start[0]}: backslash inside an f-string expression')


if __name__ == '__main__':
    unittest.main()
