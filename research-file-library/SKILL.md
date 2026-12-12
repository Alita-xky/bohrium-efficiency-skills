---
name: research-file-library
description: "科研资料入库、版本管理与归档 (research file ingestion, versioning and archiving) — use this first for any case (/input/case.json + task.md) that hands over a batch of research files to organise, ingest, deduplicate, version, describe with metadata, index, search, repair/recover or archive (资料入库, 目录整理, 元数据, 去重, 版本链, 别名, 版本说明, 旧索引修复, 检索问题, 归档包, 交接). Run scripts/rfl.py (start → ingest → verify → ask → archive → result) before writing any script of your own: it inventories every file with sha256/size/type/permissions, reads fields from documents, companion tables and file names with the source of each value, judges duplicates by content (sha256) and versions by notes/version numbers/dates/content, copies into a template-driven library without moving or overwriting anything, re-hashes every copy, logs every operation with a recovery script, checks an old index, searches the library for the case's questions, builds a verified archive, and writes /app/output/result.json with case_id and every output_contract field."
---

# 科研资料入库、版本管理与归档

Deliver a library that someone else can check file by file: **every input file has a recorded fate**
(copied and hash-verified, recorded as a duplicate of another file, or skipped with the reason), **every
metadata value says where it was read**, and **every duplicate/version decision rests on content or a
note, never on the file name alone**. Sources are only read — never moved, renamed or overwritten.
Budget 64 requests / 900 s: a normal run is **3–5 tool calls** with `auto`. Every command updates
`result.json`, so a usable partial result exists from the first call.

```
R="python3 /skills/weekly-skill/scripts/rfl.py --case /input/case.json --work /app/work --out /app/output"
```
Use absolute paths. If the files are not next to case.json, add `--materials /path/to/folder`.
`rfl.py <command> --help` lists the options; there is no need to read the code.

## Fast path (use this unless the task needs something special)

1. Read `/input/case.json` and the task.
2. **`$R auto`** — one call: `start` → `ingest` (layout from the case, else `{category}/{doc}/{name}`) →
   `verify` → `ask` for the case's questions → `archive` → result. Read the whole digest it prints.
3. If the layout, naming, categories or a version decision is not what the task asks: write
   `/app/work/plan.json` (below) and run `$R ingest --plan /app/work/plan.json` then `$R verify` — the copies
   of the previous ingest are taken back first, nothing is duplicated.
4. If the case has questions: write `/app/work/answers.json` (step 5 below) from the `ask` output.
5. **`$R result --answers /app/work/answers.json --final`** (without `--answers` when there are no questions).
   Read the self-check line; fix what it names.

## Steps one by one (what `auto` does, and how to redo a part)

1. **Read `/input/case.json` and the task**, then **`$R start`**. Read its digest: files and types,
   problems (damaged, empty, no permission, extension ≠ content, symlinks, unsafe archive members),
   companion tables (metadata / aliases / old index) and how many rows matched files, version statements
   found in notes, documents with several versions (order and why the current one is current), exact
   duplicates, old-index check, missing fields, the rules found (layout template, retention, access),
   the questions found, and the contract fields.
2. **Check the rules.** If the task states a directory layout, naming rule, version policy or
   categories that the digest did not pick up (or picked up wrongly), write `/app/work/plan.json` and use
   `--plan` in step 3:
   ```json
   {"template": "{project}/{year}/{category}/{name}", "old_versions": "subfolder", "old_versions_dir": "_versions",
    "duplicates": "record_only", "retention": "10 years", "access": "lab-internal",
    "doc_names": {"D008": "perovskite_manuscript"}, "overrides": {"F012": {"category": "raw_data", "year": "2023"}}}
   ```
   Template fields: `category doc doc_id name stem ext year project author version type date instrument`.
   A field with no value becomes `unknown-<field>` (never guessed); give it in `overrides` only when the
   task or a file says so.
   If a version decision in the digest contradicts the task or a note you read, do not edit files —
   report it in step 6 (`fill`) and in your answer.
3. **`$R ingest [--plan /app/work/plan.json]`** — copies the current version of each document to the
   template path, older versions into `_versions/` beside it (`__v1`, `__v2_deprecated`), records exact
   duplicates without copying them, never overwrites (name clashes get `__2`), re-hashes every copy,
   writes `manifest.csv/json`, `versions.json`, `ops.jsonl`, `recovery.sh`, `SHA256SUMS`,
   `library_index.csv`, `directory_tree.txt`. Read the skipped / failed / conflict lines it prints.
4. **`$R verify`** — re-hashes the delivered copies (must say all consistent).
5. **Questions.** `$R ask --all` (questions found in the case) or `$R ask "question 1" "question 2"`.
   Each candidate shows the file, whether it is the current version, its library path and the matched
   fields with their sources. Then write `/app/work/answers.json`:
   ```json
   [{"id": "questions[0]", "question": "...", "answer": "perovskite_submitted_final.pdf (D008, current)",
     "files": ["F005"], "evidence": "version_notes.txt line 3 says final; versions.json D008 order v1→v2→v3(deprecated)→final"}]
   ```
   Answer only from what the candidates and files show; "not in the materials" is a valid answer.
6. **`$R archive`** when the task asks for archiving / hand-over / packaging (cheap; do it unless told not to).
7. **`$R result --answers /app/work/answers.json --final`** (add `--fill /app/work/fill.json` for contract
   fields that need your own text, e.g. `{"summary": "..."}`). Read the self-check line and fix what it
   names. `status` becomes `complete` only when everything is ingested and verified and the questions are
   answered.

## How decisions are made (and written down)

| decision | rule | where it is recorded |
|---|---|---|
| duplicate | identical sha256 only; one copy is ingested, the others point to it | `duplicates`, manifest `duplicate_of` |
| same document | alias table rows, notes naming two files, same DOI, same title, same text after normalisation, same name once version/date/copy marks are removed (only for files of the same kind), text overlap ≥ 0.5 | `versions[].grouped_because` |
| version order | notes saying which is newer win; else version numbers (both files), "final" after drafts, dates in notes/names, embedded dates, modification time last | `supersedes[].because`, `conflicts` when signals disagree |
| current version | a note naming it current/final; else the latest version that is not deprecated or damaged | `versions[].current_because` |
| metadata value | curated table row > embedded document property > text line > file name; the other values are kept | `metadata[].<field>_from`, `<field>_other_values` |
| old index | each listed path + hash: ok / changed / moved or renamed / missing / recoverable from another copy; files not in the index | `index.old_index_check`, `recovery` |

## Honest status

- Damaged (truncated PDF, broken zip), empty, unreadable, no-permission and symlinked files are never
  silently dropped: they appear in `manifest` with `skipped` and the reason, and in `failures`.
- A note's claim (e.g. "X is a copy of Y") is checked against the hashes; when they disagree the
  digest shows it and `result.json` keeps both.
- Missing metadata stays missing (`metadata[].missing`); nothing is invented.
- Not enough disk space → ingest stops before copying and says so.

## Output (`/app/output`)

`result.json` — `case_id`, `status`, then the case's own `output_contract` fields (any names, Chinese or
English, mapped in `contract_map`), then `summary`, `inventory`, `manifest`, `directory`, `metadata`,
`versions`, `duplicates`, `checksums`, `operations`, `provenance`, `permissions`, `failures`, `recovery`,
`index`, `answers`, `archive`, `rules_applied`, `status_notes`, `uncertainty`, `change_records`.
result.json is the short form (one record per line, about 35 KB for 19 files; hashes as their first 16 hex
digits; long lists cut with a pointer); the full records are the side files. Next to it: `library/`, `manifest.csv`, `versions.json`, `ops.jsonl`, `recovery.sh`,
`SHA256SUMS`, `library_index.csv`, `directory_tree.txt`, `archive/<case>_archive.zip` (+ `.sha256`),
`result.md`. Never edit `result.json` by hand: change plan/answers/fill and rerun the command.
