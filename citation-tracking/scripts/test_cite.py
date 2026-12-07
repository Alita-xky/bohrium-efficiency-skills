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
        cls.r = lit.unpack(json.loads((cls.d / 'o' / 'result.json').read_text()))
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

    def test_written_file_puts_contract_first_once(self):
        raw = json.loads((self.d / 'o' / 'result.json').read_text())
        contract = [k for k in json.loads((EX / 'input' / 'case.json').read_text())['output_contract'] if k != 'status']
        self.assertEqual(list(raw)[:2 + len(contract)], ['case_id', 'status'] + contract)   # the case's fields first, in its order
        self.assertEqual(raw['results'][0]['full_record'], 'expanded_set[0]')                  # short index; full record written once
        self.assertNotIn('score_parts', raw['expanded_set'][0])                                 # no scoring internals per paper
        self.assertLessEqual(len(raw['expanded_set'][0]['sources']), 3)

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


class Inputs(unittest.TestCase):
    """the shapes a 'retained reference graph' or a publisher response can take"""
    @classmethod
    def setUpClass(cls):
        d = cls.d = Path(tempfile.mkdtemp(prefix='cite-in-'))
        m = d / 'm'; m.mkdir()
        # node-link graph with private node ids; one edge typed cited_by (reversed)
        (m / 'graph.json').write_text(json.dumps({'nodes': [
            {'id': 'n1', 'doi': '10.1000/seed.1', 'title': 'A seed paper about graph tracing methods', 'year': 2020, 'authors': 'Lee, A'},
            {'id': 'n2', 'title': 'An older method paper on citation graphs', 'year': 2015, 'authors': 'Kim, B'},
            {'id': 'n3', 'doi': '10.1000/follow.3', 'title': 'A follow-up that extends graph tracing', 'year': 2022, 'authors': 'Wu, C'}],
            'links': [{'source': 'n1', 'target': 'n2'}, {'source': 'n1', 'target': 'n3', 'type': 'cited_by'}]}))
        # edge table with unusual column names
        (m / 'extra_edges.csv').write_text('src,dst\n10.1000/follow.3,10.1000/other.4\n')
        # publisher page with citation_reference tags
        (m / 'page.html').write_text('<html><head><meta name="citation_title" content="A seed paper about graph tracing methods">'
                                     '<meta name="citation_doi" content="10.1000/seed.1">'
                                     '<meta name="citation_reference" content="citation_title=Datasets for tracing; citation_author=Park; citation_year=2018; citation_doi=10.1000/data.5">'
                                     '</head></html>')
        # Semantic Scholar references of the seed, named by DOI in the file name, with intents
        (m / '10.1000_seed.1.json').write_text(json.dumps({'data': [{'citedPaper': {'paperId': 'a' * 40, 'title': 'An older method paper on citation graphs', 'year': 2015,
                                                                                  'externalIds': {}, 'authors': [{'name': 'B. Kim'}]}, 'intents': ['methodology'], 'contexts': ['we follow Kim']}]}))
        (m / 'openalex.json').write_text(json.dumps({'results': [{'id': 'https://openalex.org/W2741809807', 'doi': 'https://doi.org/10.1000/oa.6', 'title': 'OpenAlex work citing the follow-up',
                                                                 'publication_year': 2023, 'authorships': [], 'referenced_works': ['https://openalex.org/W2963403868']},
                                                                {'id': 'https://openalex.org/W2963403868', 'doi': 'https://doi.org/10.1000/follow.3', 'title': 'A follow-up that extends graph tracing',
                                                                 'publication_year': 2022, 'authorships': [], 'referenced_works': []}]}))
        case = {'case_id': 'inputs-1', 'task': '以《A seed paper about graph tracing methods》为种子追踪引用。', 'materials': sorted(p.name for p in m.iterdir()),
                'output_contract': {'expanded_set': 'papers', 'status': 'status'}}
        (m / 'case.json').write_text(json.dumps(case, ensure_ascii=False))
        L = ['--case', str(m / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
        lit.main(L + ['start'])
        lit.main(L + ['trace', '--depth', '2'])
        cls.works = {w['doi']: w for w in json.loads((d / 'w' / 'works.json').read_text()) if w['doi']}
        cls.graph = json.loads((d / 'w' / 'graph.json').read_text())
        cls.seeds = json.loads((d / 'w' / 'seeds.json').read_text())
        cls.L = L

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def known(self, a, b):
        W = {w['wid']: d for d, w in self.works.items()}
        return any(W.get(e['from']) == a and W.get(e['to']) == b for e in self.graph)

    def test_seed_found_by_title(self):
        self.assertEqual(len(self.seeds), 1)

    def test_node_link_graph_with_cited_by_reversed(self):
        self.assertTrue(self.known('10.1000/follow.3', '10.1000/seed.1'))   # 'n1 cited_by n3' = n3 cites n1

    def test_other_shapes_give_edges(self):
        fw = self.works['10.1000/follow.3']['wid']
        self.assertTrue(any(e['from'] == fw and e['to'] == '10.1000/other.4' for e in self.graph))   # src,dst table (other.4 has no record: DOI node)
        self.assertTrue(self.known('10.1000/seed.1', '10.1000/data.5'))      # citation_reference meta
        self.assertTrue(self.known('10.1000/oa.6', '10.1000/follow.3'))      # OpenAlex referenced_works
        ctx = [e.get('context') for e in self.graph if e.get('context') and e['context'].get('intents')]
        self.assertEqual(ctx[0]['intents'], ['methodology'])                 # S2 intent kept on the edge

    def test_final_list_is_judged_only_and_grouped(self):
        seed = self.seeds[0]
        follow = self.works['10.1000/follow.3']['wid']
        (self.d / 'j.json').write_text(json.dumps([{'wid': follow, 'decision': 'include', 'reason': 'extends the seed'}]))
        lit.main(self.L + ['result', '--judgments', str(self.d / 'j.json'), '--final'])
        r = lit.unpack(json.loads((self.d / 'o' / 'result.json').read_text()))
        r['results'] = lit.file_results(r)
        self.assertEqual(r['results'][0]['doi'], '10.1000/follow.3')                 # judged first
        self.assertTrue(all(x['decision'] == 'unjudged' for x in r['results'][1:]))  # then labelled fill
        self.assertTrue(all(x['title'] and not x['title'].startswith('10.') for x in r['results']))   # never a bare DOI
        lit.main(self.L + ['result', '--judgments', str(self.d / 'j.json'), '--final', '--judged-only'])
        self.assertEqual([x['doi'] for x in lit.file_results(json.loads((self.d / 'o' / 'result.json').read_text()))], ['10.1000/follow.3'])
        x = r['results'][0]
        self.assertEqual(x['relation'], '引用种子的文献（后续工作）')
        self.assertEqual(x['trace']['citing_cue']['cue'], '改进/扩展')
        self.assertIn('A follow-up that extends graph tracing', x['citation'])
        self.assertIn(x['relation'], r['by_relation'])


class EdgeColumns(unittest.TestCase):
    def test_citing_beats_source_and_words_are_not_ids(self):
        rec = {'source': 'crossref', 'citing': '10.1000/a.1', 'cited': '10.1000/b.2', 'reference': 'Some text'}
        self.assertEqual(lit.edge_keys(rec, rec), ('citing', 'cited'))
        rec2 = {'source': 'crossref', 'paper': '10.1000/a.1', 'ref': '10.1000/b.2'}
        self.assertEqual(lit.edge_keys(rec2, rec2), ('paper', 'ref'))


class Seeds(unittest.TestCase):
    def test_pmid_and_retitled_version(self):
        R = [lit.rec('europepmc', 'a.json', '[0]', doi='10.1101/2021.01.01.1', pmid='34449189', title='Graph tracing finds hidden sources in citation networks', authors=['Lee A'], year=2021),
             lit.rec('crossref', 'b.json', '[0]', doi='10.1000/j.2', title='Graph tracing finds hidden sources in large citation networks of biomedicine', authors=['Lee, Ann'], year=2022)]
        for i, r in enumerate(R):
            r['rid'] = f'R{i}'
        W = lit.dedup(R, set())
        wid, how = lit.resolve_seed('PMID: 34449189', W)
        self.assertEqual(how, 'PMID')
        pre = next(w for w in W if w['doi'].startswith('10.1101'))
        self.assertIn('10.1000/j.2', pre['versions'])
        self.assertIn('同文不同名', json.dumps(pre['version_evidence'], ensure_ascii=False))


class Errors(unittest.TestCase):
    """error replies (rate limit, no permission) are reported as missing data, and result.json survives a crash"""
    def test_error_replies_are_not_data(self):
        self.assertTrue(lit.api_error({'status': 'failed', 'message-type': 'validation-failure', 'message': [{'message': 'bad filter'}]}))
        self.assertTrue(lit.api_error({'message': 'Too Many Requests. Please wait and try again', 'code': '429'}))
        self.assertTrue(lit.api_error({'error': 'Forbidden', 'status': 403}))
        self.assertIsNone(lit.api_error({'status': 'ok', 'message-type': 'work', 'message': {'DOI': '10.1/x', 'title': ['T']}}))
        self.assertIsNone(lit.api_error({'version': '6.9', 'hitCount': 0, 'resultList': {'result': []}}))
        self.assertTrue(lit.text_error('<html><head><title>429 Too Many Requests</title></head><body>rate limited</body></html>'))
        self.assertTrue(lit.text_error('<html><head><title>Access Denied</title></head><body>You do not have permission</body></html>'))
        self.assertIsNone(lit.text_error('# Notes\n' + 'The EuropePMC endpoint has a rate limit; we saved every reply. ' * 80))
        self.assertIsNone(lit.text_error('<html><head><meta name="citation_title" content="A paper"></head></html>'))

    def test_case_with_error_replies_is_partial_and_says_why(self):
        d = Path(tempfile.mkdtemp(prefix='cite-err-'))
        try:
            m = d / 'm'; m.mkdir()
            (m / 'crossref_work_seed.json').write_text(json.dumps({'status': 'ok', 'message': {'DOI': '10.1000/seed.1', 'title': ['A seed paper about graph tracing'], 'issued': {'date-parts': [[2020]]},
                                                                                         'author': [{'family': 'Lee', 'given': 'A'}], 'reference': [{'key': 'r1', 'DOI': '10.1000/old.2', 'article-title': 'An older method', 'year': '2015'}]}}))
            (m / 'europepmc_citations_seed.json').write_text(json.dumps({'errCode': 429, 'errMsg': 'Too many requests'}))
            (m / 'publisher_page.html').write_text('<html><head><title>403 Forbidden</title></head><body>Access denied</body></html>')
            case = {'case_id': 'err-1', 'task': '以 10.1000/seed.1 为种子追踪引用。', 'materials': sorted(p.name for p in m.iterdir()),
                    'output_contract': {'expanded_set': 'papers', 'status_notes': 'errors', 'status': 'status'}}
            (m / 'case.json').write_text(json.dumps(case, ensure_ascii=False))
            L = ['--case', str(m / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
            lit.main(L + ['start']); lit.main(L + ['trace', '--depth', '2'])
            (d / 'j.json').write_text(json.dumps([{'doi': '10.1000/old.2', 'decision': 'include', 'reason': 'method source'}]))
            lit.main(L + ['result', '--judgments', str(d / 'j.json'), '--final'])
            r = lit.unpack(json.loads((d / 'o' / 'result.json').read_text()))
            self.assertEqual(r['status'], 'partial')
            kinds = {i['file']: i['kind'] for i in r['sources_used']}
            self.assertEqual(kinds['europepmc_citations_seed.json'], 'api_error')
            self.assertEqual(kinds['publisher_page.html'], 'api_error')
            self.assertTrue(any('europepmc_citations_seed.json' in u for u in r['uncertainty']))
            self.assertTrue(any('10.1000/old.2' == x['doi'] for x in r['results']))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_result_survives_a_crash(self):
        d = Path(tempfile.mkdtemp(prefix='cite-crash-'))
        real = lit._build_result
        try:
            def boom(*a, **k):
                raise KeyError('rank')
            lit._build_result = boom
            res = lit.build_result({'changes': []} if False else type('S', (), {'get': lambda self, k, d=None: d})(), {'case_id': 'c1', 'output_contract': {'citation_edges': 'x', 'status': 'y'}}, d)
            r = lit.unpack(json.loads((d / 'result.json').read_text()))
            self.assertEqual((r['case_id'], r['status']), ('c1', 'partial'))
            self.assertIn('citation_edges', r)
            self.assertIn('KeyError', r['status_notes'][0])
            self.assertEqual(res['status'], 'partial')
        finally:
            lit._build_result = real
            shutil.rmtree(d, ignore_errors=True)


class CaseShapes(unittest.TestCase):
    """contract fields named in Chinese, a seed given as its own case field, the edges listed inside result.json"""
    def test_chinese_contract_and_seed_field(self):
        d = Path(tempfile.mkdtemp(prefix='cite-zh-'))
        try:
            m = d / 'm'; shutil.copytree(EX / 'input', m)
            case = json.loads((m / 'case.json').read_text())
            case['task'] = '从种子论文出发做前后向追踪，找出关联文献。'
            case['seed'] = {'title': 'Empagliflozin in Heart Failure with a Preserved Ejection Fraction', 'doi': SEED}
            case['output_contract'] = {'检索结果': '候选文献及来源定位', '证据记录': '追踪依据', '引用边': '每条边的来源', '关联文献': '共被引/耦合',
                                       '证据路径': '逐跳', '去重与身份合并': '合并证据', '状态说明': '空结果、冲突、权限', '遗漏说明': '未覆盖', 'part_x': 'the expansion levels and stop rule'}
            (m / 'case.json').write_text(json.dumps(case, ensure_ascii=False))
            L = ['--case', str(m / 'case.json'), '--work', str(d / 'w'), '--out', str(d / 'o')]
            lit.main(L + ['start']); lit.main(L + ['trace', '--depth', '2', '--alias', f'MED:34449189={SEED}'])
            lit.main(L + ['result'])
            r = lit.unpack(json.loads((d / 'o' / 'result.json').read_text()))
            self.assertEqual(r['expansion']['seeds'][0], SEED)
            cm = r['contract_map']
            self.assertNotIn('not produced', cm.values(), cm)
            self.assertEqual((cm['检索结果'], cm['引用边'], cm['证据路径'], cm['去重与身份合并'], cm['状态说明'], cm['遗漏说明'], cm['part_x']),
                             ('= results', '= edges', '= paths', '= identity', '= status_notes', '= uncertainty', '= expansion'))
            E = r['edges']['in_delivered_set']
            self.assertTrue(E and all(e['source_file'] and e['source_pointer'] for e in E))
            self.assertTrue(any(e['citing'] == SEED for e in E))
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
