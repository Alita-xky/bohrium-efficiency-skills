---
name: citation-tracking-evidence-paths
description: "Track citations from seed papers and discover related work using the bibliographic data a case provides (saved Crossref work records with reference lists, EuropePMC citation/reference lists, search replies, OpenAlex/S2 replies, JATS XML, RIS/BibTeX libraries, DOIs in PDFs). Backward and forward multi-hop expansion with pruning and an explicit stop rule, related papers by co-citation and bibliographic coupling with the shared papers as evidence, network roles (foundational, bridge, recent), shortest evidence paths with direction and source per hop, identity matching across preprint/conference/journal versions with merge evidence, an edge table, and a contract-complete result.json. Use whenever a task starts from one or more seed papers and asks for references, citing papers, follow-ups, method or data origins, parallel work, citation paths or a citation network."
---

# Citation tracking with evidence paths（引文追踪与关联文献发现）

Deliver a literature set grown from the seed(s) in which **every paper says how it is connected to a
seed** (hop, direction, the edge and the file + position where that edge was read), related papers
carry the shared citing papers / shared references that tie them to the seed, and versions of one
work are merged or linked with the evidence. Nothing enters the result that is not in a provided source.
Budget 64 requests / 900 s: a normal run is **10–14 tool calls**. A partial `result.json` exists after the
first call; improve it, never leave it empty.

The tool is `scripts/lit.py` (with `scripts/citegraph.py`) next to this file
(installed: `/skills/weekly-skill/scripts/lit.py`). Python 3.8+, standard library only, no network.

```
L="python3 /skills/weekly-skill/scripts/lit.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output"
```
Use **absolute paths**; `start` records them and every later command reuses them (keep the same `--work`).
`lit.py <command> --help` explains every option — do not read the code or the JSON files in `/app/work`,
and **never edit `result.json` by hand**: change your judgments and run `result` again.

## Steps

1. **`$L start`** — parses every source (each Crossref reference-list entry becomes a record of the cited
   paper, with its own position), merges records of the same paper, builds the citation graph, finds seed
   DOIs in the task, marks the existing library, writes a partial result. Read the per-file lines: which
   files are citation lists and **for which article** (`MED:34449189` …), how many citing papers the source
   reported vs. provided, and any warning that a list's article matches no record.

2. **`$L hop --depth 2`** (add `--seeds DOI,DOI` if the task's seeds were not detected; `--direction
   backward|forward` when the task asks only one way). Level 1 keeps **every** reference and citing paper of
   the seeds — they are the evidence trail. From level 2 on, at most `--max-per-hop` (default 40) papers go
   on, ranked by links to already reached papers, citation count and — if you ran a search plan — topical
   relevance (`--min-relevance` drops off-topic papers). It prints each level, what was pruned and why it
   stopped (depth limit / nothing new / below relevance). A citation list naming its article only by PMID:
   `--alias MED:34449189=DOI` **only when the case states the match** (file name + task, or a record carrying
   both ids); say so in a reason.
   Optional before `hop`, for long reference lists: a short plan + `$L search --plan /app/work/plan.json`
   (see `references/method.md`) so level-2 pruning prefers on-topic papers.

3. **`$L related`** — papers that neither cite nor are cited by a seed but are tied to it: co-citation
   (cited together with the seed by the same papers) and bibliographic coupling (sharing references with the
   seed), Salton-normalised, with the shared papers listed as evidence.

4. **`$L network`** — roles in the local network: foundational (most cited inside it, older than the
   seeds), bridge (high betweenness: connects parts), recent (newest papers, ranked by how many network
   papers they cite). Writes `network.svg` (editable, colour = role) and `network_mermaid.md` (Mermaid in Markdown); a PNG when
   a converter exists.

5. **`$L path SEED_DOI OTHER`** for 2–4 papers the task singles out or that sit far from the seed (level 2,
   related, foundational). Each hop says who cites whom, the direction, and the file + position; direct vs
   indirect. "No path within 4 hops" means the sources do not connect them — not that they are unrelated.

6. **`$L review --top 60`** — every candidate with year, venue, design, citations, library state, the
   level/direction/edge it was reached by or its related signals, and whether its metadata comes only from a
   reference entry. Judge them in `/app/work/judgments.json`:
   ```json
   [{"wid": "W3", "decision": "include", "priority": 3, "role": "parallel trial", "reason": "EMPEROR-Reduced: same drug and design, reduced EF; cited by the seed"},
    {"wid": "W6", "decision": "include", "priority": 2, "role": "guideline / background", "reason": "2022 HF guideline citing both landmark trials"},
    {"wid": "W30", "decision": "exclude", "reason": "basic-science paper on cyclin A2; cites the seed in passing"}]
   ```
   `role` (method source, data source, follow-up / improvement, critique, parallel work, background,
   guideline …) and any other key are kept in `judgment_notes`; `design` overrides the automatic label.
   An id not in the sources is rejected. Prefer papers whose connection you can state in one line.

7. **`$L result --judgments /app/work/judgments.json --final`** — writes `result.json`, `result.md`,
   `evidence.csv` (paper × source), **`edges.csv`** (every citation edge: citing, cited, both in sources?,
   file, position) and keeps `network.svg`. Every `output_contract` field is filled (by name or mapped:
   seed/hop/expansion → `expansion`; edge → `edges`; related/co-citation/coupling → `related_work`;
   path/chain → `paths`; identity/merge/version → `identity`; network/structure → `network`; results/set →
   `results`). Text-only contract fields go in `/app/work/fill.json` with `--fill`. It self-checks.

8. **`$L check`** — every result traces to a source file, no duplicate DOI, contract complete. Stop.

## Honest status

- **Seed without citing papers in the sources** (new paper, or no citation list provided): `hop` says so;
  forward tracking for it is empty, which is not "nobody cites it".
- **Citation list without direction or article id**: reported at `start`; edges that cannot be tied to a
  paper stay out of the graph (`citation_tracking.unresolved_links`).
- **Paper known only from a reference entry**: kept as a candidate with `metadata_from` = reference entry;
  its title/year come from the citing paper's list and are not checked against a registry.
- **Same work, several versions** (preprint / conference / journal / supplement): linked under
  `identity.versions` with the matching evidence (core title without subtitle, first-author family name,
  years); **same title, different work** (other first author or years far apart) is flagged, not merged;
  correction / erratum / retraction notices are flagged.
- **Coverage**: each citation list's "provided / reported" is in `citation_tracking.per_seed`; never claim
  completeness. Levels beyond the data (a level-2 paper without its own reference list) simply stop there.

## Output (`/app/output/result.json`)

`results` (rank, DOI, title or reference-entry label, year, venue, design, decision, reason, `trace`:
hop, `reached_by` [from, direction, relation "A cites B", evidence], related signals, `metadata_from`,
`identity`, sources), `expansion` (seeds, depth, direction, per level reached / kept / pruned, stop reason,
seeds without forward citations), `related_work`, `network` (+ files), `paths`, `identity` (merged with
evidence, versions, same title different work, notices), `edges`, `citation_tracking`, `library_diff`,
`data_quality`, `screening`, `status_notes`, `uncertainty`, `change_records`, every contract field,
`contract_map`.
