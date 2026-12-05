"""Tests for lit.py on the shipped example (real API replies, trimmed) and on small made-up sources.
Run: python3 -m unittest scripts/test_lit.py -v   (from the Skill folder)"""
import json, os, shutil, sys, tempfile, unittest, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lit  # noqa: E402

EX = HERE.parent / 'examples' / 'minimal'


def run(*args):
    return lit.main(list(args))


class Example(unittest.TestCase):
    """the whole pipeline on the example: start -> search -> chase -> result -> check"""
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix='lit-'))
        self.base = ['--case', str(EX / 'input' / 'case.json'), '--task', str(EX / 'input' / 'task.md'), '--work', str(self.d / 'work'), '--out', str(self.d / 'out')]

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_pipeline(self):
        self.assertEqual(run(*self.base, 'start'), 0)
        partial = json.loads((self.d / 'out' / 'result.json').read_text())
        self.assertEqual(partial['status'], 'partial')                      # a result exists from the first call
        self.assertEqual(run(*self.base, 'search', '--plan', str(EX / 'plan.json')), 0)
        run(*self.base, 'chase', '--alias', 'MED:34449189=10.1056/nejmoa2107038')
        works = json.loads((self.d / 'work' / 'works.json').read_text())
        seed = next(w for w in works if w['doi'] == '10.1056/nejmoa2107038')
        self.assertTrue(seed['in_library'])                                  # RIS has it as 10.1056/NEJMOA2107038
        J = [{'wid': seed['wid'], 'decision': 'include', 'priority': 3, 'reason': 'pivotal RCT', 'design': 'randomized controlled trial'},
             {'doi': '10.9999/made.up', 'decision': 'include', 'reason': 'not in any source'}]
        (self.d / 'j.json').write_text(json.dumps(J))
        self.assertEqual(run(*self.base, 'result', '--judgments', str(self.d / 'j.json'), '--final'), 0)
        r = json.loads((self.d / 'out' / 'result.json').read_text())
        self.assertEqual(r['status'], 'complete')
        self.assertEqual(r['results'][0]['doi'], '10.1056/nejmoa2107038')
        self.assertEqual(r['results'][0]['design'], 'randomized controlled trial')
        self.assertTrue(all(x['sources'] for x in r['results']))
        self.assertEqual([x['given'] for x in r['screening']['rejected_not_in_sources']], ['10.9999/made.up'])
        self.assertNotIn('10.9999/made.up', [x['doi'] for x in r['results']])
        for key in json.loads((EX / 'input' / 'case.json').read_text())['output_contract']:
            self.assertIn(key, r)
        upd = r['library_diff']['imported_needs_update']
        self.assertTrue(any('DOI 写法' in i for u in upd for i in u['issues']))
        self.assertEqual(r['citation_tracking']['per_seed'][0]['citing_lists'][0]['reported_total'], 3915)
        self.assertTrue(r['change_records'])
        self.assertEqual(run(*self.base, 'check'), 0)

    def test_empty_search_is_reported_not_filled(self):
        run(*self.base, 'start')
        (self.d / 'p.json').write_text(json.dumps({'concepts': [{'name': 'x', 'required': True, 'terms': ['quantum chromodynamics lattice']}]}))
        run(*self.base, 'search', '--plan', str(self.d / 'p.json'))
        run(*self.base, 'result', '--final')
        r = json.loads((self.d / 'out' / 'result.json').read_text())
        self.assertEqual(r['results'], [])
        self.assertEqual(r['status'], 'partial')
        self.assertTrue(any('结果为空' in n for n in r['status_notes']))


class Units(unittest.TestCase):
    def test_doi_forms(self):
        for s in ['https://doi.org/10.1056/NEJMoa2107038', 'doi: 10.1056/nejmoa2107038.', 'DOI:10.1056/NEJMOA2107038', 'http://dx.doi.org/10.1056/nejmoa2107038)']:
            self.assertEqual(lit.norm_doi(s), '10.1056/nejmoa2107038')
        self.assertIsNone(lit.norm_doi('no doi here'))

    def test_dedup_conflicts_and_versions(self):
        R = [lit.rec('crossref', 'a.json', 'message.items[0]', doi='10.1234/x', title='Deep learning for detecting cats in camera trap images', authors=['Doe, J'], year=2020, venue='Journal of Cats'),
             lit.rec('europepmc', 'b.json', 'resultList.result[0]', doi='10.1234/X', title='Deep learning for detecting cats in camera trap images.', authors=['Doe J'], year=2021, venue='J Cats', pmid='1'),
             lit.rec('crossref', 'a.json', 'message.items[1]', doi='10.1101/2019.01.01.1', title='Deep learning for detecting cats in camera trap images', year=2019),
             lit.rec('ris', 'lib.ris', 'lines 1-5', title='Something else entirely, a long title', year=2018)]
        for i, r in enumerate(R):
            r['rid'] = f'R{i}'
        W = lit.dedup(R, {'lib.ris'})
        merged = next(w for w in W if w['doi'] == '10.1234/x')
        self.assertEqual(len(merged['records']), 2)
        self.assertEqual({c['field'] for c in merged['conflicts']}, {'year'})   # J Cats = Journal of Cats
        pre = next(w for w in W if w['doi'] == '10.1101/2019.01.01.1')
        self.assertTrue(pre['is_preprint'])
        self.assertIn('10.1234/x', pre['versions'])                                 # linked, not merged
        self.assertTrue(next(w for w in W if 'else' in w['title'])['only_in_library'])

    def test_term_matching(self):
        rx = lit.term_regex('sodium-glucose cotransporter 2')
        self.assertTrue(rx.search('sodium glucose cotransporter 2 inhibitors'))
        self.assertTrue(lit.term_regex('gliflozin*').search('empagliflozin') is None)   # prefix, not infix
        self.assertTrue(lit.term_regex('gliflozin*').search('gliflozins'))
        self.assertTrue(lit.term_regex('trial').search('randomized trials'))

    def test_pdf_dois_without_pdftotext(self):
        d = Path(tempfile.mkdtemp())
        data = zlib.compress(b'BT (Doe J. Paper. doi:10.1234/abc.1) Tj ET BT (Ref [1] https://doi.org/10.5678/XYZ-9) Tj ET')
        (d / 'p.pdf').write_bytes(b'%PDF-1.4\n1 0 obj<</Length ' + str(len(data)).encode() + b'/Filter/FlateDecode>>stream\n' + data + b'\nendstream endobj\n%%EOF')
        old = os.environ.get('PATH', '')
        os.environ['PATH'] = '/nonexistent'
        try:
            r, e, n = lit.parse_pdf(d / 'p.pdf', 'p.pdf')
        finally:
            os.environ['PATH'] = old
        self.assertEqual(r[0]['doi'], '10.1234/abc.1')
        self.assertEqual(e[0]['to'], '10.5678/xyz-9')
        shutil.rmtree(d)


if __name__ == '__main__':
    unittest.main()
