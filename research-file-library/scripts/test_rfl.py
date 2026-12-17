"""rfl.py tests on the synthetic development case (benchmark/make_dev_case.py): every planted situation must be handled
and written down. Run: python3 -m unittest scripts/test_rfl.py"""
import io
import re
import json
import contextlib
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



class FolderWithoutRegister(unittest.TestCase):
    """what belongs together, what is withdrawn and what the agent has to read, when nothing but the files and their notes is there"""
    TEXT = [' '.join(f'word{(i * 7 + j * k) % 97}' for j in range(9)) + '.' for k in range(1, 9) for i in range(4)]

    def library(self, files, relations=None, runs=1):
        d = Path(tempfile.mkdtemp(prefix='rfl-'))
        for f, t in files.items():
            (d / 'in/files' / f).parent.mkdir(parents=True, exist_ok=True)
            (d / 'in/files' / f).write_text(t, encoding='utf-8')
        (d / 'in/case.json').write_text(json.dumps({'case_id': 'n', 'task': 'Organise.', 'materials': ['files'], 'output_contract': {'library_index': 'one record per document', 'version_relations': 'pairs'}}), encoding='utf-8')
        (d / 'in/task.md').write_text('Organise.', encoding='utf-8')
        (d / 'w').mkdir()
        if relations:
            (d / 'w/relations.json').write_text(json.dumps(relations), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            rfl.main(['--case', str(d / 'in/case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'auto'])
        self.st = json.loads((d / 'w/state.json').read_text(encoding='utf-8'))
        self.res = json.loads((d / 'o/result.json').read_text(encoding='utf-8'))
        return {x['file'].split('/')[-1]: x for x in self.res['library_index']}

    def text(self, a, b):
        return '\n'.join(self.TEXT[a:b])

    def test_second_start_leaves_no_copies_of_the_first_and_answers_are_one_list(self):
        d = Path(tempfile.mkdtemp(prefix='rfl-'))
        (d / 'in/files').mkdir(parents=True)
        for f, t in {'growth_sop.md': '# Growth\nAnneal for 48 h.\n' + self.text(0, 9), 'synthesis_guide.md': '# Guide\nAnneal for 36 h.\n' + self.text(12, 22), 'log.md': '# Log\n- 3 March: the furnace people moved to the other sheet.\n'}.items():
            (d / 'in/files' / f).write_text(t, encoding='utf-8')
        (d / 'in/case.json').write_text(json.dumps({'case_id': 'n', 'task': 'Organise and answer: How long is the film annealed?', 'materials': ['files'], 'questions': ['How long is the film annealed?'],
                                                    'output_contract': {'answers': 'one per question'}}), encoding='utf-8')
        run = lambda *x: rfl.main(['--case', str(d / 'in/case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), *x])
        with contextlib.redirect_stdout(io.StringIO()):
            run('auto')
            first = {p.relative_to(d / 'o').as_posix() for p in (d / 'o/library').rglob('*') if p.is_file()}
            (d / 'o/library/own_note.txt').write_text('not written by the tool', encoding='utf-8')
            (d / 'w/relations.json').write_text(json.dumps([{'at': 'files/log.md line 2', 'newer': 'synthesis_guide.md', 'older': 'growth_sop.md'}]), encoding='utf-8')
            (d / 'in/files/log.md').write_text('# Log\n- 3 March: growth_sop.md people moved to synthesis_guide.md.\n', encoding='utf-8')
            run('auto')
            (d / 'a.json').write_text(json.dumps([{'id': 'Q1', 'answer': '36 h', 'files': ['synthesis_guide.md'], 'evidence': 'line 2'}]), encoding='utf-8')
            run('result', '--answers', str(d / 'a.json'))
        now = {p.relative_to(d / 'o').as_posix() for p in (d / 'o/library').rglob('*') if p.is_file()}
        listed = {'library/' + r['target'] for r in json.loads((d / 'w/state.json').read_text(encoding='utf-8'))['ingest']['rows'] if r.get('target')}
        self.assertNotEqual(first, now)
        self.assertEqual(now, listed | {'library/own_note.txt'})        # nothing of the first run is left, and a file the tool did not write is untouched
        res = json.loads((d / 'o/result.json').read_text(encoding='utf-8'))
        self.assertEqual([x['answer'] for x in res['answers']], ['36 h'])
        self.assertIn('search_runs', res)

    def test_same_doi_is_not_the_same_document(self):
        x = self.library({'smith.txt': 'Humidity limits\nhttps://doi.org/10.1000/j.2023.04\n' + self.text(0, 10), 'data_readme.md': '# Data for Smith\nFiles of the paper doi:10.1000/j.2023.04\n' + self.text(11, 16),
                          'reading.md': '# Notes\nSmith et al. (doi:10.1000/j.2023.04) give a limit.\n' + self.text(17, 22)})
        self.assertEqual({v['status'] for v in x.values()}, {'current'})
        self.assertEqual(len({v['doc_id'] for v in x.values()}), 3)
        x = self.library({'a_text.txt': 'Humidity limits\ndoi:10.1000/j.2023.04\n' + self.text(0, 20), 'final_b.txt': 'Humidity limits of films\ndoi:10.1000/j.2023.04\n' + self.text(0, 18)})
        self.assertEqual(len({v['doc_id'] for v in x.values()}), 1)

    def test_samples_and_versions(self):
        x = self.library({'report_S1.md': '# Report\nS1 12 %\n' + self.text(0, 12), 'report_S2.md': '# Report\nS2 14 %\n' + self.text(0, 12), 'cal_v1.md': self.text(12, 20), 'cal_v2.md': self.text(21, 30)})
        self.assertNotEqual(x['report_S1.md']['doc_id'], x['report_S2.md']['doc_id'])
        self.assertEqual((x['cal_v1.md']['doc_id'], x['cal_v1.md']['status']), (x['cal_v2.md']['doc_id'], 'older version'))

    def test_notes(self):
        for line, a, b in (('b_guide.md supersedes a_sop.md', 'older version', 'current'), ('a_sop.md 已被 b_guide.md 替代', 'older version', 'current'), ('| a_sop.md | 已替换 | b_guide.md |', 'older version', 'current'),
                           ('Use b_guide.md from now on; a_sop.md is outdated.', None, 'current'), ('a_sop.md 已作废', 'withdrawn', 'current'), ('a_sop.md is unreadable', 'damaged', 'current'),
                           ('fixed a broken link in a_sop.md', 'current', 'current'), ('If a_sop.md is damaged, take the backup.', 'current', 'current'), ('The script reads a_sop.md and reports wrong values.', 'current', 'current')):
            x = self.library({'a_sop.md': '# A\n' + self.text(0, 8), 'b_guide.md': '# B\n' + self.text(9, 17), 'CHANGES.md': '# Changes\n\n' + line + '\n'})
            self.assertEqual(x['b_guide.md']['status'], b, line)
            self.assertTrue(x['a_sop.md']['status'] == a or a is None and x['a_sop.md']['status'] in ('older version', 'withdrawn'), (line, x['a_sop.md']['status']))

    def test_a_step_of_work_is_no_version(self):
        x = self.library({'raw.csv': 'a,b\n' + '\n'.join(f'{i},{i * i}' for i in range(30)), 'fit.csv': 'p,q\n' + '\n'.join(f'{i * 3},{i + 5}' for i in range(30)), 'readme.md': '# Steps\n\n`raw.csv` → `fit.csv`\n'})
        self.assertNotEqual(x['raw.csv']['doc_id'], x['fit.csv']['doc_id'])

    def test_the_agent_reads_what_the_rules_cannot(self):
        files = {'a_sop.md': '# A\n' + self.text(0, 8), 'b_guide.md': '# B\n' + self.text(9, 17), 'lab_log.md': '# Log\n\nEverybody on a_sop.md should move over to b_guide.md, it took its place.\n'}
        x = self.library(files)
        self.assertEqual((x['a_sop.md']['status'], self.st['unread_notes'][0]['at']), ('current', 'files/lab_log.md line 3'))
        good = {'at': 'files/lab_log.md line 3', 'newer': 'b_guide.md', 'older': 'a_sop.md'}
        x = self.library(files, [good, {'at': 'nowhere.md line 1', 'damaged': 'a_sop.md'}, {'at': 'files/lab_log.md line 99', 'damaged': 'a_sop.md'}, {'newer': 'b_guide.md'}, {'withdrawn': 'a_sop.md'}])
        self.assertEqual((x['a_sop.md']['status'], x['b_guide.md']['status'], len(self.st['relations_refused'])), ('older version', 'current', 4))
        self.assertIn('took its place', x['a_sop.md']['reason'])
        self.assertEqual([(r['newer'], r['older']) for r in self.res['version_relations']], [('files/b_guide.md', 'files/a_sop.md')])

    def test_a_line_that_does_not_name_the_file_is_the_agents_reading(self):
        files = {'g1_times.tsv': 'n\tmedian\n273\t11.4\n', 'fit_0511.csv': 'a,b\n1,2\n', 'fit_1811.csv': 'a,b\n1,3\n', 'offer.md': '# One thing\n' + self.text(0, 14), 'proposal.md': '# One thing\n' + self.text(0, 13),
                 'mail.txt': 'From: Dana\nSubject: numbers\n\nThe summary table came from the broken export, treat it as withdrawn.\nThe fit of the 18th holds, forget the one of the 5th.\nThe two texts are for two customers.\n'}
        x = self.library(files)
        self.assertEqual(x['g1_times.tsv']['status'], 'current')
        self.assertIn('treat it as withdrawn', json.dumps(self.st['note_texts']))
        self.assertEqual(x['offer.md']['doc_id'], x['proposal.md']['doc_id'])
        x = self.library(files, [{'at': 'mail.txt line 4', 'withdrawn': 'g1_times.tsv'}, {'at': 'files/mail.txt:5', 'newer': 'fit_1811.csv', 'older': 'files/fit_0511.csv'}, {'at': 'files/mail.txt line 6', 'separate': ['offer.md', 'proposal.md']}])
        self.assertEqual((x['g1_times.tsv']['status'], x['fit_0511.csv']['status'], self.st['relations_refused']), ('withdrawn', 'older version', []))
        self.assertIn("the agent's reading", x['g1_times.tsv']['reason'])
        self.assertNotEqual(x['offer.md']['doc_id'], x['proposal.md']['doc_id'])

    def test_one_line_that_drops_one_file_and_keeps_another_is_a_replacement(self):
        files = {'map_exp09.tsv': 'well\tdrug\nD5\tDMSO\n', 'layout_B.tsv': 'well\tdrug\nD5\tpalbociclib\n', 'log.md': '# Log\n\nMixed up row D. The right map is layout_B.tsv, ignore the earlier one.\n'}
        x = self.library(files, [{'at': 'files/log.md line 3', 'withdrawn': 'map_exp09.tsv'}, {'at': 'files/log.md line 3', 'current': 'layout_B.tsv'}])
        self.assertEqual((x['map_exp09.tsv']['status'], len(self.res['version_relations'])), ('older version', 1))

    def test_comment_lines_above_a_table_are_not_its_header(self):
        rows = lambda t, kind='csv': (lambda p: (p.write_text(t, encoding='utf-8'), rfl.table_rows(p, kind))[1])(Path(tempfile.mkdtemp()) / 't')
        self.assertEqual(rows('# GSAS, 5 Nov\n# free occupancy\nsample,mix\nB1,4.9\n# end\n'), [{'sample': 'B1', 'mix': '4.9'}])
        self.assertEqual(rows('# angle counts, second run\n# angle,counts\n10.0,5\n10.1,7\n')[1], {'angle': '10.1', 'counts': '7'})
        self.assertEqual(rows('#,name\n1,a\n')[0], {'#': '1', 'name': 'a'})
        self.assertEqual(rows('sample,0.1C\nB1,205\n')[0], {'sample': 'B1', '0.1C': '205'})

    def test_one_pass_status_changes_in_the_todo_file(self):
        d = Path(tempfile.mkdtemp(prefix='rfl-'))
        (d / 'in/files').mkdir(parents=True)
        for f, t in {'table_a.tsv': 'sample\tvalue\nB0925-1\t191.7\n', 'table_b.tsv': 'sample\tvalue\nB0925-1\t181.4\n', 'minutes.md': '# Meeting\n- the first table used estimated masses, the second one was weighed: only the second from now on\n'}.items():
            (d / 'in/files' / f).write_text(t, encoding='utf-8')
        (d / 'in/case.json').write_text(json.dumps({'case_id': 'n', 'task': 'Organise.', 'materials': ['files'], 'questions': ['Which value holds for B0925-1?'], 'output_contract': {'library_index': '', 'answers': ''}}), encoding='utf-8')
        run = lambda *x: rfl.main(['--case', str(d / 'in/case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), *x])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run('auto')
            t = json.loads((d / 'w/todo.json').read_text(encoding='utf-8'))
            self.assertEqual(t['status_changes'], [])
            t['status_changes'] = [{'at': 'files/minutes.md line 2', 'newer': 'table_b.tsv', 'older': 'table_a.tsv'}]
            t['answers'][0].update(answer='181.4')
            (d / 'w/todo.json').write_text(json.dumps(t), encoding='utf-8')
            run('result', '--todo', str(d / 'w/todo.json'), '--final')
            run('result', '--todo', str(d / 'w/todo.json'), '--final')          # a second time changes nothing
        res = json.loads((d / 'o/result.json').read_text(encoding='utf-8'))
        x = {r['file'].split('/')[-1]: r for r in res['library_index']}
        self.assertEqual((x['table_a.tsv']['status'], x['table_b.tsv']['status'], res['status']), ('older version', 'current', 'complete'))
        self.assertIn('B0925-1', json.dumps(res['answers'][0]['evidence']))
        self.assertEqual(res['answers'][0]['files'][0]['read_from'], 'files/table_b.tsv')
        self.assertTrue(all((d / 'o' / r['library_path']).exists() for r in res['library_index']))
        self.assertEqual(len([p for p in (d / 'o/library').rglob('*') if p.is_file()]), 3)
        self.assertEqual(json.loads((d / 'w/todo.json').read_text(encoding='utf-8'))['answers'][0]['answer'], '181.4')


if __name__ == '__main__':
    unittest.main()
