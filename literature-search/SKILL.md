---
name: source-bound-literature-search
description: "Search, screen and rank scientific literature for a research question using the bibliographic sources a case provides (saved Crossref / EuropePMC / OpenAlex / Semantic Scholar responses, publisher XML/HTML metadata, reference lists, citation lists, RIS/BibTeX/CSV libraries). Multi-round query planning with recorded per-round gain, keyword expansion from abbreviations and names defined in the hits, deduplication across sources with metadata-conflict reports, backward/forward citation tracking from seed papers, comparison with an already-imported library, and a contract-complete result.json where every paper points to the file and place it came from. Use whenever a task asks to find, collect, screen, rank, snowball or deduplicate papers, or to check what is new relative to an existing library."
---

# Source-bound literature search（科研检索：找到文献，也保留筛选依据）

Deliver a ranked, screened set of papers in which **every paper, every metadata field and every
inclusion decision can be traced to a source file and a position in it**, plus the queries that were
actually run and what each one added. Nothing enters the result that is not in a provided source
(or in a live API reply that was saved first). Budget 64 requests / 900 s: a normal run is
**8–12 tool calls**. A partial `result.json` exists after the first call; improve it, never leave it empty.

The tool is `scripts/lit.py` next to this file (installed: `/skills/weekly-skill/scripts/lit.py`).
Python 3.8+, standard library only, no network unless you call `live`.

```
L="python3 /skills/weekly-skill/scripts/lit.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output"
```
Use **absolute paths**. If the case gives other paths, pass those (`--materials DIR` when the source files
are not next to case.json). `start` records the case, materials and output paths in the work folder;
every later command reuses them, so keep the same `--work` and never re-run `start` to "repair" a state —
it rebuilds from the sources (your plan and judgments files stay). `lit.py <command> --help` explains
every option (judgments format, fill, alias) — no need to read the code.

## Steps

1. **Read the case, then `$L start`.** It inventories and parses every source file, merges duplicates
   (DOI, PMID/PMCID, normalised title + year), builds the citation graph, finds seed DOIs named in the
   task, marks the already-imported library (RIS/BibTeX or files named library/import/zotero/existing),
   and writes a partial result. Read its digest: how many records each source has **and how many the
   source reported in total** (a saved page of 40 out of 7,215 hits is a coverage limit you must state),
   seeds found / not found, citation lists whose own article cannot be matched, contract fields, frequent
   title words.

2. **Decide which workflows the task asks for** (often several):

   | the task says | do | lands in |
   |---|---|---|
   | find / retrieve / rank / top-k / 检索 / 排序 | plan → search → judge | `results`, `search_log`, `screening` |
   | rounds / iterate / refine / 多轮 / 迭代 | ≥2 rounds; stop when a round adds nothing relevant | `search_log` (per-round new hits) |
   | seed / snowball / references / cited by / 引用 / 追踪 | `chase` | `citation_tracking` |
   | duplicates / quality / metadata / conflict / 去重 / 元数据 | read `data_quality`; do not resolve conflicts silently | `data_quality` |
   | library / import / incremental / already have / 增量 / 已导入 | library diff is automatic | `library_diff` |

3. **Write `/app/work/plan.json`** — 2–4 concepts, each a list of English search terms (sources are
   English even when the task is Chinese). See `references/method.md` for how to expand terms.
   ```json
   {"question": "...", "k": 15,
    "concepts": [
      {"name": "intervention", "required": true, "terms": ["sglt2 inhibitor", "sglt2i", "sodium-glucose cotransporter 2", "empagliflozin", "dapagliflozin", "gliflozin*"]},
      {"name": "population", "required": true, "terms": ["preserved ejection fraction", "hfpef", "diastolic heart failure"]}],
    "prefer": ["randomized controlled trial", "meta-analysis", "trial"],
    "exclude": [], "year_range": null, "types": [],
    "rounds": [{"id": "R1", "concepts": ["intervention", "population"], "note": "core"}]}
   ```
   `required` concepts must all match; `prefer` raises papers whose title or publication type matches
   (study design asked for by the task); `exclude`, `year_range`, `types` only when the task says so.
   `term*` = prefix. Hyphen/space variants and plural s/es are matched automatically.

4. **`$L search --plan /app/work/plan.json`.** Read per-round hits, the words that matched nothing (fix
   spelling, or note that the sources lack them), and the ranked list. Every score is split into
   concept match (title > keywords > abstract), preferred design, citation count and seed link — the
   result keeps the split so a reviewer can see why a paper is where it is.

5. **`$L expand`**, then add a round. It lists abbreviations *defined* in the top hits ("heart failure
   with preserved ejection fraction (HFpEF)"), recurring names (trials, datasets, methods), and phrases
   frequent in the hits but rare overall. Adopt only true synonyms / names of the same thing; put them in
   a new round (`R2`) and keep `R1`, so the log shows what the expansion added. Run `search` again.
   Two or three rounds are usually enough; when a round adds no relevant paper, say so (saturation).

6. **Citation tracking** when the task names seeds or asks for it: `$L chase [--seeds DOI,DOI] [--depth 1]`.
   It reports links that land on papers in the sources, cited DOIs whose record is not in the sources
   (reported, never presented as verified results), and links with text only. If `start` warned that a
   citation list names its article only by an id (e.g. `MED:34449189`), declare the match with
   `--alias MED:34449189=DOI` **only when the case states it** (file name, request field, task text) and
   say so in the screening reasons.

7. **Judge the top 25–40 candidates with `$L review --top 40`** — one call prints, per candidate: id,
   year, venue, study design with its basis (title words > publication type > abstract; a trailing `?`
   means abstract-only, weak), citations, score, library state, conflicts, matched terms and the start of
   the abstract. Add `--linked` for papers reached only through citation tracking, `--start 40` for more.
   Write `/app/work/judgments.json`:
   ```json
   [{"wid": "W2", "decision": "include", "priority": 3, "reason": "pivotal RCT of dapagliflozin, LVEF > 40%"},
    {"wid": "W95", "decision": "exclude", "reason": "mechanism review, no clinical outcome data"},
    {"wid": "W50", "decision": "uncertain", "reason": "observational; supporting evidence only"}]
   ```
   Use `wid` or `doi` exactly as listed. An id that is not in the sources is **rejected** and reported —
   never type a paper from memory. `priority` (0–3) orders included papers; ties keep the search order.
   Optional `"design": "randomized controlled trial"` corrects the automatic label (e.g. a pivotal trial
   whose record has no abstract); any other key you add (e.g. `"outcome"`) is kept in `judgment_notes`.

8. **`$L result --judgments /app/work/judgments.json --final`** writes `/app/output/result.json`,
   `result.md` and `evidence.csv`, fills every `output_contract` field (by name, or mapped: ranked/
   candidates → `results`, queries/rounds → `search_log`, reference/citation → `citation_tracking`,
   import/library → `library_diff`, duplicates/metadata → `data_quality`, uncertainty/limits →
   `uncertainty`) and self-checks. A contract field that needs prose (e.g. `summary`, `answer`) goes in
   `/app/work/fill.json` as `{"summary": "..."}` with `--fill`; write only what the results show.

9. **`$L check`** — every result traces to an existing source file, no duplicate DOI, all contract
   fields present, `case_id` matches (`result` already runs it and prints the final list). Fix what it
   reports, then stop.

**Do not** read `lit.py` or the JSON files in `/app/work` to find things out — `start`, `search`,
`review`, `show` and `result` print what you need. **Do not edit `result.json` by hand** or with your own
script: change `plan.json` / `judgments.json` / `fill.json` and run `result` again, so the checks and the
change records stay true. `result.json` already carries `change_records` (every command with time and
counts), `network` and per-seed coverage — no need to add them.

## Honest status (nothing is made up)

- **Empty result**: keep it empty; `search_log` shows every round's query, hits and filter reasons.
- **Conflicting metadata** (title, year, venue, first author differ between sources): both values with
  their files stay in `conflicts`; do not pick one silently. Online vs print year is a common cause.
- **Missing metadata** (no DOI, no abstract): listed per paper in `missing` and counted in `data_quality`.
- **Same title, different DOIs** (preprint and journal version): linked in `versions`, not merged.
- **Retractions / updates** seen in Crossref `update-to` or EuropePMC publication types: flagged in `notes`.
- **Coverage**: the search reaches only what the sources contain; state each source's "N reported,
  M provided". No claims about "latest", "all" or "no other papers exist".
- **Permissions / full text**: PDFs are not parsed; paywalled full text is out of scope. Say so if asked.
- **Network**: do not go online unless the task allows it. If it does, `$L live --crossref "query"` /
  `--europepmc "query"` saves the raw reply under `/app/work/raw_live/` (time, URL); add that folder to
  the materials and re-run `start`. A failed call (no network, rate limit) is recorded in `status_notes`.

## Output (`/app/output/result.json`)

`case_id`, `status` (`complete` only with judged results; otherwise `partial`), `question`, `plan`,
`search_log` (per round: query, hits, new, filtered), `results` (rank, DOI, PMID, title, authors, year,
venue, type, score + score parts, decision, matched terms and where, reason, citation links, **sources:
file + pointer for every record merged into the paper**, conflicts, versions, library state, missing
fields), `screening`, `citation_tracking`, `library_diff`, `data_quality`, `sources_used`,
`status_notes`, `uncertainty`, `network`, `change_records`, every contract field, `contract_map`.
`citation_tracking.per_seed` gives, per seed: references listed / with DOI / in the sources, and each
citing list's "provided / reported total". `library_diff.imported_needs_update` lists, per imported
entry, what an update would fix (DOI spelling or DOI only in URL, missing authors/abstract/venue,
journal abbreviation). Also `result.md` (readable) and
`evidence.csv` (one row per paper × source).
