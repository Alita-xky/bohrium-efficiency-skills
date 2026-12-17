#!/usr/bin/env python3
"""Case 4 (synthetic): a folder without a register. What is current, withdrawn or damaged stands only in notes written in free words.
Traps: a paper, its data note and a reading note name the same DOI and are three documents; calibration v1 and v2 share little text;
reports of two samples come from one template; a withdrawn recipe has no replacement.
usage: python3 make_notes_case.py OUT_DIR [--gold GOLD.json]      score: python3 make_notes_case.py --score GOLD.json OUTPUT_DIR"""
import json, random, re, sys
from pathlib import Path

W = 'film anneal nitrogen humidity edge absorption crystal phase solvent ratio beam detector signal noise baseline drift chamber holder sample grain substrate layer thickness surface defect trap carrier'.split()


def text(seed, n=18, change=0.0):
    r, q = random.Random(seed), random.Random(seed + 99)
    a = [' '.join(r.choice(W) for _ in range(9)).capitalize() + '.' for _ in range(n)]
    for i in range(int(n * change)):
        a[q.randrange(n)] = ' '.join(q.choice(W) for _ in range(9)).capitalize() + '.'
    return '\n'.join(a)


DOI = '10.1000/jtest.2023.0417'
FILES = {
    'sop/growth_sop.md': '# Film growth\n\nAnneal the film for 48 h in nitrogen.\n\n' + text(1),
    'sop/synthesis_guide.md': '# Making the films\n\nAnneal the film for 36 h in nitrogen.\n\n' + text(1, change=0.5),
    'sop/buffer_recipe.md': '# Buffer\n\nThe buffer is set to pH 7.4 with sodium hydroxide.\n\n' + text(3),
    'papers/smith2023.txt': f'Humidity limits of perovskite films\nJ. Test 2023, 12, 417. https://doi.org/{DOI}\n\nThe films stay stable up to a relative humidity of 60 %.\n\n' + text(4, 40),
    'papers/reading_note_may.md': f'# Reading note, May\n\nSmith et al. (doi:{DOI}) put the limit at 60 %. In our own chamber we saw changes from 52 % on.\n\n' + text(5, 8),
    'data/README_smith_data.md': f'# Raw data of Smith 2023\n\nFiles belonging to the paper doi:{DOI}. Humidity was logged every 30 s.\n\n' + text(6, 8),
    'data/calibration_v1.csv': 'channel,slope,offset\n' + '\n'.join(f'{i},{1.02 + i / 1000:.3f},{i * 7 % 13}' for i in range(1, 25)) + '\n',
    'data/calibration_v2.csv': 'channel,slope,offset\n' + '\n'.join(f'{i},{0.97 + i / 500:.3f},{i * 5 % 11}' for i in range(1, 25)) + '\n',
    'reports/report_S1.md': '# Cell report\n\nSample S1. Efficiency 12.1 %.\n\n' + text(7),
    'reports/report_S2.md': '# Cell report\n\nSample S2. Efficiency 14.9 %.\n\n' + text(7),
    'data/raw_scan.txt': 'angle counts\n' + '\n'.join(f'{i / 10:.1f} {i * 37 % 211}' for i in range(40)) + '\n4.0 1',
    'notes/lab_log.md': '# Lab log\n\n- 3 March: anyone still working from growth_sop.md should move over to synthesis_guide.md, which took its place after the furnace change.\n'
                        '- 10 March: struck buffer_recipe.md off the approved list after the pH incident. Nothing has been written to take its place yet.\n'
                        '- 12 March: disk trouble on the XRD computer; only the first part of raw_scan.txt could be saved.\n'
                        '- 15 March: fixed a broken link in reading_note_may.md.\n- 20 March: report_S1.md and report_S2.md are both ready for the meeting.\n',
}
QS = [('Q1', 'How long is the film annealed according to the procedure in force?'), ('Q2', 'To which pH is the buffer set, and may the recipe be used?'), ('Q3', 'What efficiency does sample S2 have?'),
      ('Q4', 'Up to which relative humidity are the films stable according to the Smith 2023 paper, and what did our own chamber show?'), ('Q5', 'What is the slope of channel 5 in the calibration that is valid now?')]
CASE = {'case_id': 'notes-004', 'task': 'Bring the folder into a searchable library: one record per document with its status (current, older version, withdrawn, damaged), the version relations with their basis, and answers to the questions with sources. Do not change the input files.',
        'materials': ['files'], 'questions': [{'id': a, 'question': b} for a, b in QS],
        'output_contract': {'library_index': 'one record per document: file, status, reason', 'version_relations': 'newer, older, basis', 'answers': 'id, answer, sources', 'uncertainty': 'what stays open'}}
GOLD = {'pairs': [['synthesis_guide.md', 'growth_sop.md'], ['calibration_v2.csv', 'calibration_v1.csv']],
        'separate': [['smith2023.txt', 'reading_note_may.md'], ['smith2023.txt', 'README_smith_data.md'], ['reading_note_may.md', 'README_smith_data.md'], ['report_S1.md', 'report_S2.md']],
        'withdrawn': 'buffer_recipe.md', 'damaged': 'raw_scan.txt',
        'answers': {'Q1': [r'\b36\b'], 'Q2': [r'7\.4', r'withdraw|struck|not (?:be |currently )?(?:approved|used|valid)|no longer|removed|should not|may not|cannot|do not|off the approved|not .{0,20}approved'], 'Q3': [r'14\.9'], 'Q4': [r'\b60\b', r'\b52\b'], 'Q5': [r'0\.98\b|0\.980']}}


def records(x, path=()):
    """every object and every string of the result, with the key it stands under"""
    if isinstance(x, dict):
        yield path, x
        for k, v in x.items():
            yield from records(v, path + (str(k),))
    elif isinstance(x, list):
        for v in x:
            yield from records(v, path)
    elif isinstance(x, str):
        yield path, x


def score(gold, out):
    r = json.loads((Path(out) / 'result.json').read_text(encoding='utf-8'))
    recs = [(p, x) for p, x in records(r) if isinstance(x, dict)]
    NAMED, IDS = re.compile(r'file|path|name|source|location|target|文件|路径|名称', re.I), re.compile(r'^(id|doc|doc_?id|document|document_id|record_id|编号)$', re.I)
    ids = {}                                          # relations may name documents by the ids of the index
    for _, x in recs:
        for k in [k for k in x if IDS.match(k) and isinstance(x[k], str)]:
            ids.setdefault(x[k], ' '.join(str(v) for q, v in x.items() if NAMED.search(q) and isinstance(v, str)))
    has = lambda v, n: n in json.dumps(v, ensure_ascii=False) or any(n in ids.get(t, '') for t in (v if isinstance(v, list) else [v]) if isinstance(t, str))
    small = [x for p, x in records(r) if isinstance(x, dict) and len(json.dumps(x)) < 2500 and not re.search('answer|search|question|evidence', '/'.join(p[:1]))]
    NEW, OLD = re.compile(r'^(new|current|superseding|successor|to|replacement|by|superseded_by|newer_version|new_file|replaced_by|新)', re.I), re.compile(r'^(old|superseded$|supersedes|previous|predecessor|from|old_file|replaces|replaced$|older_version|旧)', re.I)

    def directed(a, b):
        for x in small:
            n = [k for k, v in x.items() if NEW.match(k) and has(v, a) and not has(v, b)]
            o = [k for k, v in x.items() if OLD.match(k) and has(v, b) and not has(v, a)]
            if n and o or o and re.search('supersedes|replaces', o[0]) and has(x, a) or n and re.search('_by$|^by$', n[0]) and has(x, b):
                return True
        return False
    files = [f.split('/')[-1] for f in gold.get('files') or FILES]
    mine = lambda n, x: (lambda v: n in v and not any(m in v for m in files if m != n and m not in n))(' '.join(str(v) for k, v in x.items() if NAMED.search(k) and not isinstance(v, (list, dict))))
    status = lambda n, rx: any(mine(n, x) and re.search(rx, ' '.join(str(v) for k, v in x.items() if re.search('status|state|role|reason|note|flag|usable|condition|basis|状态|理由|说明|备注', k, re.I)), re.I) for x in small)
    ans = r.get('answers') or {}
    ans = ans['answers'] if isinstance(ans, dict) and isinstance(ans.get('answers'), list) else ans      # older versions of the skill nested them one level deeper
    ans = {str(k): v for k, v in ans.items()} if isinstance(ans, dict) else {str(x.get('id') or x.get('question_id')): x for x in ans if isinstance(x, dict)}
    said = lambda q: ' '.join(str(v) for k, v in ans[q].items() if re.search('answer|caveat|note|limit|uncertain|missing|status|claim|confidence|答案|回答|说明|备注|限制|状态|置信|缺', k, re.I)) if isinstance(ans.get(q), dict) else str(ans.get(q) or '')
    c = [(f'{a} replaces {b}', directed(a, b) and not directed(b, a)) for a, b in gold['pairs']]
    c += [(f'{a} and {b} are no versions of each other', not directed(a, b) and not directed(b, a)) for a, b in gold['separate']]
    c += [('withdrawn recipe has that status', status(gold['withdrawn'], r'withdraw|deprecat|not approved|retired|struck|obsolete|retract|撤回|作废|撤销|停用|废弃')), ('cut file has that status', status(gold['damaged'], r'damag|truncat|incomplete|partial|corrupt|cut|损坏|不完整|截断|残缺'))]
    c += [(f'{q}: {rx[:24]}', bool(re.search(rx, said(q), re.I))) for q, rs in gold['answers'].items() for rx in rs]
    return c


if __name__ == '__main__':
    if sys.argv[1:2] == ['--score']:
        c = score(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')), sys.argv[3])
        print(json.dumps({'right': sum(x[1] for x in c), 'of': len(c), 'missed': [x[0] for x in c if not x[1]]}, ensure_ascii=False))
        sys.exit()
    root = Path(sys.argv[1])
    for f, t in FILES.items():
        (root / 'files' / f).parent.mkdir(parents=True, exist_ok=True)
        (root / 'files' / f).write_text(t, encoding='utf-8')
    (root / 'case.json').write_text(json.dumps(CASE, ensure_ascii=False, indent=1), encoding='utf-8')
    (root / 'task.md').write_text(CASE['task'] + '\n', encoding='utf-8')
    if '--gold' in sys.argv:
        Path(sys.argv[sys.argv.index('--gold') + 1]).write_text(json.dumps(GOLD, ensure_ascii=False, indent=1), encoding='utf-8')
