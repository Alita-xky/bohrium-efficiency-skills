# Side-by-side runs (development case, not the platform cases)

## 1.5.1 (2026-12-16): two faults of 1.5.0 fixed

1. `rfl.py` had one f-string with nested quotes of the same kind, valid only from Python 3.12 on: on an older Python the
   tool stopped at import. 1.5.0 had been tested on 3.14 only. `repair.py` also used `dict | dict` (3.9+).
2. On a machine without `pdftotext` the built-in PDF reader dropped every line whose text contained brackets, without
   saying so. In the development case the current "36 h (corrected time axis)" was
   lost and the superseded 48 h was ranked first. This fault was present since 1.0.
   The new reader (`pdftext.py`) follows the page tree, decodes fonts by their own tables, and reports text it cannot
   decode. Against `pdftotext` on 15 real PDFs: 13 files gave 93-100 % of the distinct words and equal page counts;
   2 files without character tables were reported as unreadable.
3. Found by a trial run with Claude Haiku on the fixed code: `library_index.csv` used internal ids and listed the
   set-aside wrong file and the old index as documents, and the right index sat below the search statistics in
   `result.json`. The agent wrote its own script to replace it (15 turns, 152 s, $0.035). Now there is one record per
   document in the case's ids, with status; a missing document stays listed. In the next run (14 turns, 92 s, $0.026)
   the agent used the tool's index as it was. One run each: no speed claim.

Also fixed: an empty xlsx cell shifted the following values by one column; tabs and entities in docx, entities in html.

Checked: 30 tests and four complete cases (one process per command, read-only install, ground truth compared) on Python
3.8, 3.9, 3.10, 3.11, 3.12, 3.14 (macOS) and 3.11 (Linux), each with and without `pdftotext` (Linux: without).
The comparison below was measured with 1.5.0 on Python 3.14 with `pdftotext`; the steps have not changed since.

## 1.5 (2026-12-16): repair first, then answer

Case: `dev/make_repair_case.py` (synthetic): nine registered documents, aliases, an administrative version note,
metadata, four searches and eight work-order items, all written inside `case.json`; a stale index, one lost file
with a good backup, one file overwritten by a placeholder, one document (DOC-99) that exists nowhere.

| | without Skill (2 runs) | with Skill 1.5 (2 runs) |
|---|---|---|
| wall time (s) | 254 / 99 | 55 / 53 |
| turns | 18 / 7 | 17 / 15 |
| cost (USD) | 0.031 / 0.023 | 0.022 / 0.019 |
| four searches | correct | correct |
| citations | file name and quoted sentence, not checked by a program | passage ids, every quote found verbatim by the checker, version role per citation |
| evidence for the overwritten report | from the backup copy, matched by hash | the same, cited as the restored copy |
| lost and overwritten file restored; rebuilt index | yes; 9 of 9 rows true / 9 of 10 (DOC-99 kept as a row without a hash) | yes; 9 of 9 rows true in both, re-read by the tool |
| DOC-99 (nowhere) | reported | reported, and the search that needs it is `no_evidence` |

Reading: a strong general agent handles this small case correctly on its own. Both runs with the Skill were shorter
and cheaper than both runs without it, and the citations can be checked by id.
Wall times are noisy in both directions: the first baseline run lost about 120 s to its own whole-disk `find /` for
the missing file, and in the second run of the library Skill two plain commands stalled for about 33 s each. Two runs per arm are too few for a spread. The first Skill run used the working copy just before the last
wording changes, the second the released code. Agent: Claude Haiku, headless Claude
Code, the platform's runtime-contract prompt (64 requests / 900 s). The platform runs DeepSeek Harness; no
DeepSeek run was possible locally, so this is a stand-in comparison, and the case is our own synthetic one.

**What the trial runs changed.** In the first run with a draft of 1.5 (125 s, 20 turns, $0.035) the agent noticed that the tool
credited "a note in the case" for a decision that really came from the hash check; the case has no such note. The
evidence now names the hash check, replaced wrong content is listed apart from versions, `search_results` holds the
answers instead of the ranking, and work-order items left for the agent are listed in `ops.json`. A case that only
asks questions is not repaired; its stale index is only reported. 16 tests.

## Earlier versions: question case

**1.2–1.4.1 (2026-12-12/13).** Shorter `result.json` (72 KB → 21 KB on the development case), passages in the work folder, own copy of `rfl.py`. Haiku on the development case with 1.4: 47 s, 15 turns, $0.020, Q1–Q4 supported with checked citations, Q5 no evidence, Q6 blocked by file permission.

**1.1 (same day).** `auto` = start + ask for every question + `answers.draft.json` (per question: status from
the suggested level, claims citing the best current passages with a verbatim sentence or the whole table row
as quote, the older version's sentence when versions disagree). The agent rewrites the draft; an answer still
marked `"draft": true` never passes the check. Shared `rfl.py` 1.1 (pdfinfo metadata, questions from the task
text). 11 tests.


Case: `dev/make_dev_case.py` (synthetic: 19 files — a manuscript in four versions incl. a damaged v3 and an
identical copy of v2, a report and its byte-identical backup, raw XRD data and a corrected version, a
supplementary table inside a zip, a file without read permission, alias table, version notes, metadata table;
6 questions: needs the current version (versions disagree: 48 h vs 36 h), metadata table, Chinese report,
table inside a zip, nothing in the library (band gap), the needed file is unreadable).
Agent: Claude Haiku, headless Claude Code, the platform's runtime-contract prompt (64 requests / 900 s),
one run per arm. The platform runs DeepSeek Harness; no DeepSeek run was possible locally, so this is a
stand-in comparison.

| | without Skill | with Skill 1.0 |
|---|---|---|
| wall time | 78 s | 61 s |
| turns | 10 | 15 |
| cost | $0.021 | $0.021 |
| answers (6) | all sensible; Q1 current value 36 h with the 48 h history | all sensible; same Q1 answer; Q3 flagged as conflicting (report says 48 spectra, library holds 2 XRD files) |
| citation form | free text per claim ("page 1, body line 4"; line counted by the agent) | passage id per claim (`F011:p1:¶1.1`) resolving to file · document vX/Y (role) · page · paragraph · lines, plus sha256 |
| citations checked by a program | no | yes: id exists, quote found verbatim, shared words, superseded-version warning |
| re-check material | result.json only | result.json + answers.md + evidence.csv (one row per citation) + passages.jsonl (every passage with coordinates) |
| no-evidence / blocked | stated in text | levels `no_evidence` / `blocked` with `missing`, and the unreadable file named |
| status | partial | partial (Q6 blocked by the unreadable file) |

Reading: a strong general agent answers this small case well but leaves citations that a reader must
re-locate by hand (line numbers it counted itself, no quote check). With the Skill every claim carries a
stable passage id whose text is in `passages.jsonl`, quotes are verified, citations of superseded versions
are caught, and gaps carry a level and what is missing. Speed and cost are similar on this small case; the
benefit is verifiability. The weaker platform model is expected to profit more from the fixed procedure
(retrieval, coverage, conflict and blocked-file hints are computed, not reasoned).

Tests: `python3 -m unittest scripts/test_kbqa.py` — 11 tests (1.1 added: auto run and answer draft — an unedited draft fails, the edited draft quotes pass; coordinates of PDF/DOCX/CSV passages,
identical copy folded, unsearchable files named with the reason, suggested levels incl. insufficient and
blocked, version conflict found, answer checker catches unknown ids / missing quotes / superseded versions,
contract-first result with `complete` only when all questions are answered and none is blocked, word splitter,
contract-name mapping, sentence pieces).
