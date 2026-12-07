---
name: citation-tracking-evidence-paths
description: "引文追踪与关联文献发现 (citation tracking and related-work discovery) — use this first for any case (/input/case.json + task.md) that names a 种子论文 / seed paper or asks for 参考文献、施引文献、方法或数据出处、后续改进、平行工作、共被引、文献耦合、引用路径、引用网络、去重与身份合并; run its scripts/lit.py (start → trace → review → result) before writing any script of your own. It reads the saved Crossref / EuropePMC / OpenAlex / Semantic Scholar replies, reference and citation lists, citation graphs, publisher pages and RIS/BibTeX libraries the case provides, follows references (backward) and citing papers (forward) level by level with pruning and a stop rule, finds parallel work by co-citation and bibliographic coupling, explains evidence paths hop by hop, merges preprint/journal versions with evidence, reports error replies (rate limit, no permission) as missing data, and writes /app/output/result.json with case_id and every output_contract field (Chinese or English names) in which every paper states how it connects to the seed and where each citation edge was read."
---

# Citation tracking with evidence paths（引文追踪与关联文献发现）

Deliver a literature set grown from the seed(s) in which **every paper says how it is connected to a
seed** (hop, direction, the edge and the file + position where that edge was read), related papers
carry the shared citing papers / shared references that tie them to the seed, and versions of one
work are merged or linked with the evidence. Nothing enters the result that is not in a provided source.
Budget 64 requests / 900 s: a normal run is **6–8 tool calls**. A partial `result.json` exists after the
first call; improve it, never leave it empty.

The tool is `scripts/lit.py` (with `scripts/citegraph.py`) next to this file
(installed: `/skills/weekly-skill/scripts/lit.py`). Python 3.8+, standard library only, no network.

```
L="python3 /skills/weekly-skill/scripts/lit.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output"
```
Run `start` **before** opening the material files yourself — it reads them all and tells you what each one is.
Use **absolute paths**; `start` records them and every later command reuses them (keep the same `--work`).
`lit.py <command> --help` explains every option — do not read the code or the JSON files in `/app/work`,
and **never edit `result.json` by hand**: change your judgments and run `result` again.

## Steps (normally 6–8 tool calls)

1. **`$L start`** — parses every source (Crossref reference-list entries and publisher `citation_reference`
   tags become records of the cited papers, each with its own position; node-link graphs, edge tables with any
   citing/cited column names, OpenAlex `referenced_works`, Semantic Scholar reference/citation lists with their
   intents and contexts are all read), merges records of the same paper, builds the citation graph, and finds
   the seeds named in the task or in a seed field of case.json — by **DOI, PMID, PMCID, arXiv id, OpenAlex id or
   title**. Read the per-file lines: which files are citation lists and for which article, provided vs. reported
   totals, any warning that a list's article matches no record, and files marked `api_error` (a saved rate-limit /
   permission / server-error reply: that source is missing, not empty). Open with `head` only the files `start`
   reports as `text` / `json` with 0 records — a note there may name the seed or state a PMID↔DOI match.

2. **`$L trace --depth 2`** — one call does the whole tracking and prints it:
   level-by-level expansion (level 1 keeps **every** reference and citing paper of the seeds; from level 2 on at
   most `--max-per-hop` papers go on, ranked by links to reached papers + citations [+ topical relevance with
   a search plan]; the stop reason is stated), related papers by co-citation and bibliographic coupling with the
   shared papers, network roles (foundational / bridge / recent) + `network.svg`, one evidence path from each seed
   to its strongest related papers and its farthest reached papers, and a **compact candidate list**: one line
   per paper with its relation to the seed — `出处` (the seed cites it), `后续:<cue>` (it cites the seed; cue =
   uses / extends / synthesises / questions the seed, from the source's citation intent or, marked heuristic,
   from its title/abstract), `平行(...)` (co-citation / coupling counts), `第N层` (indirect) — plus year, design,
   citations, and whether the record comes only from a reference entry.
   Options: `--seeds` (`DOI|PMID:123|arXiv:2101.00001|title`), `--direction backward|forward` when the task
   asks one way, `--alias MED:34449189=DOI` **only when the case states the match** (say so in a reason),
   `--top 80` for a longer list. Optional before it, for very long reference lists: a short plan +
   `$L search --plan /app/work/plan.json` so level-2 pruning prefers on-topic papers.
   (`hop`, `related`, `network`, `path A B`, `review` run the same steps one by one when you need more detail.)

3. **`$L review --top 40`, then judge.** The one-line list from `trace` is for orientation; before judging read
   `review`: per candidate the start of the abstract, design, citations, library state and the exact edge (file +
   position) or related signal that ties it to the seed (`--start 40` for more). Then write `/app/work/judgments.json`
   for **at least the top 30** — include what a reviewer of this topic would keep:
   the seed's key sources (method, data, prior trials), the main follow-ups and critiques, representative parallel
   work; exclude papers that cite the seed only in passing on another subject. One line of reason each:
   ```json
   [{"wid": "W3", "decision": "include", "priority": 3, "role": "parallel trial", "reason": "EMPEROR-Reduced: same drug and design, reduced EF; cited by the seed"},
    {"wid": "W6", "decision": "include", "priority": 2, "role": "guideline", "reason": "2022 HF guideline citing both landmark trials (bridge node)"},
    {"wid": "W30", "decision": "exclude", "reason": "basic-science paper on cyclin A2; cites the seed in passing"}]
   ```
   `role` (method source, data source, follow-up / improvement, critique, parallel work, background, guideline …)
   and any other key are kept in `judgment_notes`; `design` overrides the automatic label. An id not in the
   sources is rejected.

4. **`$L result --judgments /app/work/judgments.json --final`** — writes `result.json`, `result.md` (the list
   **grouped by relation to the seed**, each entry a ready reference line with how it was reached and where),
   `evidence.csv`, `edges.csv` (every citation edge with file and position) and keeps `network.svg`. Unjudged
   candidates fill the places left after the judged ones (strongest evidence first: level 1, then related, then
   level 2; labelled `unjudged`; never a bare DOI); `--judged-only` leaves them out. Every `output_contract` field is filled (by name or mapped: seed/hop/expansion → `expansion`; edge →
   `edges`; related/co-citation/coupling → `related_work`; path/chain → `paths`; identity/merge/version →
   `identity`; network/structure → `network`; results/set → `results`; Chinese names too: 种子/扩展 → `expansion`,
   引用边 → `edges`, 关联 → `related_work`, 证据路径 → `paths`, 去重/身份合并 → `identity`, 检索结果/候选 → `results`,
   状态说明 → `status_notes`, 遗漏/不确定 → `uncertainty`; a field whose name says nothing is mapped from its
   description; check `contract_map` in the output); text-only fields go in
   `/app/work/fill.json` with `--fill`. It self-checks; stop when it passes.

## Honest status

- **Every command leaves a valid `result.json`** (from `start` on). If a command fails, it says so and keeps the
  last good result marked `partial`; rerun without the option you just added rather than writing result.json by hand.
- **Error replies** (HTTP 429 / 403 / 5xx, `status: failed`, an HTML error page): listed in `sources_used` as
  `api_error`, named in `status_notes` and `uncertainty`; the status stays `partial`; tracking that needed that
  source is reported as not done — never as "no citing papers".

- **Seed without citing papers in the sources** (new paper, or no citation list provided): `hop` says so;
  forward tracking for it is empty, which is not "nobody cites it".
- **Citation list without direction or article id**: reported at `start`; edges that cannot be tied to a
  paper stay out of the graph (`citation_tracking.unresolved_links`).
- **Paper known only from a reference entry**: kept as a candidate with `metadata_from` = reference entry;
  its title/year come from the citing paper's list and are not checked against a registry.
- **Same work, several versions** (preprint / conference / journal / supplement): linked under
  `identity.versions` with the matching evidence (core title without subtitle, first-author family name,
  years); a **retitled version** (same first author, years within 2, most title words shared, different DOIs)
  is linked with its title overlap; supplements / extended versions point to their paper; **same title, different work** (the whole title identical, other first author or years far apart) is flagged, not merged;
  correction / erratum / retraction notices are flagged.
- **Coverage**: each citation list's "provided / reported" is in `citation_tracking.per_seed`; never claim
  completeness. Levels beyond the data (a level-2 paper without its own reference list) simply stop there.

## Output (`/app/output/result.json`)

`results` (rank, DOI, title or reference-entry label, `relation` to the seed, `citation` (ready reference line),
year, venue, design, decision, reason, `trace`: hop, `reached_by` [from, direction, relation "A cites B",
evidence], `citing_cue` (uses / extends / synthesises / questions, with its basis), related signals,
`metadata_from`, `identity`, sources), `by_relation` (reference lines grouped: sources / follow-ups / parallel /
indirect), `edges.in_delivered_set` (every citation edge between delivered papers and seeds: citing, cited,
source file, position; all edges in `edges.csv`), `expansion` (seeds, depth, direction, per level reached / kept / pruned, stop reason,
seeds without forward citations), `related_work`, `network` (+ files), `paths`, `identity` (merged with
evidence, versions, same title different work, notices), `edges`, `citation_tracking`, `library_diff`,
`data_quality`, `screening`, `status_notes`, `uncertainty`, `change_records`, every contract field,
`contract_map`.

Layout of the written file: `case_id`, `status`, then **the case's own contract fields in the case's order**
with their content, `contract_map`, a short `summary`, then the other sections. Each section is written once:
when a contract field carries it (e.g. `identity_merges` = `identity`), the built-in key holds a pointer
("见 identity_merges"); `results` then keeps a short index (rank, relation, DOI, title, decision, `full_record`). Each paper keeps how it connects to the seed and up to 3 source positions; all positions
are in `evidence.csv`, all edges in `edges.csv`. `identity.merged` shows real merges (two databases, a DOI-less
record attached to a DOI, or conflicting fields); the same paper repeated in lists of one kind is only counted (`plain_repeats`).
