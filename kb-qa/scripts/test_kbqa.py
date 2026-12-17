"""kbqa tests on the synthetic QA development case (benchmark/make_dev_case.py). Run: python3 -m unittest scripts/test_kbqa.py"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kbqa  # noqa: E402


class QA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix='kbqa-'))
        subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_dev_case.py'), str(cls.d / 'in')], check=True, capture_output=True)
        cls.A = ['--case', str(cls.d / 'in' / 'case.json'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o')]
        kbqa.main(cls.A + ['start'])
        kbqa.main(cls.A + ['ask', '--all'])
        cls.ev = {e['id']: e for e in json.loads((cls.d / 'w' / 'ask.json').read_text())}
        cls.kb = json.loads((cls.d / 'w' / 'kb.json').read_text())
        cls.P = {p['pid']: p for p in cls.kb['passages']}

    @classmethod
    def tearDownClass(cls):
        for p in cls.d.rglob('*'):
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
        shutil.rmtree(cls.d, ignore_errors=True)

    def pid(self, path_end, text):
        return next(p for p, x in self.P.items() if x['path'].endswith(path_end) and text in x['text'])

    def test_passages_have_coordinates(self):
        p = self.P[self.pid('perovskite_submitted_final.pdf', '36 h')]
        self.assertEqual((p['page'], p['role'], p['version'], p['of']), (1, 'current', 4, 4))
        self.assertTrue(self.pid('项目结题报告.docx', '48 条').endswith('¶3'))
        self.assertTrue(self.pid('table_S1.csv', 'sample=A').endswith('row2'))

    def test_identical_copy_folded(self):
        p = self.P[self.pid('perovskite_draft_v2.pdf', '36 h')]
        self.assertEqual(len(p['also_in']), 1)                      # shared/from_Zhang/perovskite_draft_v2 (1).pdf

    def test_unsearchable_files_named_with_reason(self):
        ns = {f['path'].split('materials/')[-1]: f['how'] for f in self.kb['files'] if not f['searchable']}
        self.assertIn('damaged', ns['manuscripts/perovskite_draft_v3_broken.pdf'])
        self.assertIn('no_permission', ns['restricted/restricted_raw.dat'])

    def test_levels(self):
        self.assertEqual(self.ev['Q4']['suggested_level'], 'supported')
        self.assertEqual(self.ev['Q5']['suggested_level'], 'insufficient')          # band gap: nowhere in the library
        self.assertEqual(self.ev['Q6']['suggested_level'], 'blocked')               # the question names the unreadable file
        self.assertTrue(self.ev['Q4']['evidence'][0]['pid'].endswith('row2'))

    def test_version_conflict_found(self):
        c = self.ev['Q1']['conflicts']
        self.assertTrue(any(x['same_document'] and ('36' in x['numbers_only_in_a'] + x['numbers_only_in_b']) for x in c))

    def test_answer_checker(self):
        cur = self.pid('perovskite_submitted_final.pdf', '36 h')
        old = self.pid('perovskite_draft_v1.pdf', '48 h')
        ans = [{'id': 'Q1', 'answer': '36 h', 'claims': [{'text': 'PbI2 forms after 36 h', 'cites': [cur], 'quote': 'PbI2 formation after 36 h'}]},
               {'id': 'Q2', 'answer': 'x', 'claims': [{'text': 'PbI2 forms after 48 h', 'cites': [old], 'quote': 'after 48 h'}]},
               {'id': 'Q3', 'answer': 'x', 'claims': [{'text': 'made up', 'cites': ['F999:¶1'], 'quote': 'nothing'}]},
               {'id': 'Q4', 'answer': 'x', 'claims': [{'text': 'sample A 420 nm', 'cites': [self.pid('table_S1.csv', 'sample=A')], 'quote': 'thickness_nm=999'}]},
               {'id': 'Q5', 'answer': 'none', 'status': 'no_evidence', 'missing': 'UV-vis', 'claims': []},
               {'id': 'Q6', 'answer': 'blocked', 'status': 'blocked', 'missing': 'read access', 'claims': []}]
        st = json.loads((self.d / 'w' / 'state.json').read_text())
        out, rows = kbqa.check_answers(st, self.kb, ans)
        lv = {o['id']: o for o in out}
        self.assertEqual(lv['Q1']['level'], 'supported')
        self.assertIn('older version', lv['Q2']['claims'][0]['problems'][0])       # cites a superseded draft without saying so
        self.assertIn('not a passage id', lv['Q3']['claims'][0]['problems'][0])
        self.assertIn('quote not found', lv['Q4']['claims'][0]['problems'][0])
        self.assertEqual((lv['Q5']['level'], lv['Q6']['level']), ('no_evidence', 'blocked'))
        self.assertEqual(rows[0]['page'], 1)

    def test_numbers_without_a_source_are_reported(self):
        cur = self.pid('perovskite_submitted_final.pdf', '36 h')
        st = json.loads((self.d / 'w' / 'state.json').read_text())
        a = lambda text, answer='36 h', **k: kbqa.check_answers(st, self.kb, [{'id': 'Q1', 'answer': answer, 'claims': [{'text': text, 'cites': [cur], **k}]}])[0][0]
        self.assertEqual(a('PbI2 forms after 36 h')['level'], 'supported')
        self.assertIn('63 stands in none', a('PbI2 forms after 63 h')['claims'][0]['problems'][0])          # no quote given: the number alone gives it away
        self.assertIn('63', a('PbI2 forms after 36 h', '63 h')['claims'][-1]['problems'][0])                # the claim is right, the short answer is not
        self.assertEqual(a('PbI2 forms after 1.5 days', '1.5 days', computed='36 h / 24')['level'], 'supported')

    def test_answer_line_ranks_before_its_heading(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'in/files').mkdir(parents=True)
            for n, (name, t) in enumerate((('zeolite', 350), ('silica', 420))):
                (d / f'in/files/note_{n}.md').write_text(f'# Calcination of {name}\n\nThe furnace temperature is {t} °C.\n', encoding='utf-8')
            (d / 'in/case.json').write_text(json.dumps({'case_id': 'h', 'task': 'Answer the question.', 'materials': ['files'], 'questions': ['What is the furnace temperature for the calcination of silica?']}), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                kbqa.main(['--case', str(d / 'in/case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'start'])
            kb = kbqa.build_kb(json.loads((d / 'w/state.json').read_text(encoding='utf-8')))
            top = kbqa.search(kb, 'What is the furnace temperature for the calcination of silica?')[1][0][2]
            self.assertIn('420', top['text'])
            self.assertIn('§ Calcination of silica', kbqa.coord(top))

    def test_result_contract_and_status(self):
        good = [{'id': q, 'answer': 'see', 'status': 'no_evidence', 'claims': []} for q in ('Q1', 'Q2', 'Q3', 'Q4', 'Q5', 'Q6')]
        (self.d / 'a.json').write_text(json.dumps(good))
        kbqa.main(self.A + ['answer', '--answers', str(self.d / 'a.json')])
        kbqa.main(self.A + ['result', '--final'])
        res = json.loads((self.d / 'o' / 'result.json').read_text())
        contract = json.loads((self.d / 'in' / 'case.json').read_text())['output_contract']
        self.assertEqual(list(res)[:2], ['case_id', 'status'])
        self.assertTrue(set(contract) <= set(res))
        self.assertEqual(res['contract_map']['evidence_gaps'], '= gaps')
        self.assertEqual(res['contract_map']['file_catalog'], '= catalog')
        self.assertEqual(res['status'], 'complete')                                # all answered, none blocked
        self.assertFalse((self.d / 'o' / 'library').exists())                      # nobody asked for a repair: the stale old index is only reported
        self.assertFalse(any('整体状态' in n for n in res['status_notes']))
        self.assertTrue((self.d / 'w' / 'passages.jsonl').exists() and (self.d / 'o' / 'evidence.csv').exists())
        self.assertLess((self.d / 'o' / 'result.json').stat().st_size, 40000)    # 1.2: result.json stays small enough to be read whole


class Draft(unittest.TestCase):
    def test_auto_writes_a_checkable_draft(self):
        d = Path(tempfile.mkdtemp(prefix='kbqa-auto-'))
        try:
            subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_dev_case.py'), str(d / 'in')], check=True, capture_output=True)
            A = ['--case', str(d / 'in' / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
            kbqa.main(A + ['auto'])
            dr = {x['id']: x for x in json.loads((d / 'w' / 'answers.draft.json').read_text())}
            self.assertEqual((dr['Q5']['status'], dr['Q6']['status']), ('no_evidence', 'blocked'))
            self.assertTrue(dr['Q4']['claims'][0]['quote'].startswith('sample=A'))
            self.assertTrue(any(c.get('about_old_version') for c in dr['Q1']['claims']))     # 48 h of the first draft
            kbqa.main(A + ['answer', '--answers', str(d / 'w' / 'answers.draft.json')])
            st = json.loads((d / 'w' / 'state.json').read_text())
            lv = {x['id']: x for x in st['qa_answers']}
            self.assertEqual(lv['Q4']['level'], 'supported_with_problems')               # an unedited draft never passes
            for x in dr.values():
                x.pop('draft')
            (d / 'a.json').write_text(json.dumps(list(dr.values())))
            kbqa.main(A + ['answer', '--answers', str(d / 'a.json')])
            st = json.loads((d / 'w' / 'state.json').read_text())
            lv = {x['id']: x for x in st['qa_answers']}
            self.assertEqual(lv['Q4']['level'], 'supported')                              # draft quotes are verbatim
        finally:
            for q in d.rglob('*'):
                try:
                    os.chmod(q, 0o700)
                except OSError:
                    pass
            shutil.rmtree(d, ignore_errors=True)


class Units(unittest.TestCase):
    def test_word_split(self):
        self.assertIn('formation'[:4], ' '.join(kbqa.toks('PbI2 formation after 36 h')))
        self.assertEqual(kbqa.stem('measurements'), kbqa.stem('measured'))
        self.assertIn('项目', kbqa.toks('项目编号是什么'))

    def test_contract_names(self):
        res = {k: 1 for k in ('answers', 'evidence', 'gaps', 'catalog', 'versions', 'failures', 'recovery', 'uncertainty', 'status_notes')}
        self.assertEqual(kbqa.pick_sections('failures_and_recovery', '', res), ['recovery', 'failures'])
        self.assertEqual(kbqa.pick_sections('不确定性说明', '', res), ['uncertainty'])
        self.assertEqual(kbqa.pick_sections('file_catalog', 'files with hash', res), ['catalog'])

    def test_sentence_pieces(self):
        t = ' '.join(f'Sentence number {i} says something about films.' for i in range(30))
        pieces = kbqa.split_sentences(t)
        self.assertGreater(len(pieces), 3)
        self.assertTrue(all(len(p) <= 700 for p in pieces))



class Formats(unittest.TestCase):
    """text of office and web files as the reader sees it; PDF: scripts/test_pdftext.py"""
    def passages(self, name, kind, files):
        p = Path(tempfile.mkdtemp(prefix='kbqa-')) / name
        if isinstance(files, dict):
            with zipfile.ZipFile(p, 'w') as z:
                for n, x in files.items():
                    z.writestr(n, x)
        else:
            p.write_text(files, encoding='utf-8')
        return [x['text'] for x in kbqa.passages_of({'_abs': str(p), 'type': kind, 'id': 'F1', 'status': 'ok'})[0]]

    def test_docx_tabs_and_entities(self):
        x = '<w:body><w:p><w:pPr><w:tabs><w:tab w:val="left"/></w:tabs></w:pPr><w:r><w:t>T</w:t><w:tab/><w:t xml:space="preserve">&lt; 85 &amp;</w:t><w:br/><w:t>RH</w:t></w:r></w:p></w:body>'
        self.assertEqual(self.passages('a.docx', 'docx', {'word/document.xml': x}), ['T < 85 & RH'])

    def test_xlsx_empty_cell_keeps_the_columns(self):
        x = ('<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>id</t></is></c><c r="B1" t="inlineStr"><is><t>temp</t></is></c><c r="C1" t="inlineStr"><is><t>hours</t></is></c></row>'
             '<row r="2"><c r="A2" t="inlineStr"><is><t>S1</t></is></c><c r="B2" s="3"/><c r="C2"><v>36</v></c></row></sheetData>')
        self.assertEqual(self.passages('a.xlsx', 'xlsx', {'xl/worksheets/sheet1.xml': x}), ['id=S1; hours=36'])

    def test_html_without_scripts(self):
        t = self.passages('a.html', 'xml/html', '<html><style>p {x: 1}</style>\n<p>T &lt; 85</p>\n<script>var hours = 48;</script></html>')
        self.assertEqual([' '.join(x.split()) for x in t], ['T < 85'])


class NoPdftotext(unittest.TestCase):
    def test_current_value_found_first(self):
        """1.0-1.5.0 lost the line "... after 36 h (corrected time axis)" on machines without pdftotext and offered the old 48 h"""
        d = Path(tempfile.mkdtemp(prefix='kbqa-'))
        subprocess.run([sys.executable, str(HERE.parent / 'benchmark' / 'make_dev_case.py'), str(d / 'in')], check=True, capture_output=True)
        A = ['--case', str(d / 'in' / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
        with mock.patch.object(kbqa.rfl.pdftext.shutil, 'which', lambda *a, **k: None):
            kbqa.main(A + ['start'])
            kbqa.main(A + ['ask', '--all'])
        ev = {e['id']: e for e in json.loads((d / 'w' / 'ask.json').read_text(encoding='utf-8'))}
        self.assertIn('36 h (corrected time axis)', ev['Q1']['evidence'][0]['text'])
        os.chmod(d / 'in', 0o700)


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


class NamedDocument(unittest.TestCase):
    """the question names a document by short name, title or id: that one is searched first; when its file is lost, no other document answers for it"""

    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix='kbqa-named-'))
        (cls.d / 'files/library').mkdir(parents=True)
        long = ' '.join(f'Step {n} of the furnace log was finished without remarks by the operator on duty.' for n in range(12))
        (cls.d / 'files/library/furnace.md').write_text(f'# Furnace guide\n\n{long}\nThe dwell time is 41 min.\n\n| part | limit |\n|---|---|\n| tube | 900 C |\n| boat | 750 C |\n', encoding='utf-8')
        (cls.d / 'files/library/furnace_old.md').write_text('# Furnace guide\n\nThe dwell time is 35 min.\n', encoding='utf-8')
        docs = [{'doc_id': 'K1', 'path': 'library/furnace.md', 'title': 'Furnace guide 2024'}, {'doc_id': 'K2', 'path': 'library/furnace_old.md', 'title': 'Furnace guide 2019'},
                {'doc_id': 'K3', 'path': 'library/glovebox.md', 'title': 'Glovebox guide'}]
        (cls.d / 'case.json').write_text(json.dumps({'case_id': 'named', 'task': 'Answer the questions.', 'materials': ['files'], 'documents': docs, 'aliases': {'furnace sheet': 'K1', 'old furnace sheet': 'K2'},
                                                     'questions': [{'id': 'A', 'question': 'What is the dwell time in the old furnace sheet?'}, {'id': 'B', 'question': 'What is the dwell time in the furnace sheet?'},
                                                                   {'id': 'C', 'question': 'What limit does the Glovebox guide give for the tube?'}, {'id': 'D', 'question': 'What limit does the Furnace guide 2024 give for the boat?'}]}), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            kbqa.main(['--case', str(cls.d / 'case.json'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o'), 'start'])
            kbqa.main(['--case', str(cls.d / 'case.json'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o'), 'ask', '--all'])
        cls.ev = {e['id']: e for e in json.loads((cls.d / 'w/ask.json').read_text(encoding='utf-8'))}
        cls.st = json.loads((cls.d / 'w/state.json').read_text(encoding='utf-8'))
        cls.kb = kbqa.build_kb(cls.st)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_the_longest_name_counts(self):
        self.assertEqual([x['doc_id'] for x in kbqa.rfl.named_docs(self.st, 'the old furnace sheet')], ['K2'])
        self.assertEqual({x['doc_id'] for x in kbqa.rfl.named_docs(self.st, 'compare the old furnace sheet with the furnace sheet')}, {'K1', 'K2'})
        self.assertIn('35', self.ev['A']['evidence'][0]['text'])
        self.assertIn('41', self.ev['B']['evidence'][0]['text'])

    def test_a_table_row_is_quoted_as_it_stands_in_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'files').mkdir()
            (d / 'files/aba.csv').write_text('day,treatment,root_aba\n14,Well-watered,12\n14,Drought,41\n', encoding='utf-8')
            (d / 'case.json').write_text(json.dumps({'case_id': 'rows', 'task': 'Answer.', 'materials': ['files'], 'questions': [{'id': 'A', 'question': 'Root ABA on day 14 under drought?'}]}), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                kbqa.main(['--case', str(d / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o'), 'start'])
            st = json.loads((d / 'w/state.json').read_text(encoding='utf-8'))
            kb = kbqa.build_kb(st)
            p = next(p for p in kb['passages'] if 'Drought' in p['text'])
            out = kbqa.check_answers(st, kb, [{'id': 'A', 'question': 'q', 'status': 'answered', 'answer': '41', 'claims': [{'text': 'Root ABA was 41.', 'cites': [p['pid']], 'quote': p['text']}]}])
            self.assertIn('"quote": "14,Drought,41"', json.dumps(out))

    def test_lost_document_is_not_answered_from_another(self):
        self.assertEqual(self.ev['C']['suggested_level'], 'insufficient')
        self.assertEqual([x['doc_id'] for x in self.ev['C']['lost_documents_asked_for']], ['K3'])
        self.assertNotIn('lost_documents_asked_for', self.ev['D'])

    def test_table_row_is_one_passage_with_its_own_line(self):
        p = self.ev['D']['evidence'][0]
        self.assertEqual(p['text'], '| boat | 750 C |')
        self.assertIn('lines 9-9', p['coordinate'])
        self.assertIn('| part | limit |', p['coordinate'])

    def test_passage_ids_are_unique_and_quotes_are_checked_in_the_cited_piece(self):
        ids = [p['pid'] for p in self.kb['passages']]
        self.assertEqual(len(ids), len(set(ids)))
        long = [p for p in self.kb['passages'] if p['path'].endswith('furnace.md') and 'Step' in p['text']]
        self.assertGreater(len(long), 1)
        out = kbqa.check_answers(self.st, self.kb, [{'id': 'A', 'question': 'q', 'status': 'answered', 'answer': 'Step 0 was finished.', 'claims': [{'text': 'Step 0 was finished.', 'cites': [long[0]['pid']], 'quote': long[0]['text'][:60]}]}])
        self.assertNotIn('quote not found', json.dumps(out))
        self.assertTrue(next(p for p in self.kb['passages'] if '41 min' in p['text'])['lines'].endswith('4'))


if __name__ == '__main__':
    unittest.main()
