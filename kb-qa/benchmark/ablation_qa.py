#!/usr/bin/env python3
"""Two tests without a model.
1. retrieval ablation: a synthetic library of protocols. Each has an old and a current version that differ only in their numbers, some current
   versions lie in three identical copies, and some questions name a protocol by a short name that only the case defines. For every question:
   is the first passage the right paragraph of the current version, and how many different passages are among the first five?
   Arms: everything on; without headings as context; without version weights; without folding identical copies; without the
   case's short names.
2. fault injection: correct answers with citations get one error each; does `answer` report it? Also: how often is a correct answer reported?
The questions use the words of the text, so this measures versions, copies, short names and the checker, not the understanding of paraphrases.
usage: python3 ablation_qa.py [PROTOCOLS=40] [SEED=7] [--csv OUT.csv]"""
import contextlib, copy, csv, io, json, random, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import kbqa
import rfl

if [a for a in sys.argv[1:] if a.startswith('--') and a not in ('--csv',)]:
    sys.exit(__doc__)
args = [a for a in sys.argv[1:] if a.isdigit()]
N, SEED = int(args[0]) if args else 40, int(args[1]) if len(args) > 1 else 7
rng = random.Random(SEED)
A1 = ['perovskite', 'graphene', 'cellulose', 'zeolite', 'lipid', 'titania', 'polymer', 'enzyme', 'silica', 'ferrite']
A2 = ['film casting', 'particle synthesis', 'membrane drying', 'powder milling', 'fibre spinning', 'crystal growth', 'surface coating', 'gel ageing']
STEPS = [('annealing temperature', 'The annealing temperature is {} °C on the hot plate.'), ('stirring time', 'Continue for a stirring time of {} min in the closed vessel.'),
         ('solvent volume', 'The solvent volume is {} mL per batch, added slowly.'), ('rotation speed', 'Set the rotation speed to {} rpm before the sample is loaded.')]
names = rng.sample([f'{a} {b}' for a in A1 for b in A2], N)


def build(root):
    docs, notes, alias, qs = [], [], {}, []
    for n, name in enumerate(names):
        old, new = ({k: rng.randint(11, 990) for k, _ in STEPS} for _ in range(2))
        stem = name.replace(' ', '_')
        for v, val in ((1, old), (2, new)):
            text = f'# Protocol for {name}\n\nVersion {v}.\n\n' + '\n\n'.join(t.format(val[k]) for k, t in STEPS) + '\n'
            places = [f'protocols/{stem}_v{v}.md'] + ([f'shared/{stem}_v{v}.md', f'usb_copy/{stem}_v{v}.md'] if v == 2 and n % 4 == 0 else [])
            for p in places:
                (root / 'files' / p).parent.mkdir(parents=True, exist_ok=True)
                (root / 'files' / p).write_text(text, encoding='utf-8')
            docs.append({'doc_id': f'P{n:02d}-{v}', 'path': f'protocols/{stem}_v{v}.md', 'title': f'Protocol for {name}', 'version': v})
        notes.append({'doc_id': f'P{n:02d}-2', 'supersedes': f'P{n:02d}-1', 'note': 'registered by the library manager'})
        k = rng.choice(STEPS)[0]
        short = f'recipe {chr(65 + n % 26)}{n}'
        alias[short] = f'P{n:02d}-2'
        by_alias = n % 3 == 0
        qs.append({'id': f'Q{n}', 'question': f'What is the {k} in the protocol for {name}?' if not by_alias else f'What is the {k} in {short}?', 'kind': 'short name' if by_alias else 'copies' if n % 4 == 0 else 'plain',
                   'stem': stem, 'phrase': dict(STEPS)[k].format(new[k]), 'value': new[k], 'old': old[k], 'step': k, 'name': name})
    case = {'case_id': 'ablation', 'task': 'Answer the questions from the library.', 'materials': ['files'], 'documents': docs, 'version_notes': notes, 'aliases': alias,
            'questions': [{'id': q['id'], 'question': q['question']} for q in qs], 'output_contract': {'answers': 'one per question, with citations'}}
    (root / 'case.json').write_text(json.dumps(case, indent=1), encoding='utf-8')
    (root / 'task.md').write_text(case['task'], encoding='utf-8')
    return qs


def measure(kb, qs):
    out = {}
    for q in qs:
        hits = kbqa.search(kb, q['question'], 5)[1]
        top = hits[0][2] if hits else {}
        ok = q['stem'] + '_v2' in str(top.get('path')) and q['phrase'] in str(top.get('text'))
        for k in ('all', q['kind']):
            r = out.setdefault(k, [0, 0, 0])
            r[0] += 1; r[1] += ok; r[2] += len({h[2]['text'] for h in hits})
    return {k: {'questions': n, 'first_passage_right': ok, 'different_passages_in_first_five': round(d / n, 2)} for k, (n, ok, d) in out.items()}


rows = []
with tempfile.TemporaryDirectory() as d:
    root = Path(d) / 'in'; root.mkdir()
    qs = build(root)
    io_args = ['--case', str(root / 'case.json'), '--work', str(Path(d) / 'w'), '--out', str(Path(d) / 'o')]
    with contextlib.redirect_stdout(io.StringIO()):
        kbqa.main(io_args + ['start'])
    st = json.loads((Path(d) / 'w/state.json').read_text(encoding='utf-8'))
    kb = kbqa.build_kb(st)
    flat = copy.deepcopy(kbqa.ROLE_W)
    kbqa.ROLE_W.update({k: 1.0 for k in flat}); a2 = measure(kb, qs); kbqa.ROLE_W.update(flat)
    res = {'everything on': measure(kb, qs), 'headings not used as context': measure(kbqa.build_kb(st, sections=False), qs), 'no version weights': a2, 'no folding of copies': measure(kbqa.build_kb(st, fold=False), qs), 'no short names': measure(kbqa.build_kb({**st, 'alias_map': []}), qs)}
    for arm, m in res.items():
        for kind, v in m.items():
            rows.append({'test': 'retrieval', 'arm': arm, 'kind': kind, 'n': v['questions'], 'good': v['first_passage_right'], 'note': f'{v["different_passages_in_first_five"]} different passages in the first five'})

    # ---------------------------------------------------------------- 2. errors put into correct answers
    P = kb['passages']
    pid = lambda q, v: next(p['pid'] for p in P if f'{q["stem"]}_v{v}' in p['path'] and q['step'] in p['text'])
    good = lambda q: {'id': q['id'], 'question': q['question'], 'answer': f'The {q["step"]} is {q["value"]}.', 'claims': [{'text': f'The {q["step"]} for {q["name"]} is {q["value"]}.', 'cites': [pid(q, 2)], 'quote': q['phrase']}]}

    def change(q, i):
        a, b = good(q), qs[(i + 1) % len(qs)]
        c = a['claims'][0]
        bare = {k: v for k, v in c.items() if k != 'quote'}
        other = str(q['value'] + 5)
        yield 'correct answer', a
        yield 'correct answer, no quote given', {**a, 'claims': [bare]}
        yield 'wrong number in the claim', {**a, 'claims': [{**c, 'text': c['text'].replace(str(q['value']), other)}]}
        yield 'wrong number in claim and answer, no quote', {**a, 'answer': a['answer'].replace(str(q['value']), other), 'claims': [{**bare, 'text': c['text'].replace(str(q['value']), other)}]}
        yield 'wrong number in the short answer only', {**a, 'answer': a['answer'].replace(str(q['value']), other)}
        yield 'number of the old version, cites the current one', {**a, 'answer': f'The {q["step"]} is {q["old"]}.', 'claims': [{**bare, 'text': c['text'].replace(str(q['value']), str(q['old']))}]}
        yield 'cites the old version as if current', {**a, 'answer': f'The {q["step"]} is {q["old"]}.', 'claims': [{'text': c['text'].replace(str(q['value']), str(q['old'])), 'cites': [pid(q, 1)]}]}
        yield 'quote changed by one number', {**a, 'claims': [{**c, 'quote': c['quote'].replace(str(q['value']), other)}]}
        yield 'passage id that does not exist', {**a, 'claims': [{**c, 'cites': ['F999:L1-1']}]}
        yield 'no citation', {**a, 'claims': [{k: v for k, v in c.items() if k != 'cites'}]}
        yield 'cites the same step of another protocol, no quote', {**a, 'claims': [{**bare, 'cites': [pid({**b, 'step': q['step']}, 2)]}]}
        yield 'meaning reversed, numbers kept', {**a, 'claims': [{**c, 'text': c['text'].replace(' is ', ' is not ')}]}
    tally = {}
    for i, q in enumerate(qs):
        for kind, a in change(q, i):
            lv = kbqa.check_answers(st, kb, [a])[0][0]['level']
            t = tally.setdefault(kind, [0, 0]); t[0] += 1; t[1] += lv != 'supported'
    for kind, (n, k) in tally.items():
        rows.append({'test': 'citation check', 'arm': 'reported as a problem', 'kind': kind, 'n': n, 'good': n - k if kind.startswith('correct') else k, 'note': f'{k} of {n} reported' + ('; good = not reported' if kind.startswith('correct') else '')})
for r in rows:
    print(f'{r["test"]:15} {r["arm"]:29} {r["kind"]:52} {r["good"]:>3}/{r["n"]:<3} {r["note"]}')
if '--csv' in sys.argv:
    with open(sys.argv[sys.argv.index('--csv') + 1], 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
