---
name: citation-tracking-evidence-paths
description: "引文追踪与关联文献发现 (citation tracking and related-work discovery) — use this first for any case (/input/case.json + task.md) that names a 种子论文 / seed paper or asks for 参考文献、施引文献、后续改进、平行工作、共被引、文献耦合、引用路径、引用网络、去重与身份合并; run its scripts/lit.py before writing scripts of your own. It reads the saved Crossref / EuropePMC / OpenAlex / Semantic Scholar replies, reference and citation lists, citation graphs, publisher pages and RIS/BibTeX libraries the case provides; follows references and citing papers level by level with pruning and a stop rule; finds parallel work by co-citation and coupling; explains evidence paths; merges versions with evidence; also runs the search rounds, library (incremental import) comparison and data-quality checks such cases ask for; reports error replies as missing data; writes /app/output/result.json with case_id and every output_contract field."
---

# Citation tracking with evidence paths（引文追踪与关联文献发现）

Deliver a literature set grown from the seed(s) in which **every paper says how it is connected to a
seed** (hop, direction, the edge and the file + position where that edge was read), related papers
carry the shared citing papers / shared references that tie them to the seed, and versions of one
work are merged or linked with the evidence. Nothing enters the result that is not in a provided source.
Cases of this kind usually ask for **several things at once** — tracking from seeds, and often also a ranked
search, rounds of refinement, a comparison with an already-imported library, duplicates and metadata problems.
Do each part the task asks for (step 2); all of them land in one `result.json`.
Budget 64 requests / 900 s: a normal run is **8–12 tool calls**. A partial `result.json` exists after the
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

## Steps (normally 8–12 tool calls)

1. **Read task.md and case.json, then `$L start`** — parses every source (Crossref reference-list entries and
   publisher `citation_reference` tags become records of the cited papers, each with its own position; node-link
   graphs, edge tables with any citing/cited column names, OpenAlex `referenced_works`, Semantic Scholar
   reference/citation lists with their intents and contexts are all read), merges records of the same paper, builds
   the citation graph, marks the already-imported library (RIS/BibTeX or files named library/import/zotero/existing),
   and finds the seeds named in the task or in a seed field of case.json — by **DOI, PMID, PMCID, arXiv id,
   OpenAlex id or title**. Read the per-file lines: records per source **and how many the source reported in total**
   (a saved page of 40 of 7,215 hits is a coverage limit to state), which files are citation lists and for which
   article, any warning that a list's article matches no record, and files marked `api_error` (a saved rate-limit /
   permission / server-error reply: that source is missing, not empty). Open with `head` only the files `start`
   reports as `text` / `json` with 0 records — a note there may name the seed or state a PMID↔DOI match.

2. **Decide which parts the task asks for** (often several):

   | the task says | do | lands in |
   |---|---|---|
   | seed / 种子 / references / cited by / 引用 / 追踪 / 关联 / 路径 / 网络 | step 4 `trace` (always when a seed is named) | `expansion`, `edges`, `related_work`, `paths`, `network`, `citation_tracking`, each result's `trace` |
   | find / retrieve / rank / top-k / query / 检索 / 检索式 / 排序 / 筛选 | step 3 plan → search, then judge | `results`, `search_log`, `screening` |
   | rounds / iterate / refine / 多轮 / 迭代 / 扩展检索词 | ≥ 2 search rounds with `expand` between; stop when a round adds nothing relevant | `search_log` (per-round new hits) |
   | duplicates / versions / quality / metadata / conflict / 去重 / 版本 / 元数据 / 冲突 | read `identity` and `data_quality`; never resolve a conflict silently | `identity`, `data_quality` |
   | library / import / incremental / already have / 增量 / 已导入 | automatic; check `library_diff` (new / already imported / needs update) | `library_diff` |

3. **Search (only when the task asks for retrieval, ranking or rounds).** Write `/app/work/plan.json` — 2–4
   concepts, each a list of English search terms (sources are English even when the task is Chinese):
   ```json
   {"question": "...", "k": 15,
    "concepts": [
      {"name": "intervention", "required": true, "terms": ["sglt2 inhibitor", "sodium-glucose cotransporter 2", "empagliflozin", "dapagliflozin", "gliflozin*"]},
      {"name": "population", "required": true, "terms": ["preserved ejection fraction", "hfpef", "diastolic heart failure"]}],
    "prefer": ["randomized controlled trial", "meta-analysis"], "exclude": [], "year_range": null, "types": [],
    "rounds": [{"id": "R1", "concepts": ["intervention", "population"], "note": "core"}]}
   ```
   `k` = the number of papers the task asks for. Run **`$L search --plan /app/work/plan.json`**: per-round hits,
   words that matched nothing, the ranked list with each score split into concept match / design / citations /
   seed link. When the task asks for rounds: **`$L expand`** lists abbreviations defined in the hits, recurring
   names and frequent phrases; put true synonyms in a new round `R2` (keep `R1`) and run `search` again; say when
   a round adds nothing (saturation). The plan also makes level-2 pruning in `trace` prefer on-topic papers.

4. **`$L trace --depth 2`** — one call does the whole tracking and prints it:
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
   asks one way, `--alias MED:34449189=DOI` **only when the case states the match** (file name, request field,
   task text; say so in a reason), `--top 80` for a longer list.
   (`hop`, `related`, `network`, `path A B`, `chase` run the same steps one by one when you need more detail.)

5. **`$L review --top 40`, then judge.** `review` lists the candidates from search and tracking together; per
   candidate: the start of the abstract, design with its basis, citations, library state, conflicts and the exact
   edge (file + position) or related signal that ties it to the seed (`--start 40` for more). Write
   `/app/work/judgments.json` for **at least the top 30** — include what a reviewer of this topic would keep:
   the papers the task's question needs, the seed's key sources (method, data, prior trials), the main
   follow-ups and critiques, representative parallel work; exclude off-topic hits and papers that cite the seed
   only in passing. One line of reason each:
   ```json
   [{"wid": "W3", "decision": "include", "priority": 3, "role": "parallel trial", "reason": "EMPEROR-Reduced: same drug and design, reduced EF; cited by the seed"},
    {"wid": "W6", "decision": "include", "priority": 2, "role": "guideline", "reason": "2022 HF guideline citing both landmark trials (bridge node)"},
    {"wid": "W30", "decision": "exclude", "reason": "basic-science paper on cyclin A2; cites the seed in passing"}]
   ```
   Use `wid` or `doi` exactly as listed; an id not in the sources is **rejected** and reported — never type a
   paper from memory. `priority` (0–3) orders included papers; `role` (method source, data source, follow-up /
   improvement, critique, parallel work, background, guideline …) and any other key are kept in
   `judgment_notes`; `design` overrides the automatic label.

6. **`$L result --judgments /app/work/judgments.json --final`** — writes `result.json`, `result.md` (the list
   **grouped by relation to the seed**, each entry a ready reference line with how it was reached and where),
   `evidence.csv`, `edges.csv` (every citation edge with file and position) and keeps `network.svg`. Unjudged
   candidates fill the places left after the judged ones (strongest evidence first; labelled `unjudged`; never
   a bare DOI); `--judged-only` leaves them out. Every `output_contract` field is filled (by name or mapped:
   ranked/candidates/results → `results`; query/rounds → `search_log`; screen → `screening`; seed/hop/expansion →
   `expansion`; reference/citation → `citation_tracking`; edge → `edges`; related/co-citation/coupling →
   `related_work`; path/chain → `paths`; identity/merge/version → `identity`; library/import → `library_diff`;
   duplicates/metadata/quality → `data_quality`; network/structure → `network`; Chinese names too: 检索结果/候选 →
   `results`, 种子/扩展 → `expansion`, 引用边 → `edges`, 关联 → `related_work`, 证据路径 → `paths`,
   去重/身份合并 → `identity`, 状态说明 → `status_notes`, 遗漏/不确定 → `uncertainty`; a field whose name says nothing
   is mapped from its description; check `contract_map` in the output). A field that needs prose (e.g. `summary`,
   `answer`) goes in `/app/work/fill.json` as `{"summary": "..."}` with `--fill`; write only what the results
   show. It self-checks (every result traces to a source file, no duplicate DOI, all contract fields, `case_id`);
   fix what it reports, then stop. `result.json` already carries `change_records`, `network` and per-seed
   coverage — no need to add them.

## Honest status

- **Every command leaves a valid `result.json`** (from `start` on). If a command fails, it says so and keeps the
  last good result marked `partial`; rerun without the option you just added rather than writing result.json by hand.
- **Error replies** (HTTP 429 / 403 / 5xx, `status: failed`, an HTML error page): listed in `sources_used` as
  `api_error`, named in `status_notes` and `uncertainty`; the status stays `partial`; tracking that needed that
  source is reported as not done — never as "no citing papers".

- **Empty search result**: keep it empty; `search_log` shows every round's query, hits and filter reasons.
- **Conflicting metadata** (title, year, venue, first author differ between sources): both values with their
  files stay in `conflicts`; do not pick one silently. Online vs print year is a common cause.
- **Missing metadata** (no DOI, no abstract): listed per paper in `missing` and counted in `data_quality`.
- **Seed without citing papers in the sources** (new paper, or no citation list provided): `hop` says so;
  forward tracking for it is empty, which is not "nobody cites it".
- **Citation list without direction or article id**: reported at `start`; edges that cannot be tied to a
  paper stay out of the graph (`citation_tracking.unresolved_links`).
- **Paper known only from a reference entry**: kept as a candidate with `metadata_from` = reference entry;
  its title/year come from the citing paper's list and are not checked against a registry.
- **Same work, several versions** (preprint / conference / journal / supplement): linked under
  `identity.versions` with the matching evidence (core title without subtitle, first-author family name,
  years); a **retitled version** (same first author, years within 2, most title words shared, different DOIs)
  is linked with its title overlap; supplements / extended versions point to their paper; **same title, different work** (other first author or years far apart) is flagged, not merged;
  correction / erratum / retraction notices are flagged.
- **Coverage**: each search source's "N reported, M provided" and each citation list's "provided / reported"
  (`citation_tracking.per_seed`) are stated; never claim "all", "latest" or "no other papers exist". Levels
  beyond the data (a level-2 paper without its own reference list) simply stop there.
- **Full text / network**: PDFs give DOIs only, paywalled full text is out of scope; do not go online unless
  the task allows it (then `$L live --crossref "query"` saves the raw reply with time and URL).

## Output (`/app/output/result.json`)

`results` (rank, DOI, title or reference-entry label, `relation` to the seed, `citation` (ready reference line),
year, venue, design, decision, reason, `trace`: hop, `reached_by` [from, direction, relation "A cites B",
evidence], `citing_cue` (uses / extends / synthesises / questions, with its basis), related signals,
`metadata_from`, `identity`, sources), `by_relation` (reference lines grouped: sources / follow-ups / parallel /
indirect), `edges.in_delivered_set` (every citation edge between delivered papers and seeds: citing, cited,
source file, position; all edges in `edges.csv`), `expansion` (seeds, depth, direction, per level reached / kept / pruned, stop reason,
seeds without forward citations), `related_work`, `network` (+ files), `paths`, `identity` (merged with
evidence, versions, same title different work, notices), `citation_tracking`, `search_log` (per round: query,
hits, new, filtered), `screening`, `library_diff` (new / already imported / imported entries that need an
update), `data_quality` (duplicates merged, conflicts, missing fields), `sources_used`, `status_notes`,
`uncertainty`, `change_records`, every contract field, `contract_map`. Also `result.md`, `evidence.csv`
(paper × source), `edges.csv`, `network.svg`.
