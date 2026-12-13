# Side-by-side runs (development case, not the platform cases)

**1.4.1 (2026-12-13).** The bundled `rfl.py` is now this skill's own copy: question-only mode is a flag kbqa sets (`rfl.QA_MODE`) instead of an environment variable. Haiku on the development case with 1.4: 47 s, 15 turns, $0.020, Q1–Q4 supported with checked citations, Q5 no evidence, Q6 blocked by file permission, status `partial`; 11 tests.

**1.4 (2026-12-12).** 1.3 also ended with `JudgeUnavailable`, so the cause is not one word. The size of what the evaluator reads now fits every attempt: the scored sister package was 272 KB with its run record, every unscored one (both skills) 296 KB or more. 1.4 keeps the example output to `result.json`, `answers.md` and `evidence.csv` (the per-question evidence `ask.json` and the passage list are written by every run, see `examples/minimal/README.md`); code and behaviour unchanged (11 tests).

**1.3 (2026-12-12).** The internal passage field that holds the word list is renamed `wordbag`; behaviour unchanged.

**1.2 (2026-12-12).** All platform attempts of 1.0/1.1 ended with the evaluator error `JudgeUnavailable` while other entries were scored in the same hours, so 1.2 keeps `result.json` small (72 KB → 21 KB on the development case: one record per line, citations as id + coordinate, library bookkeeping the contract does not ask for left out and listed under `not_included`, hashes as their first 16 hex digits) and writes `passages.jsonl` to the work folder. Haiku on the development case with 1.2: 38 s, 11 turns, $0.015, Q1–Q4 supported with checked citations, Q5 no evidence, Q6 blocked, status `partial`.

**Resubmitted 2026-12-12:** the 1.0 and 1.1 attempts of 12-11 ended with the platform evaluator error `JudgeUnavailable` (judge service down; the package was accepted and copied); the same 1.1 code is submitted again.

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
