"""Tests for citation tracking. Run from the Skill folder: python3 -m unittest scripts/test_cite.py -v"""
import csv, json, shutil, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lit, citegraph  # noqa: E402

EX = HERE.parent / 'examples' / 'minimal'
SEED, DAPA = '10.1056/nejmoa2107038', '10.1056/nejmoa1911303'


class Example(unittest.TestCase):
    """seed -> two levels -> related -> network -> path -> judged result, on real API replies"""
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix='cite-'))
        L = ['--case', str(EX / 'input' / 'case.json'), '--task', str(EX / 'input' / 'task.md'), '--work', str(cls.d / 'w'), '--out', str(cls.d / 'o')]
        assert lit.main(L + ['start']) == 0
        assert lit.main(L + ['hop', '--depth', '2', '--alias', f'MED:34449189={SEED}']) == 0
        lit.main(L + ['related']); lit.main(L + ['network'])
        assert lit.main(L + ['path', SEED, DAPA]) == 0
        J = [{'doi': DAPA, 'decision': 'include', 'priority': 3, 'role': 'parallel trial', 'reason': 'test'},
             {'doi': '10.9999/made.up', 'decision': 'include', 'reason': 'not in any source'}]
        (cls.d / 'j.json').write_text(json.dumps(J))
        cls.rc = lit.main(L + ['result', '--judgments', str(cls.d / 'j.json'), '--final'])
        cls.r = json.loads((cls.d / 'o' / 'result.json').read_text())
        cls.L = L

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_first_level_keeps_every_neighbour(self):
        h1 = self.r['expansion']['hops'][0]
        self.assertEqual(h1['pruned'], 0)
        self.assertEqual(h1['backward'], 16)                      # the seed's 16 references, none dropped

    def test_every_result_says_how_it_is_connected(self):
        dapa = next(x for x in self.r['results'] if x['doi'] == DAPA)
        self.assertEqual(dapa['trace']['hop'], 2)
        hop = dapa['trace']['reached_by'][0]
        self.assertIn('引用', hop['relation'])
        self.assertTrue(hop['evidence'][0]['file'].endswith('.json') and 'reference[' in hop['evidence'][0]['pointer'])

    def test_path_has_direction_and_source_per_hop(self):
        p = self.r['paths'][0]['found'][0]
        self.assertEqual((p['length'], p['kind']), (2, 'indirect'))
        for h in p['hops']:
            self.assertIn(h['direction'], ('backward', 'forward'))
            self.assertTrue(h['evidence'])

    def test_edge_table_and_contract(self):
        rows = list(csv.DictReader(open(self.d / 'o' / 'edges.csv')))
        self.assertGreater(len(rows), 50)
        self.assertTrue(all(r['source_file'] and r['source_pointer'] for r in rows))
        for k in json.loads((EX / 'input' / 'case.json').read_text())['output_contract']:
            self.assertIn(k, self.r)
        self.assertEqual(self.r['contract_map']['expanded_set'], '= results')
        self.assertEqual(self.rc, 0)

    def test_made_up_paper_is_rejected(self):
        self.assertEqual([x['given'] for x in self.r['screening']['rejected_not_in_sources']], ['10.9999/made.up'])

    def test_network_roles_survive_in_result(self):
        self.assertIsInstance(self.r['network'], dict)
        self.assertIn('foundational', self.r['network'])
        self.assertIn('未联网', str(self.r['network_access']))

    def test_network_files(self):
        self.assertTrue((self.d / 'o' / 'network.svg').read_text().startswith('<svg'))
        self.assertIn('graph LR', (self.d / 'o' / 'network_mermaid.md').read_text())


class Identity(unittest.TestCase):
    def works(self, *specs):
        R = []
        for i, (src, doi, title, au, yr) in enumerate(specs):
            r = lit.rec(src, 'f.json', f'[{i}]', doi=doi, title=title, authors=[au], year=yr)
            r['rid'] = f'R{i}'
            R.append(r)
        return lit.dedup(R, set())

    def test_versions_linked_homonyms_flagged_notices(self):
        W = self.works(('crossref', '10.1101/2020.01.01.1', 'Deep learning for detecting cats in camera trap images: a preprint', 'Doe, Jane', 2020),
                       ('crossref', '10.1234/journal.5', 'Deep learning for detecting cats in camera trap images', 'Doe J', 2021),
                       ('crossref', '10.5555/other.9', 'Deep learning for detecting cats in camera trap images', 'Smith, Ann', 2012),
                       ('crossref', '10.1234/err.1', 'Correction to: Deep learning for detecting cats', 'Doe, Jane', 2021))
        by = {w['doi']: w for w in W}
        pre = by['10.1101/2020.01.01.1']
        self.assertTrue(pre['is_preprint'])
        self.assertIn('10.1234/journal.5', [v['other'] for v in pre['version_evidence']])
        self.assertIn('10.5555/other.9', [v['other'] for v in by['10.1234/journal.5']['same_title_different_work']])
        self.assertEqual(by['10.1234/err.1']['is_notice'], 'correction')
        self.assertEqual(len(W), 4)                                  # linked or flagged, never merged

    def test_reference_entry_does_not_create_conflicts(self):
        R = [lit.rec('crossref', 'a.json', 'message', doi='10.1234/x', title='A long enough title for matching', authors=['Doe, J'], year=2020, venue='Journal of Things'),
             lit.rec('crossref_reference', 'b.json', 'message.reference[3]', doi='10.1234/X', title='', authors=['Doe'], year=2019, venue='J Thing')]
        for i, r in enumerate(R):
            r['rid'] = f'R{i}'
        W = lit.dedup(R, set())
        self.assertEqual(len(W), 1)
        self.assertEqual(W[0]['conflicts'], [])
        self.assertFalse(W[0]['reference_only'])


class Graph(unittest.TestCase):
    def g(self, edges):
        return citegraph.G([{'from': a, 'to': b, 'from_known': True, 'to_known': True, 'file': 'e.csv', 'pointer': f'row {i}'} for i, (a, b) in enumerate(edges)])

    def test_cocitation_and_coupling(self):
        # S and X are cited by A and B (co-citation); S and Y both cite R1 and R2 (coupling); Z cites S (direct: excluded)
        g = self.g([('W1', 'W0'), ('W2', 'W0'), ('W1', 'W9'), ('W2', 'W9'), ('W0', 'W5'), ('W0', 'W6'), ('W7', 'W5'), ('W7', 'W6'), ('W8', 'W0')])
        rel = {x['node']: x for x in citegraph.related(g, ['W0'])}
        self.assertEqual(rel['W9']['signals']['co_citation'][0]['n'], 2)
        self.assertEqual(rel['W7']['signals']['coupling'][0]['n'], 2)
        self.assertNotIn('W8', rel)

    def test_stop_rule_and_pruning(self):
        g = self.g([('W0', f'W{i}') for i in range(1, 6)] + [('W1', f'W{i}') for i in range(10, 20)])
        seen, hops, stop = citegraph.hop_expand(g, ['W0'], depth=3, max_per_hop=4)
        self.assertEqual(hops[0]['kept'], 5)                          # level 1: all kept
        self.assertEqual((hops[1]['reached'], hops[1]['kept']), (10, 4))
        self.assertIn('没有新的文献', stop)


if __name__ == '__main__':
    unittest.main()
