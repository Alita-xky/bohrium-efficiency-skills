"""Citation-graph analytics for lit.py: multi-hop expansion with pruning and a stop rule, related work
by co-citation / bibliographic coupling / shared authors, network roles (foundational, bridge, recent),
evidence paths between two papers, and a small SVG + Mermaid drawing. Standard library only.

A directed edge a -> b means "a cites b". Every edge carries the file and position it was read from;
the same edge seen in several files keeps all of them (independent attestations)."""
import math, re
from collections import defaultdict, deque


def node_key(x):
    """works keep their id (W12); papers known only by a DOI keep 'doi:...'; text-only references are dropped"""
    if x is None:
        return None
    x = str(x)
    if re.match(r'^W\d+$', x):
        return x
    if x.startswith('10.'):
        return 'doi:' + x
    if x.startswith(('MED:', 'PMC:', 'PPR:', 'OA:', 'S2:', 'S2FILE:', 'GRAPH:')):
        return x
    return None


class G:
    def __init__(self, graph):
        self.out, self.inn = defaultdict(set), defaultdict(set)
        self.ev = defaultdict(list)
        for e in graph:
            a, b = node_key(e.get('from')), node_key(e.get('to'))
            if not a or not b or a == b:
                continue
            self.out[a].add(b)
            self.inn[b].add(a)
            self.ev[(a, b)].append({'file': e['file'], 'pointer': e['pointer']})
        self.nodes = set(self.out) | set(self.inn)

    def nbrs(self, n, direction):
        if direction == 'backward':
            return {(m, 'backward') for m in self.out.get(n, ())}
        if direction == 'forward':
            return {(m, 'forward') for m in self.inn.get(n, ())}
        return self.nbrs(n, 'backward') | self.nbrs(n, 'forward')

    def edge(self, a, b):
        """the attested edge between a and b in whichever direction, as (citing, cited, evidence)"""
        if (a, b) in self.ev:
            return a, b, self.ev[(a, b)]
        if (b, a) in self.ev:
            return b, a, self.ev[(b, a)]
        return None


def hop_expand(g, seeds, depth=2, direction='both', relevance=None, max_per_hop=40, min_relevance=None, prior=None, first_hop_cap=400):
    """breadth-first from the seeds. At every hop the new nodes are ranked by relevance to the question
    (search score when a plan exists) plus how many visited papers they are linked to; only the best
    max_per_hop continue to the next hop. Stops at the depth limit, when a hop finds nothing new, or when
    no new node reaches min_relevance. Every reached node keeps the edge(s) it was reached by."""
    relevance, prior = relevance or {}, prior or {}
    seen = {s: {'hop': 0, 'via': []} for s in seeds}
    frontier, hops, stop = list(seeds), [], None
    for d in range(1, depth + 1):
        cand = defaultdict(list)
        for n in frontier:
            for m, how in g.nbrs(n, direction):
                if m in seen:
                    continue
                a, b, ev = g.edge(n, m)
                cand[m].append({'from': n, 'direction': how, 'citing': a, 'cited': b, 'evidence': ev})
        if not cand:
            stop = f'第 {d} 层没有新的文献'
            break
        support = {m: len({v['from'] for v in vs}) for m, vs in cand.items()}
        score = {m: relevance.get(m, 0.0) + 1.5 * math.log2(1 + support[m]) + prior.get(m, 0.0) for m in cand}
        ranked = sorted(cand, key=lambda m: (-score[m], m))
        # the seeds' own references and citing papers are all kept: they are the evidence trail itself;
        # pruning starts one hop further out, where reviews bring hundreds of references
        cap = first_hop_cap if d == 1 else max_per_hop
        gate = (lambda m: True) if d == 1 or min_relevance is None else (lambda m: relevance.get(m, 0.0) >= min_relevance)
        keep = [m for m in ranked if gate(m)][:cap]
        for m in keep:
            seen[m] = {'hop': d, 'via': cand[m], 'score': round(score[m], 2), 'support': support[m]}
        hops.append({'hop': d, 'reached': len(cand), 'kept': len(keep), 'pruned': len(cand) - len(keep),
                     'backward': sum(1 for m in keep if any(v['direction'] == 'backward' for v in cand[m])),
                     'forward': sum(1 for m in keep if any(v['direction'] == 'forward' for v in cand[m]))})
        if not keep:
            stop = f'第 {d} 层的新文献都低于相关性门槛 {min_relevance}'
            break
        frontier = keep
    else:
        stop = f'到达层数上限 {depth}'
    return seen, hops, stop


def related(g, seeds, top=40):
    """papers that do not cite and are not cited by any seed, but are tied to it:
    co-citation (cited together with the seed by the same papers), bibliographic coupling (sharing
    references with the seed). Salton-normalised strength; evidence = the shared citing papers / references."""
    direct = set(seeds)
    for s in seeds:
        direct |= g.out.get(s, set()) | g.inn.get(s, set())
    out = []
    for x in g.nodes:
        if x in direct:
            continue
        sig = {}
        for s in seeds:
            cc = g.inn.get(x, set()) & g.inn.get(s, set())
            bc = g.out.get(x, set()) & g.out.get(s, set())
            if cc:
                sig.setdefault('co_citation', []).append({'seed': s, 'shared_citing': sorted(cc)[:10], 'n': len(cc),
                                                         'strength': round(len(cc) / math.sqrt(len(g.inn[x]) * len(g.inn[s])), 3)})
            if bc:
                sig.setdefault('coupling', []).append({'seed': s, 'shared_references': sorted(bc)[:10], 'n': len(bc),
                                                      'strength': round(len(bc) / math.sqrt(len(g.out[x]) * len(g.out[s])), 3)})
        if sig:
            strength = sum(v['strength'] for vs in sig.values() for v in vs)
            out.append({'node': x, 'signals': sig, 'strength': round(strength, 3),
                        'shared_total': sum(v['n'] for vs in sig.values() for v in vs)})
    out.sort(key=lambda r: (-r['strength'], -r['shared_total'], r['node']))
    return out[:top]


def betweenness(nodes, adj):
    """Brandes on the undirected projection (small local graphs)"""
    bc = dict.fromkeys(nodes, 0.0)
    for s in nodes:
        stack, pred, sigma, dist = [], defaultdict(list), dict.fromkeys(nodes, 0), dict.fromkeys(nodes, -1)
        sigma[s], dist[s] = 1, 0
        q = deque([s])
        while q:
            v = q.popleft(); stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1; q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]; pred[w].append(v)
        delta = dict.fromkeys(nodes, 0.0)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    n = len(nodes)
    return {k: v / ((n - 1) * (n - 2)) if n > 2 else 0.0 for k, v in bc.items()}


def roles(g, local, seeds, year):
    """foundational = most cited inside the local network and older than the seeds; bridge = high
    betweenness (connects parts that would otherwise fall apart); recent = cites a seed or a local paper
    and is within two years of the newest paper"""
    local = set(local)
    adj = {n: (g.out.get(n, set()) | g.inn.get(n, set())) & local for n in local}
    bt = betweenness(sorted(local), adj) if len(local) <= 1500 else {}
    indeg = {n: len(g.inn.get(n, set()) & local) for n in local}
    seed_year = min([year.get(s) for s in seeds if year.get(s)] or [None]) if seeds else None
    newest = max([y for y in (year.get(n) for n in local) if y] or [0])
    out = []
    for n in local:
        r = []
        if n not in seeds and indeg[n] >= 2 and (seed_year is None or (year.get(n) or 9999) <= seed_year):
            r.append('foundational')
        if bt.get(n, 0) > 0 and n not in seeds:
            r.append('bridge')
        if n not in seeds and year.get(n) and newest and year[n] >= newest - 2 and (g.out.get(n, set()) & (local | set(seeds))):
            r.append('recent')
        out.append({'node': n, 'roles': r, 'local_citations': indeg[n], 'cites_local': len(g.out.get(n, set()) & (local | set(seeds))), 'betweenness': round(bt.get(n, 0.0), 4), 'year': year.get(n)})
    pick = lambda role, key: sorted([x for x in out if role in x['roles']], key=lambda x: (-x[key], -(x['year'] or 0)))[:12]
    return {'foundational': pick('foundational', 'local_citations'), 'bridge': pick('bridge', 'betweenness'),
            'recent': pick('recent', 'cites_local'), 'size': {'nodes': len(local), 'edges': sum(len(adj[n]) for n in local) // 2}}


def paths(g, a, b, k=3, max_len=4):
    """shortest evidence paths between a and b, edges usable in either direction; each hop states who
    cites whom and where that was read. Among equally short paths, those whose edges are attested in more
    files come first."""
    if a not in g.nodes or b not in g.nodes:
        return []
    res, q = [], deque([[a]])
    best = None
    while q:
        p = q.popleft()
        if best is not None and len(p) > best:
            break
        if len(p) - 1 > max_len:
            break
        last = p[-1]
        if last == b:
            best = len(p)
            res.append(p)
            continue
        for m, _ in g.nbrs(last, 'both'):
            if m not in p:
                q.append(p + [m])
    def hops(p):
        hs = []
        for x, y in zip(p, p[1:]):
            c, d, ev = g.edge(x, y)
            hs.append({'from': x, 'to': y, 'relation': f'{c} 引用 {d}', 'direction': 'backward' if c == x else 'forward', 'evidence': ev[:3], 'attested_in': len({e['file'] for e in ev})})
        return hs
    scored = sorted(res, key=lambda p: -sum(h['attested_in'] for h in hops(p)))
    return [{'length': len(p) - 1, 'kind': 'direct' if len(p) == 2 else 'indirect', 'hops': hops(p)} for p in scored[:k]]


def svg(nodes, edges, labels, roles_of, seeds, path):
    """concentric drawing: seeds in the centre, references (backward) on the left, citing papers (forward)
    on the right, related papers at the bottom; colour = role. Plain SVG, editable."""
    W, H = 1400, 960
    cx, cy = W / 2, H / 2 - 20
    pos = {}
    for i, s in enumerate(seeds):
        pos[s] = (cx, cy - 40 + 80 * i - 40 * (len(seeds) - 1))
    groups = defaultdict(list)
    for n, side in nodes.items():
        if n not in pos:
            groups[side].append(n)
    arcs = {'backward': (100, 260), 'forward': (-80, 80), 'related': (60, 120), 'other': (260, 280)}
    for side, ns in groups.items():
        a0, a1 = arcs.get(side, (0, 360))
        for i, n in enumerate(ns):
            ring = 250 + 85 * (i % 4)
            ang = math.radians(a0 + (a1 - a0) * (i + 0.5) / max(1, len(ns)))
            pos[n] = (cx + ring * math.cos(ang), cy + ring * math.sin(ang) * 0.8)
    col = {'seed': '#c2410c', 'foundational': '#1d4ed8', 'bridge': '#7c3aed', 'recent': '#047857', 'related': '#b45309', '': '#6b7280'}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Helvetica, Arial, sans-serif">',
           '<rect width="100%" height="100%" fill="#ffffff"/>',
           '<defs><marker id="arr" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#9ca3af"/></marker></defs>',
           f'<text x="20" y="28" font-size="16" fill="#111827">Citation network around the seed(s) — arrow = cites</text>']
    on_path = {(x, y) for x, y in zip(path, path[1:])} | {(y, x) for x, y in zip(path, path[1:])}
    for a, b in edges:
        if a in pos and b in pos:
            (x1, y1), (x2, y2) = pos[a], pos[b]
            hot = (a, b) in on_path
            out.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" stroke="{"#dc2626" if hot else "#d1d5db"}" stroke-width="{2.5 if hot else 1}" marker-end="url(#arr)"/>')
    for n, (x, y) in pos.items():
        r = roles_of.get(n, '')
        c = col['seed'] if n in seeds else col.get(r, col[''])
        rad = 11 if n in seeds else 7
        lab = (labels.get(n) or n)[:28].replace('&', '&amp;').replace('<', '&lt;')
        # grey nodes without a role stay unlabelled: the drawing is for the structure, the tables carry the names
        text = f'<text x="{x + 10:.0f}" y="{y + 4:.0f}" font-size="{12 if n in seeds else 10}" fill="#111827">{lab}</text>' if (n in seeds or r) else f'<title>{lab}</title>'
        out.append(f'<g><circle cx="{x:.0f}" cy="{y:.0f}" r="{rad}" fill="{c}"/>{text}</g>')
    ly = H - 30
    for i, (k, c) in enumerate([('seed', col['seed']), ('foundational', col['foundational']), ('bridge', col['bridge']), ('recent', col['recent']), ('related (not linked to seed)', col['related']), ('other', col[''])]):
        out.append(f'<circle cx="{30 + i * 170}" cy="{ly}" r="6" fill="{c}"/><text x="{42 + i * 170}" y="{ly + 4}" font-size="11">{k}</text>')
    out.append('</svg>')
    return '\n'.join(out)


def mermaid(edges, labels):
    ids = {}
    def nid(n):
        return ids.setdefault(n, f'n{len(ids)}')
    lines = ['graph LR']
    for a, b in edges:
        lines.append(f'  {nid(a)}["{(labels.get(a) or a)[:40]}"] --> {nid(b)}["{(labels.get(b) or b)[:40]}"]')
    return '\n'.join(lines) + '\n'
