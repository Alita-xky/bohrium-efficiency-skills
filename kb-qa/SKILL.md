---
name: research-kb-qa
description: "带版本和段落引用的科研知识库问答 (source-linked question answering over a research file library) — use this first for any case (/input/case.json + task.md) that asks questions about a set of project files (多文件检索, 带来源引用的问答, 证据回链, 不确定性提示, 版本差异, 重复副本, 权限受限, 资料没有依据时说明缺什么). Run scripts/kbqa.py (start → ask → answer → result) before writing any script of your own: it inventories every file (sha256, type, permissions, duplicates by content, version chains from notes/version numbers/dates), cuts every readable file into passages with coordinates (file · document version · page · paragraph · lines, table rows), retrieves with BM25 preferring current versions and folding identical copies, reports per question the evidence, coverage of the question's words, missing words, conflicts between versions/files and unreadable files it depends on, then checks every citation and verbatim quote of your answer and writes /app/output/result.json with case_id and every output_contract field."
---

# 带版本和段落引用的科研知识库问答

Every key claim in an answer must point to **a passage id** that resolves to a file, a document version
(current / older / deprecated / damaged), a page or paragraph and lines — and, when possible, a **verbatim
quote** that the checker finds in that passage. When the library has no support, say so and say what is
missing; when versions or files disagree, say which is current and what changed; when a needed file
cannot be read, say which and why. Budget 64 requests / 900 s: a normal run is **4–6 tool calls** with `auto`.

```
K="python3 /skills/weekly-skill/scripts/kbqa.py --case /input/case.json --work /app/work --out /app/output"
```
Absolute paths. Files not next to case.json → add `--materials /path`. `kbqa.py <command> --help` lists options.
The same folder has `rfl.py` (library ingest/versions/archive, same options) for tasks that also ask to
organise or archive the files.

## Fast path

1. Read `/input/case.json` and the task.
2. **`$K auto`** — one call: `start` + `ask` for every question of the case + a draft
   `/app/work/answers.draft.json` (per question: status from the suggested level, claims citing the best
   current passages with a verbatim sentence as `quote`, the older version's sentence when versions disagree).
   Read the printed evidence. For a question with low coverage, `$K ask "other wording"` (≤2 more rounds).
3. Copy the draft to `/app/work/answers.json` and **rewrite every answer**: a direct answer to the question
   in the question's language, one claim per checkable statement, keep/replace `cites` and `quote` (quote =
   words copied verbatim from the cited passage), decide the status (rules in step 3 below), and **delete
   `"draft": true`** — an unedited draft never passes the check.
4. **`$K answer --answers /app/work/answers.json`**; fix the problems it prints; rerun.
5. **`$K result --final`**.

## Steps one by one (what `auto` does, and the details)

1. **Read `/input/case.json` and the task, then `$K start`.** Digest: files and types, problems (damaged,
   empty, no permission, extension ≠ content), companion tables (metadata / aliases / old index), version
   statements found in notes, documents with several versions (order, current, why), exact duplicates,
   questions found, contract fields; then the passage index and the files that **cannot be searched**
   (binary, damaged, scanned without text layer, no permission) with the reason.
2. **`$K ask --all`** (questions found in the case) or **`$K ask "question 1" "question 2"`**. For each
   question: top passages `[pid] file · Dnnn vX/Y (role) · p.N · ¶M · lines a-b`, the identical copies
   folded into it (`= F017`), coverage of the question's words (rare words weigh most), the words found
   nowhere, conflicts (`a vs b: numbers 36 vs 48`), and a suggested level. If coverage is low, ask again
   with other words (synonyms, the other language, a name/number from a passage) — at most two more rounds.
   Read `/app/work/passages.jsonl` or the file itself when a passage needs context.
3. **Write `/app/work/answers.json`** — one object per question (keep the ids `ask` printed):
   ```json
   [{"id": "Q1", "question": "...", "answer": "36 h in the current version; the first draft said 48 h.",
     "status": "answered",
     "claims": [{"text": "The current manuscript reports PbI2 after 36 h.", "cites": ["F011:p1:¶1.1"], "quote": "PbI2 formation after 36 h"},
                {"text": "The first draft gave 48 h.", "cites": ["F008:p1:¶1"], "quote": "after 48 h", "about_old_version": true}],
     "caveats": "v3 draft is damaged and was not read"},
    {"id": "Q5", "answer": "No file in the library reports a band gap.", "status": "no_evidence",
     "missing": "UV-vis / Tauc data for the films", "claims": []},
    {"id": "Q6", "answer": "Cannot tell: restricted/restricted_raw.dat has no read permission.", "status": "blocked",
     "missing": "read access to restricted/restricted_raw.dat", "claims": []}]
   ```
   - one claim = one checkable statement; every claim has ≥1 `cites` (passage ids exactly as printed);
     `quote` = words copied **verbatim** from that passage (the checker looks for them);
   - cite the **current** version; cite an older version only to say what changed, with `"about_old_version": true`;
   - two different files disagree → `"status": "conflicting"`, cite both, do not pick silently;
   - nothing supports the question → `"status": "no_evidence"` + `missing` (do not answer from general knowledge);
   - the needed file is unreadable / no permission / scanned → `"status": "blocked"` + `missing`;
   - an identical copy (`= F017`) is the same evidence: cite the passage id shown, not the copy.
4. **`$K answer --answers /app/work/answers.json`** — prints each answer's level and every citation
   problem (unknown id, quote not found verbatim, few shared words, cites a superseded version). Fix
   answers.json and rerun until the problems are gone (or explain the remaining ones in `caveats`).
5. If the task also asks to organise, ingest, rename, deduplicate or archive files, run
   `python3 /skills/weekly-skill/scripts/rfl.py --case /input/case.json --work /app/work --out /app/output ingest`
   (then `verify`, `archive`) — same work folder; `result` then includes the library sections.
6. **`$K result --final`** (add `--fill /app/work/fill.json` for a contract field that needs your own text).
   Read the self-check line. `status` is `complete` only when every question has a checked answer with no
   citation problems and no question is blocked by an unreadable file.

## Levels (written per answer)

| level | meaning |
|---|---|
| `supported` | every claim cites a passage of the current version; quotes found; no problems |
| `supported_with_problems` | some citation problem remains (see `claims[].problems`) |
| `conflicting` | sources disagree; both cited |
| `no_evidence` | nothing in the library supports an answer; `missing` says what would |
| `blocked` | a file the question needs cannot be read; `missing` names it |

## Output (`/app/output`)

`result.json` — `case_id`, `status`, the case's `output_contract` fields (any names, mapped in
`contract_map`), then `summary`, `answers` (claims with citations: pid, coordinate, quote, quote_found,
version warning, sha256), `evidence` (every citation), `gaps` (questions not fully supported and what is
missing), `retrieval` (terms, coverage, top passages per question), `uncertainty`, `conflicts`, `catalog`
(every file: type, size, first 16 hex digits of sha256, problems), `index` (passages per file, why a file
is not searchable), `versions`, `duplicates`, `permissions`, `failures`, `status_notes`, `change_records`.
Library bookkeeping the contract does not ask for (metadata sources, recovery, operations…) is left out and
listed under `not_included`; result.json stays small (one record per line, about 20 KB). Next to it:
`answers.md` (readable answers with coordinates), `evidence.csv` (one row per citation, with the passage
text and the full file hash); `/app/work/passages.jsonl` has every passage with its id and coordinates, so
anyone can re-check a citation. Never edit `result.json` by hand.
