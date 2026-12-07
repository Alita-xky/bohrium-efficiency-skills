# Measured gain: the same seed with and without this Skill

Agent: **Claude Haiku (Claude Code 2.1.337, headless `-p`)** as a stand-in — the platform runs DeepSeek
Harness, but our DeepSeek balance ran out (see the companion `literature-search` Skill for DeepSeek runs).
Same prompt and budget wording as the platform runtime (64 requests / 900 s); both arms with project settings
only, no MCP servers; the only difference is the Skill in the arm's `.claude/skills/`. One run per arm:
a qualitative check, not a score.
Case: our development case (not an official case), seed **EMPEROR-Preserved** (10.1056/NEJMoa2107038), real
API replies saved on 2026-12-05: Crossref `/works/{doi}` with reference lists for the seed, DELIVER and 7 papers
the seeds cite (1,886 reference entries in all), EuropePMC citation lists of both seeds (60 of 3,915 and 60 of
2,340), searches, a DELIVER EuropePMC record, a 3-entry RIS library.

| | without Skill | with Skill v1.0 | with Skill v1.1 |
|---|---|---|---|
| wall time / turns | 236 s / 20 | 180 s / 30 | **99 s / 19** |
| cost (Haiku) | $0.18 | $0.21 | **$0.03** |
| key papers present (EMPEROR-Reduced, DELIVER, DAPA-HF, PARAGON-HF, 2022 guideline) | 5 / 5 | 5 / 5 | 5 / 5 |
| papers in the delivered set | 16 | 45 (39 included, 6 uncertain; unjudged ones could pad the list) | 22 (20 included, 2 uncertain; only judged papers) |
| set grouped by relation to the seed | no | no | sources 8 · follow-ups 6 · parallel 6 · search-only 2 |
| entries with the edge (or related signal) and its file + position | 16 / 16 | 45 / 45 | 20 / 22 (2 search-only, labelled) |
| expansion recorded per level, stop reason | no | yes | yes |
| edge table | 169 edges inside the JSON | `edges.csv`, 2,006 attestations | `edges.csv` |
| related work | DAPA-HF argued in prose | Salton strength + shared papers | same |
| how follow-ups treat the seed (use / extend / synthesise / question) | no | no | yes, with the cue and its basis |
| network roles in `result.json` | no | lost (key collision, fixed) | foundational / bridge / recent |
| evidence paths | 1 in prose | 1 | 4 (automatic, seed → strongest related / farthest) |

Reading (v1.0): the base agent did a careful small job — every one of its 16 papers has an edge with a position. The
Skill run covered three times as many papers with the same per-paper evidence, recorded how the expansion
was pruned and why it stopped, delivered a reusable edge table and a network drawing, and quantified the
related-work signal instead of arguing it, in less wall time (more, cheaper tool turns).

**v1.6 (after v1.5 scored 59).** v1.5's `SKILL.md` (decide the parts, run search rounds first) scored 10 points
below v1.4, so v1.6 goes back to the v1.4 `SKILL.md` (the `--seeds` fix stays). Public scores of this task show what
one score is worth: authors with many attempts average about 69 (sd about 5); our six attempts average 64. One change in
v1.6, to what the reviewer reads: the written `result.json` was 150–320 KB with the case's own fields at the end and
the paper list and identity section written twice (`results` and `expanded_set`, `identity` and `identity_merges`).
Now the case's contract fields come right after `case_id` and `status`, every section is written once (the other name
points to it; `results` keeps a short index), each paper keeps its connection to the seed and up to 3 source positions (all in `evidence.csv`), the
identity section shows real merges only (two databases, a DOI-less record attached to a DOI, or conflicting fields;
plain repeats in lists of one kind are counted), and "same title, different work" needs the whole title to match (a shared main title such as "Heart failure
with preserved ejection fraction: …" with different subtitles is a common topic, not a name clash). The example's
`result.json` went from 152 KB to 85 KB with the same content. 22 tests.

**v1.5 (after v1.4 scored 69.3).** The two tasks of this series (学术文献检索, 引文追踪) describe their cases with the
same words — "query / reference / iteration / quality workflows and incremental import states" — and our companion
literature-search Skill, whose `SKILL.md` first decides which of these parts a task asks for, ranks first there (80).
This Skill only taught tracking, so the search rounds, library comparison and quality parts of a case were left to
the agent. v1.5 changes `SKILL.md` only: step 2 decides the parts (table of task words → command → output field),
step 3 runs plan → search → expand → search when retrieval, ranking or rounds are asked, step 4 is `trace`, then
review / judge / result as before. Code: `--seeds` takes several values separated by spaces (a Haiku run passed
`--seeds A B` and lost two turns). Local Haiku runs: the tracking-only case 72 s / 17 turns; a mixed case (search for
15 candidates + two seeds + library comparison + quality, real Crossref/EuropePMC replies) 92 s / 26 turns, two search
rounds (R2 added nothing, recorded), tracking, 15 judged papers, every contract field.

**v1.4 (after v1.3 scored 55.7).** v1.3 moved content out of `result.json` into a new `details.json` and renamed contract
sections; the platform score fell (70.7 / 63.3 / 67 → 55.7; repeated submissions of other entries vary by ±7, so part of this
is noise). v1.4 restores the v1.2 `result.json` layout and only adds: `edges.in_delivered_set` (every citation edge between
delivered papers, with file + position, inside `result.json`); contract fields named in Chinese (检索结果, 引用边, 证据路径,
去重与身份合并, 状态说明 …) or with uninformative names are mapped (before, they could come out `not_produced`); seeds
given as a structured case field; saved error replies (429 / 403 / 5xx / `status: failed` / HTML error pages) reported as
missing data (`api_error`, status `partial`) instead of being parsed as records; a failing step keeps the last valid
`result.json`; `trace` no longer stops when the local network is too small to draw (seed with one or two links). The
Skill description now says to run `start` before writing one's own scripts (one local Haiku run of v1.2 never opened the Skill).

**v1.3 (after v1.2 scored 67).** No change to tracking or judging; the deliverable is rewritten for the reviewer: `result.json` now opens with a summary and the seed object, lists inside it every citation edge among the delivered papers (and the edge each paper was reached by) with file + position — before, `edges` only pointed to `edges.csv` — gives contract fields real content instead of a copy of another section, and moves bulky logs to `details.json`; `result.md` opens with seed, scale, stop reason, evidence count and paths.

**Platform scores and v1.2.** Official scores (DeepSeek Harness, 3 cases × 3 runs): v1.0 70.7, v1.1 63.3 — lower,
although our local Haiku run of v1.1 was faster and as complete. The scoring logs are not visible to us, so v1.2
reverts the two v1.1 changes most likely to cost completeness and correctness and fixes one regression:
(1) unjudged candidates again fill the places after the judged ones (strongest evidence first, labelled
`unjudged`, never a bare DOI) instead of being dropped — an agent that judges only part of the list no longer
delivers a short set; (2) reading `review` (abstracts + exact edge) before judging is a required step again, not
optional — judging from the one-line list alone invites wrong calls; (3) edge columns are chosen by a fixed
priority (`citing` before `source`, `cited` before `reference`) and a column whose value is not an identifier is
skipped — v1.1 could take `source: "crossref"` as the citing paper. Kept from v1.1: one-call `trace`, relation
groups and reference lines, follow-up cues, seeds by PMID/PMCID/arXiv/OpenAlex/title, the extra source shapes and
the shared bug fixes (the companion literature-search Skill with only those fixes went 78.3 → 80).

**v1.0 → v1.1** (after the platform score 70.7): one `trace` call replaces hop / related / network / path / review
(turns 30 → 19, time 180 → 99 s, cost $0.21 → $0.03); the final list keeps only judged papers and is grouped by
relation to the seed with a ready reference line each; follow-ups carry a use / extend / synthesise / question cue;
seeds may be given by PMID, PMCID, arXiv id, OpenAlex id or title; more source shapes give edges (node-link graphs,
any citing/cited column names, publisher `citation_reference`, OpenAlex `referenced_works`, Semantic Scholar
reference/citation lists with intents and contexts); retitled versions and supplements are linked. Tests caught
and fixed: CSV tables crashed `start` (also in the companion literature-search Skill); a Semantic Scholar id got a
double prefix; "B. Kim" gave the wrong family name.

**Found by the v1.0 side-by-side run and fixed**: the result had two keys named `network` (citation-network roles
and "was the internet used"); the second overwrote the first, so the roles the agent computed did not reach
`result.json`. The internet field is now `network_access`; `test_cite.py` checks that the roles survive.

## Deterministic tests (`python3 -m unittest scripts/test_cite.py`)

22 tests (v1.6 added: contract fields first, each section written once. v1.4 added: error replies — Crossref `status: failed`, an S2 429 message, an HTML 403 page — reported as `api_error` with the case marked partial, while a README that mentions rate limits and a normal empty EuropePMC reply are not; `result.json` kept when building it crashes; Chinese contract names and a structured seed field; delivered-set edges with positions. v1.1 added: node-link graph with a reversed `cited_by` edge, `src,dst` table, publisher `citation_reference`, OpenAlex and Semantic Scholar edges with intents, seed found by title and by PMID, judged-only grouped final list with a follow-up cue, a retitled preprint linked to its journal version). The v1.0 set: the example end to end (level 1 keeps all 16 references of the seed, DAPA-HF reached at level 2 with
the edge position, a 2-hop indirect path with direction and evidence per hop, `edges.csv` rows all carry file
and position, every contract field present and `expanded_set` mapped to the results, a made-up DOI rejected,
network roles present in the result, `network.svg` and `network_mermaid.md` written); identity (preprint and journal version
linked with evidence, same title by another author 9 years earlier flagged as a different work, a correction
notice flagged, a reference entry merging without creating conflicts); graph (co-citation and coupling counted,
a directly linked paper excluded; level-1 keeps all, level-2 pruned to the cap, stop rule reported).
