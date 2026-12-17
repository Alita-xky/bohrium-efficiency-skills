# Side-by-side runs (our own cases, not the platform cases)

## 1.7.0 (2026-12-17): folders without a register

Cases 1 to 3 below all bring a register and a work order. Cases 4 to 10 do not: what replaces what, what was withdrawn and what is damaged is
written only in logs and mails. Case 4 is ours. Cases 5 to 10 were written, with their answer keys, by other models that did not know the Skill;
we checked the keys against the files. Folders 5 to 7 were used to find faults. Folders 8 to 10 were run for the first time after the code was frozen.

Checks passed, all runs (Claude Haiku in headless Claude Code, isolated):

| folder | no Skill | 1.6.0 | 1.7.0, first version | 1.7.0, final |
|---|---|---|---|---|
| 4 notes_only | 15, 12, 15 of 15 | 8, 9, 12 of 15 | — | 15 of 15 |
| 5 live_imaging | 22, 22 of 22 | 22, 19 of 22 | 20, 20 of 22 | 22, 22 of 22 |
| 6 battery_cathode | 19, 16 of 19 | 16 of 19 | 18, 18 of 19 | 18, 18 of 19 |
| 7 soil_respiration | 19 of 20 | 20 of 20 | 18 of 20 | 20, 20 of 20 |
| 8 elisa_cohort (unseen) | 18, 18 of 18 | 17, 17 of 18 | — | 18, 18 of 18 |
| 9 heat_sink_cfd (unseen) | 18, 18 of 19 | 19, 14 of 19 | — | 18, 18 of 19 |
| 10 ligand_synthesis (unseen) | 18, 18 of 19 | 18, 19 of 19 | — | 19, 18 of 19 |
| 8–10 together | 108/112 | 104/112 | — | 109/112 |
| 8–10, median seconds / USD | 100 / 0.024 | 106 / 0.036 | — | 90 / 0.028 |

Reading:

- **The submitted version was worse than no Skill** (folders 5, 8 and 9; on 7 and 10 it was one check better). The agent read the mail and judged correctly, but the tool asked for a line that names
  the file and refused the judgement, so the version table still said "current". Now the agent decides and the tool does the bookkeeping: it checks that file and line
  exist, keeps the sentence as evidence, marks a line that does not name the file as the agent's reading, and rebuilds the version table.
- On the unseen folders the new version is level with no Skill. The difference is 1 check of 112, which is within the spread between runs.
  **This is no evidence that the Skill is more accurate**, only that it no longer gets in the way. What it adds there is the passage behind every
  claim, checked quotes and the search record, which these checks do not count.
- Time is slightly shorter on the unseen folders (median 90 s against 100 s). Cost per run is about the same or higher with the Skill.
- What is still missed: the status of a withdrawn file on folders 9 and 10 (three of four runs), and one number on folder 6 (both runs).
- One or two runs per cell. All numbers: `benchmark/results/folders_without_register.csv`.

Cases 1 to 3 were repeated once with the new code: full marks in all three (84, 104 and 114 s). The five-run table below was measured with 1.6.0.

Retrieval on six public repositories (click, requests, black, MyST-Parser, instructor-training, pumpkin-book), real documents with their real earlier
versions, 371 questions, right passage first: 343 with 1.6.0, 368 with 1.7.0 (first three: 350 and 370); the old version never first. Without version
weights: 171, the old version first 199 times. Most of the gain comes from passages that are no longer cut in the middle of a list item; 15 of the questions are
the same sentence of the `requests` repository, so the gain counts it 15 times. On this repository, 146 questions: 125 and 126. Questions use words of the
text; paraphrases are not measured. Per repository: `benchmark/results/retrieval_real_files.csv`.

Citation check with injected faults on the same documents: right answers wrongly reported 6 of 350 with 1.6.0, 0 of 370 with 1.7.0; a wrong number or name found
342 of 350 and 369 of 370; changed quotes and old versions cited as current are all found. A statement turned into its opposite is still never found.

50 tests.

## 1.6.0 (2026-12-17): three cases, five isolated runs per arm, scored by script

| case (5 runs per arm) | runs with full marks | extras | seconds: median (range) | USD, median |
|---|---|---|---|---|
| 1: synthetic, English, 9 documents | 5/5 → 5/5 | 83 % → 100 % | 107 (86–115) → 45 (37–54) | 0.023 → 0.015 |
| 2: synthetic, Chinese, 9 documents | 5/5 → 5/5 | 60 % → 100 % | 152 (132–201) → 73 (46–80) | 0.037 → 0.025 |
| 3: real files, 13 documents | 0/5 → 5/5 | 50 % → 100 % | 183 (123–770) → 78 (54–85) | 0.040 → 0.027 |

Left of each arrow: without the Skill; right: with it. Score = checks asked for by the task, the work order or the output contract
(`benchmark/score.py`, no model). "Extras" = checks nobody asked for (lost documents marked in the index, access marks kept, an unregistered file
reported); they are not part of the score. Per run: `benchmark/results/side_by_side.csv`.

Reading:

- The two synthetic cases are too easy to separate the arms by quality: the agent alone has full marks in all ten runs.
- On real files the agent alone left out the same document five times out of five: two documents are registered with the same hash and only one
  file is left. In at least three runs it saw that the hashes are equal, took that for a registration error and listed the second document as missing. The gold standard
  follows the registered hash. If one does not accept that, the three cases show no difference in quality, only in time, cost and records.
- Time and cost are lower with the Skill in all three cases (medians). One baseline run took 770 s: it waited for a background check of its own until the time limit.
- Limits: Claude Haiku in headless Claude Code stands in for DeepSeek Harness (no DeepSeek balance locally); cases, gold standard and scorer are
  our own; five runs per cell. The Skill was improved by reading trial runs on these same three cases, so its full marks are not an independent test.

How the comparison was corrected before these numbers were taken:

- An earlier batch of 30 runs was thrown away: the runs were not isolated, and one baseline run listed folders of other runs. Now every run is
  inside a system sandbox that blocks the gold standard, other runs and the repository.
- The scorer was corrected in favour of the baseline several times (a work-order item split into several records, a correct answer that cites the
  data file instead of the report, a step declined with a reason, the same fault counted twice, things the task does not ask for). Before that the
  baseline looked 4 to 9 points worse than it was (95.4 and 91.4 instead of 99.4 and 100 on the same runs).

Citation check with injected faults (`benchmark/ablation_qa.py`, 40 questions, 12 kinds of answers): ten kinds of fault are reported 40 times out
of 40, two kinds of correct answers are never reported, and **a statement turned into its opposite with the numbers kept is never found (0 of 40)**.

Retrieval, right passage first: synthetic 40 of 40 (without version weights 14, without headings 15, without the case's short names 26); real
documents with their real earlier versions, 142 questions: 133 first, 137 in the first three, the old version never first (without version weights:
94, the old version 42 times; without headings: no difference). Before 1.6.0: 1 of 40 on the synthetic set, because headings and alias records came
first. The questions use words of the text, so paraphrases are not measured. Real documents: this repository at commit 06bfcbb.

Found by reading a trial run on real files: pieces of one long paragraph shared a passage id, so a correct quote could be compared with another
piece. Ids are unique since 1.6.0. Text written by the agent no longer replaces the tool's records, and a table row is quoted as it stands in the
file. The Skill arms above were run with the final code; the baseline runs do not depend on it. 37 tests.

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

Case: `benchmark/make_repair_case.py` (synthetic): nine registered documents, aliases, an administrative version note,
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


Case: `benchmark/make_dev_case.py` (synthetic: 19 files — a manuscript in four versions incl. a damaged v3 and an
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
