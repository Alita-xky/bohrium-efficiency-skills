# Side-by-side runs (our own cases, not the platform cases)

## 1.5.0 (2026-12-17): folders without a register

Cases 1 to 3 below all bring a register and a work order. Cases 4 to 10 do not: what replaces what, what was withdrawn and what is damaged is
written only in logs and mails. Case 4 is ours. Cases 5 to 10 were written, with their answer keys, by other models that did not know the Skill;
we checked the keys against the files. Folders 5 to 7 were used to find faults. Folders 8 to 10 were run for the first time after the code was frozen.

Checks passed, all runs (Claude Haiku in headless Claude Code, isolated):

| folder | no Skill | 1.4.0 | 1.5.0, first version | 1.5.0, final |
|---|---|---|---|---|
| 4 notes_only | 15, 12, 15 of 15 | 8, 8, 8 of 15 | — | 15 of 15 |
| 5 live_imaging | 22, 22 of 22 | 19, 19 of 22 | 20, 20 of 22 | 22, 22 of 22 |
| 6 battery_cathode | 19, 16 of 19 | 14 of 19 | 17, 17 of 19 | 19, 19 of 19 |
| 7 soil_respiration | 19 of 20 | 20 of 20 | 18 of 20 | 20, 20 of 20 |
| 8 elisa_cohort (unseen) | 18, 18 of 18 | 14, 17 of 18 | — | 17, 18 of 18 |
| 9 heat_sink_cfd (unseen) | 18, 18 of 19 | 14, 14 of 19 | — | 19, 19 of 19 |
| 10 ligand_synthesis (unseen) | 18, 18 of 19 | 13, 17 of 19 | — | 19, 19 of 19 |
| 8–10 together | 108/112 | 89/112 | — | 111/112 |
| 8–10, median seconds / USD | 100 / 0.024 | 71 / 0.024 | — | 76 / 0.027 |

Reading:

- **The submitted version was worse than no Skill** (folders 5, 6 and 8 to 10). The agent read the mail and judged correctly, but the tool asked for a line that names
  the file and refused the judgement, so the index still said "current". Now the agent decides and the tool does the bookkeeping: it checks that file and line
  exist, keeps the sentence as evidence, marks a line that does not name the file as the agent's reading, and rebuilds versions, index and library.
- On the unseen folders the new version is level with no Skill. The difference is 3 checks of 112, which is within the spread between runs.
  **This is no evidence that the Skill is more accurate**, only that it no longer gets in the way. What it adds there is the checked library, hashes, log and
  restore script, which these checks do not count.
- Time is shorter on the unseen folders (median 76 s against 100 s). Cost per run is about the same or higher with the Skill.
- What is still missed: one status in one run on folder 8 (a plate whose data are void was listed without that status).
- One or two runs per cell. All numbers: `benchmark/results/folders_without_register.csv`.

Cases 1 to 3 were repeated once with the new code: full marks in all three (38, 63 and 62 s). The five-run table below was measured with 1.4.0.

Restore rules on six public repositories (click, requests, black, MyST-Parser, instructor-training, pumpkin-book; 2880 documents, 2598 of them with a good
copy somewhere), right / wrong content delivered as the document: recorded hash 2598 / 0; newest backup 1386 / 1092; any file of the same name
1502 / 1377; whatever lies at the path 684 / 1080. With the hash missing in a third of the register: 2245 / 0 (the rest is left open).
Per repository: `benchmark/results/restore_public_repositories.csv`.

Version chains on the real files of those repositories (864 documents, each with an earlier version under another name): two ways of naming: pairs not
recognised 134 → 22; two pairs of different documents are still put together, as before.
Plain checkouts in which nothing is withdrawn: files wrongly marked withdrawn or damaged 74 → 1 (this repository).

64 tests.

## 1.4.0 (2026-12-17): three cases, five isolated runs per arm, scored by script

| case (5 runs per arm) | runs with full marks | extras | seconds: median (range) | USD, median |
|---|---|---|---|---|
| 1: synthetic, English, 9 documents | 5/5 → 5/5 | 83 % → 97 % | 107 (86–115) → 32 (31–38) | 0.023 → 0.014 |
| 2: synthetic, Chinese, 9 documents | 5/5 → 5/5 | 60 % → 100 % | 152 (132–201) → 56 (45–63) | 0.037 → 0.020 |
| 3: real files, 13 documents | 0/5 → 5/5 | 50 % → 100 % | 183 (123–770) → 59 (45–67) | 0.040 → 0.021 |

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

Restore rules on 40 randomly damaged libraries, 480 documents per row (`benchmark/ablation_restore.py`, right / wrong content delivered as the document):

| rule | synthetic files | real files with their real earlier versions |
|---|---|---|
| recorded hash (this Skill) | 437 / 0 of 437 recoverable | 433 / 0 (431 had a good copy of their own, 2 more got theirs from another document with the same content) |
| newest backup | 242 / 181 | 216 / 196 |
| any file of the same name | 239 / 240 | 226 / 253 |
| whatever lies at the path | 124 / 170 | 97 / 199 |
| this Skill, hash missing for a third | 367 / 0 | 366 / 0 |

"Right" means the recorded hash, so the first row cannot be wrong by construction; the table shows what the other usual rules cost and that
without a hash the Skill reports "not confirmed" instead of delivering wrong content.
First run on real files, before the fixes of 1.4.0: 413 of 431, and 4 of the first 12 libraries had wrong reports. Case 3 through the released
1.3.1 shows the same faults: a data file was taken for a register (22 documents instead of 13) and one of two equal documents was left out, the
same document the agent alone leaves out.

Found by reading the 60 Skill runs of two earlier rounds, which the scorer had passed or nearly passed: a right answer (41) with the evidence line
of the row next to it (12); text written by the agent that replaced complete records of the tool (6 runs); answers of the kind "not in the
materials" labelled `supported`. All three are fixed and covered by tests, and the Skill arms above were run again with the final code. The baseline
runs do not depend on the Skill's code and were kept. 54 tests.

## 1.3.1 (2026-12-16): two problems of 1.3.0 fixed

1. `rfl.py` had one f-string with nested quotes of the same kind, valid only from Python 3.12 on: on an older Python the
   tool stopped at import. 1.3.0 had been tested on 3.14 only. `repair.py` also used `dict | dict` (3.9+).
2. On a machine without `pdftotext` no PDF text was read at all (it was reported), so titles and version comparison of
   PDFs rested on file names and metadata. The new built-in reader (`pdftext.py`) follows the page tree, decodes fonts
   by their own tables, and reports text it cannot decode. Against `pdftotext` on 15 real PDFs: 13 files gave 93-100 %
   of the distinct words and equal page counts; 2 files without character tables were reported as unreadable.
3. Found by a kb-qa trial run with Claude Haiku (both Skills write this table with the same code): `library_index.csv`
   used internal ids and listed the set-aside wrong file and the old index as documents, so the agent wrote its own
   script to replace it. Now there is one record per document in the case's ids, with status; a missing document stays
   listed. In a run of this Skill afterwards (11 turns, 41 s, $0.016) the agent used the tool's index as it was. One
   run: no speed claim.

Also fixed: an empty xlsx cell shifted the following values by one column; tabs and entities in docx, entities in html.

Checked: 42 tests and four complete cases (one process per command, read-only install, ground truth compared) on Python
3.8, 3.9, 3.10, 3.11, 3.12, 3.14 (macOS) and 3.11 (Linux), each with and without `pdftotext` (Linux: without).
The comparison below was measured with 1.3.0 on Python 3.14 with `pdftotext`; the steps have not changed since.

## 1.3 (2026-12-16): repair of an existing library

Case: `benchmark/make_repair_case.py` (synthetic): nine registered documents, aliases, an administrative version note,
metadata, four searches and eight work-order items, all written inside `case.json`; a stale index, one lost file
with a good backup, one file overwritten by a placeholder, one document (DOC-99) that exists nowhere.
Before 1.3 the tool did not read what the case itself declares: titles and authors stayed empty, aliases, version
note and work order were ignored and the placeholder was not noticed.

| | without Skill (2 runs) | with Skill 1.3 (2 runs) |
|---|---|---|
| wall time (s) | 254 / 99 | 61 / 119 |
| turns | 18 / 7 | 11 / 11 |
| cost (USD) | 0.031 / 0.023 | 0.022 / 0.021 |
| lost and overwritten file restored, hash equal to the recorded one | yes | yes |
| rebuilt index: rows that point to a delivered file with the listed hash | 9 of 9 / 9 of 10 (DOC-99 kept as a row without a hash) | 9 of 9 / 9 of 9, re-read by the tool; the removed DOC-99 row is logged |
| four searches | correct | correct |
| DOC-99 | reported as not recoverable | reported as not recoverable, row change logged |
| wrong content that was replaced | not kept in the output | set aside in `library/_quarantine/` |
| also delivered | hash list in one run, nothing in the other | `index_changes.csv` (old → new per row), operation log, `recovery.sh` tried out on a deleted file, checksums, verified archive |

Reading: a strong general agent repairs this small library correctly on its own. The Skill does not change the
answer here, and it is not reliably faster: the wall times of the two arms overlap. It was slightly cheaper in both
runs, and it delivers the same checkable records every time, which the baseline did not.
Wall times are noisy in both directions: the first baseline run lost about 120 s to its own whole-disk `find /` for
the missing file, and in the second run of the library Skill two plain commands stalled for about 33 s each. Two runs per arm are too few for a spread. The first Skill run used the working copy just before the last
wording changes, the second the released code. Agent: Claude Haiku, headless Claude
Code, the platform's runtime-contract prompt (64 requests / 900 s). The platform runs DeepSeek Harness; no
DeepSeek run was possible locally, so this is a stand-in comparison, and the case is our own synthetic one.

**What the trial runs changed.** In the first run with a draft of 1.3 (122 s, 23 turns, $0.040: dearer than the baseline)
the agent noticed that the tool credited "a note in the case" for a decision that really came from the hash check;
the case has no such note. The evidence now names the hash check, wrong content that was replaced is listed apart from
versions, a removed index row is also named in `unresolved`, and everything left for the agent is prepared in one
`todo.json` with ids and evidence. 31 tests.

## Earlier versions: ingest case

**1.2 (2026-12-12).** Shorter `result.json` (one record per line, hashes as their first 16 hex digits, long lists cut with a pointer). Haiku on the development case: 52 s, 16 turns, $0.019.

**1.1 (same day).** `auto` runs start → ingest → verify → ask → archive → result in one call (3–5 tool calls
instead of 7–10, for the 64-request platform budget); re-ingesting with a changed plan first takes back the
copies of the previous ingest; PDF metadata through `pdfinfo` (Info dictionaries inside compressed object
streams); questions are also read from the case's task text (`Q1: …?`). 17 tests.


Case: `benchmark/make_dev_case.py` (synthetic, 19 files covering the six elements of the task: file types, metadata
fields, directory levels, duplicates, version differences, permissions and sources — plus an alias table,
administrative version notes, a metadata table, a partly stale old index and three questions).
Agent: Claude Haiku, headless Claude Code, same prompt as the platform's runtime contract (64 requests /
900 s), one run per arm. The platform itself runs DeepSeek Harness; no DeepSeek run was possible locally
(no API balance), so these numbers are a stand-in, not the official comparison.

| | without Skill | with Skill 1.0 |
|---|---|---|
| wall time | 177 s | **59 s** |
| turns | 12 | 19 |
| cost | $0.041 | **$0.022** |
| contract fields present | 10 / 10 | 10 / 10 |
| files ingested, each copy re-hashed | 14 identical copies; hashes in its own log | 16 copies (incl. the 2 unpacked archive members), every copy re-hashed (`verify`: 16/16) |
| exact duplicates (2 planted) | 2 found by hash | 2 found by hash, recorded with `duplicate_of`, not copied |
| version chain (v1 → v2 → v3 damaged → final; XRD → XRD_fixed) | correct, with a text diff | correct, with the note line that decided each step, roles current / older / deprecated |
| damaged files | truncated PDF **and** the header-only PNG | truncated PDF (the PNG check was missing; added after this run: PNG/JPEG/GIF end markers) |
| no-permission file | reported, not copied | reported, not copied, status kept `partial` (fixed after this run: it said `complete`) |
| old index (4 rows planted: ok / moved / changed / missing) | checked | checked, four states, with the copy each row was found as |
| recovery | advice in text | `recovery.sh` (`restore <id>`, `undo`), `SHA256SUMS`, `library_index.csv` |
| archive | zip written | zip written, every member re-read and compared with the manifest hash, `.sha256` of the zip |
| answers to the 3 questions | correct, with evidence | correct, with evidence (note lines, version order, hashes) |

Reading: a strong general agent can do this case by writing its own scripts; the Skill makes the same
work three times faster and half the cost, and makes the result shape the same every time (manifest
columns, version evidence, operation log, recovery script, verified archive). The baseline exposed one
missing check (image integrity); the agent using the Skill itself objected that the status said `complete`
although a file had been skipped. Both were fixed the same day and the tests now cover them.

Deterministic tests: `python3 -m unittest scripts/test_rfl.py` — 17 tests on the development case (1.1 added the one-call auto run, re-ingest with a new template, questions in the task text; every
file has a fate, duplicates by content, version chain and current version, damaged PDF, template paths
and `_versions/`, metadata sources, archive members, old-index states, search ranks the current
manuscript first, contract-first result with `partial` status, idempotent re-run) plus unit tests.
