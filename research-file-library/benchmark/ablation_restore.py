#!/usr/bin/env python3
"""Ablation without a model: which rule should pick the file when a library is repaired?
Random small libraries (12 documents each) are damaged: file lost, replaced by older content, cut short, moved, or fine. Three dated backup
folders hold candidates with the right file name; the right content is in one of them, in two, or in none.
 recorded_hash  the skill (rfl.py auto, read from the library it delivers)
 newest_backup  a missing or changed file comes from the newest backup with that name (changed = hash differs)
 any_same_name  a missing file comes from the first backup with that name; a file that is in place is trusted
 in_place_only  the library is copied as it stands
 hash_missing_for_a_third   the skill again, with the recorded hash deleted for every third document: what the rule is worth without its evidence
Every document ends as: right content / wrong content delivered as the document / not delivered, or delivered with a status that says it is unconfirmed.
The recorded hash also defines what is right here, so the first rule cannot be wrong if it is implemented correctly: the numbers show what the other rules cost.
With --git REPO the documents are real: files of that git repository with at least two committed versions; the right content is the one at
HEAD, the older content is one of its real earlier versions. Only the damage is simulated.
usage: python3 ablation_restore.py [LIBRARIES=40] [SEED=7] [--git REPO] [--csv OUT.csv]"""
import contextlib, csv, hashlib, io, json, random, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import rfl

if [a for a in sys.argv[1:] if a.startswith('--') and a not in ('--git', '--csv')]:
    sys.exit(__doc__)
args = [a for a in sys.argv[1:] if a.isdigit()]
N, SEED = int(args[0]) if args else 40, int(args[1]) if len(args) > 1 else 7
sha = lambda b: hashlib.sha256(b).hexdigest()
B = ['backup/2023-03', 'backup/2023-09', 'backup/2024-02']


def history(repo):
    """path -> contents, newest first, for every file at HEAD with at least two different committed versions"""
    git = lambda *a: subprocess.run(['git', '-C', repo, *a], capture_output=True, check=True).stdout
    out = {}
    for path in git('ls-tree', '-r', '--name-only', '-z', 'HEAD').decode().split('\0')[:-1]:
        seen = []
        for c in git('log', '--format=%H', '--', path).decode().split()[:8]:
            try:
                b = git('show', f'{c}:{path}')
            except subprocess.CalledProcessError:       # deleted in that commit
                continue
            if b not in seen:
                seen.append(b)
        if len(seen) > 1 and len(seen[0]) > 200:
            out[path] = seen
    return out


REAL = history(sys.argv[sys.argv.index('--git') + 1]) if '--git' in sys.argv else {}


def library(rng, root):
    """files on disk, the registered documents, and for each one the right content and whether it can be recovered"""
    docs, disk, truth = [], {}, {}
    real = rng.sample(sorted(REAL), 12) if REAL else []
    for n in range(12):
        ext = rng.choice(['csv', 'md', 'json'])
        path, did = f'library/{rng.choice(["data", "notes", "reports"])}/item_{n:02d}.{ext}', f'ITEM-{n:02d}'
        body = lambda salt: {'csv': 'sample,value\n' + ''.join(f'S{i},{rng.randint(100, 999) / 10}\n' for i in range(6)),
                             'md': f'# Item {n}\n\n{salt} run, mean {rng.randint(100, 999) / 10} units over {rng.randint(3, 9)} samples.\n',
                             'json': json.dumps({'item': n, 'note': salt, 'value': rng.randint(1000, 9999)}, indent=1) + '\n'}[ext].encode()
        good, old = body('final'), body('first')
        if REAL:
            src = Path(real[n])
            good, old = REAL[real[n]][0], rng.choice(REAL[real[n]][1:])
            path = f'library/{src.parts[0]}/{n:02d}_{src.name}'
        cut = good[:max(8, len(good) // 2)]
        state = rng.choice(['fine', 'fine', 'lost', 'lost', 'replaced', 'replaced', 'cut', 'moved'])
        holders = rng.choice([[0], [1], [1], [2], [0, 1], []]) if state in ('lost', 'replaced', 'cut') else []
        name = Path(path).name
        if state in ('lost', 'replaced', 'cut'):
            for i, b in enumerate(B):
                if i in holders:
                    disk[f'{b}/{name}'] = good
                elif rng.random() < 0.6:
                    disk[f'{b}/{name}'] = cut if i == 2 else old
        if state == 'moved':
            disk[f'library/unsorted/{name}'] = good
        elif state != 'lost':
            disk[path] = {'fine': good, 'replaced': old, 'cut': cut}[state]
        docs.append({'doc_id': did, 'path': path, 'title': f'Item {n}'})
        truth[did] = {'path': path, 'sha256': sha(good), 'state': state, 'recoverable': state in ('fine', 'moved') or bool(holders)}
    disk['library/index.csv'] = ('doc_id,path,sha256,title\n' + ''.join(f'{d["doc_id"]},{d["path"]},{truth[d["doc_id"]]["sha256"]},{d["title"]}\n' for d in docs)).encode()
    for k, b in disk.items():
        p = root / 'in/files' / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    case = {'case_id': 'ablation', 'task': 'Repair the library under files/library: restore lost or changed files, verify every recorded sha256, rebuild the index.', 'materials': ['files'], 'documents': docs,
            'work_order': [{'op_id': 'W1', 'action': 'verify', 'target': 'all'}, {'op_id': 'W2', 'action': 'rebuild_index'}],
            'output_contract': {'library_index': 'one record per document', 'operations': 'one record per work-order item', 'unresolved': 'what could not be repaired'}}
    (root / 'in/case.json').write_text(json.dumps(case, indent=1), encoding='utf-8')
    (root / 'in/task.md').write_text(case['task'], encoding='utf-8')
    return disk, truth


def skill(root, disk, truth, run='1'):
    io_args = ['--case', str(root / 'in/case.json'), '--work', str(root / run / 'work'), '--out', str(root / run / 'output')]
    with contextlib.redirect_stdout(io.StringIO()):
        rfl.main(io_args + ['auto'])
    res = json.loads((root / run / 'output/result.json').read_text(encoding='utf-8'))
    state, got = {x['doc_id']: x['status'] for x in res['library_index']}, {}
    for did, t in truth.items():
        p = root / run / 'output' / t['path']
        got[did] = (sha(p.read_bytes()) if p.is_file() else 'absent', state[did] not in ('ok', 'restored_content', 'restored_missing', 'moved'))
    return got


def skill_partly_blind(root, disk, truth):
    ix = root / 'in/files/library/index.csv'
    lines = ix.read_text(encoding='utf-8').splitlines()
    ix.write_text('\n'.join(l if n % 3 else ','.join([*l.split(',')[:2], '', l.split(',')[3]]) for n, l in enumerate(lines, 2)) + '\n', encoding='utf-8')
    return skill(root, disk, truth, '2')


def rule(name):
    def run(root, disk, truth):
        got = {}
        for did, t in truth.items():
            here, base = disk.get(t['path']), Path(t['path']).name
            copies = [disk[f'{b}/{base}'] for b in B if f'{b}/{base}' in disk]
            if name == 'newest_backup' and (here is None or sha(here) != t['sha256']):
                here = copies[-1] if copies else here
            if name == 'any_same_name' and here is None:
                here = copies[0] if copies else disk.get(f'library/unsorted/{base}')
            got[did] = (sha(here) if here is not None else 'absent', False)
        return got
    return run


ARMS = {'recorded_hash': skill, 'newest_backup': rule('newest_backup'), 'any_same_name': rule('any_same_name'), 'in_place_only': rule('in_place_only'), 'hash_missing_for_a_third': skill_partly_blind}
count = {a: Counter() for a in ARMS}
for i in range(N):
    with tempfile.TemporaryDirectory() as d:
        disk, truth = library(random.Random(SEED * 1000 + i), Path(d))
        for a, f in ARMS.items():
            for did, (g, flagged) in f(Path(d), disk, truth).items():
                ok = g == truth[did]['sha256']
                count[a]['right' if ok else 'reported' if flagged or g == 'absent' else 'wrong'] += 1
                count[a]['recoverable'] += truth[did]['recoverable']
                count[a]['recovered'] += ok and truth[did]['recoverable']
rows = [{'files': f'real ({len(REAL)} files with {sum(map(len, REAL.values()))} versions to draw from)' if REAL else 'synthetic', 'rule': a, 'documents': N * 12, 'right_content': c['right'], 'wrong_content_delivered_as_the_document': c['wrong'], 'reported_or_absent': c['reported'],
         'recoverable': c['recoverable'], 'recovered': c['recovered'], 'recovered_percent': round(100 * c['recovered'] / c['recoverable'], 1)} for a, c in count.items()]
for r in rows:
    print(r)
if '--csv' in sys.argv:
    with open(sys.argv[sys.argv.index('--csv') + 1], 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
