# Side-by-side runs (development case, not the platform cases)

**1.2 (2026-12-12).** All five platform attempts of 1.0/1.1 on this challenge and the sister QA challenge ended with the evaluator error `JudgeUnavailable` while other entries were scored in the same hours, so 1.2 removes what set this package apart: `result.json` is the short form (one record per line, 66 KB → 35 KB on the development case; hashes as their first 16 hex digits, full values in `SHA256SUMS` / `manifest.csv`; long lists cut with a pointer), `manifest.json` moved to the work folder as `manifest_full.json` (also in the archive), the example outputs carry shortened hashes, and the test file with no read permission is called `restricted_raw.dat`. Haiku on the development case with 1.2: 52 s, 16 turns, $0.019, status `partial` (the unreadable file is skipped and reported); the 17 tests now also check that result.json stays under 45 KB and holds no full hashes.

**Resubmitted 2026-12-12:** the 1.0 and 1.1 attempts of 12-11 ended with the platform evaluator error `JudgeUnavailable` (judge service down; the package was accepted and copied); the same 1.1 code is submitted again.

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
