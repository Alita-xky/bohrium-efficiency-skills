# Side-by-side runs (development case, not the platform cases)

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

Case: `dev/make_repair_case.py` (synthetic): nine registered documents, aliases, an administrative version note,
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


Case: `dev/make_dev_case.py` (synthetic, 19 files covering the six elements of the task: file types, metadata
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
