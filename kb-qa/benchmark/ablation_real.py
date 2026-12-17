#!/usr/bin/env python3
"""Retrieval test on real files. Documents are files of a git repository with at least two committed versions; the library holds the version at
HEAD and a real earlier version of each, registered as version 2 and version 1. A sentence with a number is taken from the current version
(one whose number changed or that is new, if there is one), the number is removed, and the sentence is asked as a question. For every
question: is the first passage that sentence in the current version? Is it among the first three? How often does the old version come first?
usage: python3 ablation_real.py REPO [LIBRARIES=15] [SEED=7] [--csv OUT.csv]"""
import contextlib, csv, io, json, random, re, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import kbqa
import rfl

repo = sys.argv[1]
args = [a for a in sys.argv[2:] if a.isdigit()]
N, SEED = int(args[0]) if args else 15, int(args[1]) if len(args) > 1 else 7
git = lambda *a: subprocess.run(['git', '-C', repo, *a], capture_output=True, check=True).stdout


def versions():
    out = {}
    for path in git('ls-tree', '-r', '--name-only', '-z', 'HEAD').decode().split('\0')[:-1]:
        if not path.endswith(('.md', '.txt')):
            continue
        seen = []
        for c in git('log', '--format=%H', '--', path).decode().split()[:12]:
            try:
                b = git('show', f'{c}:{path}')
            except subprocess.CalledProcessError:
                continue
            if b not in seen:
                seen.append(b)
        if len(seen) > 1 and len(seen[0]) > 600:
            out[path] = seen
    return out


REAL = versions()
rows, tally = [], {}
for i in range(N):
    rng = random.Random(SEED * 1000 + i)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / 'in'
        docs, notes, qs = [], [], []
        for n, path in enumerate(rng.sample(sorted(REAL), min(10, len(REAL)))):
            new, old = REAL[path][0].decode('utf-8', 'ignore'), rng.choice(REAL[path][1:]).decode('utf-8', 'ignore')
            stem = path.replace('/', '__').rsplit('.', 1)
            for v, t in ((1, old), (2, new)):
                p = root / 'files' / f'{stem[0]}_v{v}.{stem[1]}'
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(t, encoding='utf-8')
                docs.append({'doc_id': f'R{n:02d}-{v}', 'path': p.relative_to(root / 'files').as_posix(), 'title': path, 'version': v})
            notes.append({'doc_id': f'R{n:02d}-2', 'supersedes': f'R{n:02d}-1', 'note': 'order of the commits'})
            lines = [l.strip() for l in new.splitlines() if 60 < len(l.strip()) < 400 and not l.startswith(('#', '|', '```')) and re.search(r'(?<![\w.])\d{2,}(?![\w])', l)]
            changed = [l for l in lines if l not in old]
            if lines:
                l = rng.choice(changed or lines)
                num = re.search(r'(?<![\w.])\d{2,}(?:\.\d+)?', l).group(0)
                qs.append({'id': f'Q{n}', 'question': f'{Path(path).parts[0]}: ' + l.replace(num, '…'), 'line': l, 'doc': f'R{n:02d}-2', 'stem': stem[0], 'kind': 'sentence changed' if changed else 'sentence the same in both'})
        case = {'case_id': 'real', 'task': 'Answer the questions from the library.', 'materials': ['files'], 'documents': docs, 'version_notes': notes,
                'questions': [{'id': q['id'], 'question': q['question']} for q in qs], 'output_contract': {'answers': 'one per question, with citations'}}
        (root / 'case.json').write_text(json.dumps(case), encoding='utf-8')
        (root / 'task.md').write_text(case['task'], encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            kbqa.main(['--case', str(root / 'case.json'), '--work', str(Path(d) / 'w'), '--out', str(Path(d) / 'o'), 'auto'])
        st = json.loads((Path(d) / 'w/state.json').read_text(encoding='utf-8'))
        full = dict(kbqa.ROLE_W)
        for arm in ('everything on', 'no version weights', 'headings not used as context'):
            kb = kbqa.build_kb(st, sections=arm != 'headings not used as context')
            kbqa.ROLE_W.update({k: 1.0 for k in full} if arm == 'no version weights' else full)
            for q in qs:
                hits = [h[2] for h in kbqa.search(kb, q['question'], 3)[1]]
                key = re.sub(r'\s+', ' ', q['line'])[:60]
                right = [f'{q["stem"]}_v2' in str(h['path']) and key in re.sub(r'\s+', ' ', h['text']) for h in hits]
                t = tally.setdefault((arm, q['kind']), [0, 0, 0, 0])
                t[0] += 1; t[1] += right[:1] == [True]; t[2] += any(right); t[3] += bool(hits) and f'{q["stem"]}_v1' in str(hits[0]['path'])
            kbqa.ROLE_W.update(full)
for (arm, kind), (n, first, three, old) in sorted(tally.items()):
    rows.append({'arm': arm, 'kind': kind, 'questions': n, 'right_passage_first': first, 'right_passage_in_first_three': three, 'old_version_first': old})
    print(rows[-1])
if '--csv' in sys.argv:
    with open(sys.argv[sys.argv.index('--csv') + 1], 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
