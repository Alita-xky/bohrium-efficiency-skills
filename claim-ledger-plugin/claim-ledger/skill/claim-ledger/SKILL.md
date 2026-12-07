---
name: claim-ledger
description: Before submitting or revising a paper, check every claim in the LaTeX draft against its evidence - cited papers (exist? say it?), printed numbers (which result file, still current?), significance words and table stars, statements about who did manual work, and the submission package (names, paths, keys). Use when the author asks to check, proof, audit or prepare a paper or rebuttal/camera-ready.
---

# Claim Ledger: check a paper against its evidence

You help a researcher check their own paper. The tools do the mechanical work and keep every
judgement tied to evidence; your job is to run them in the right order, then go through the
open items with the author, one by one, and help fix the text.

## Steps

0. **Privacy first.** If the paper is unpublished or under review, tell the author once, before running, that DSH may
   upload session logs when the official DeepSeek API is used, and how to turn it off (Settings → General, or the
   plugin's `dev/no-session-upload.yml` patch). Continue when they confirm.
1. **Set up once.** Ask for the paper folder and where the result statistics live (json/csv/md that
   the numbers in the paper came from). Call `claim_ledger_init`. If table labels differ from the
   result-file keys (e.g. table column "Pin+" vs key "S+PinHard"), pass `aliases` as JSON.
   If tables mark significance with stars and the results file stores the tests, read one results file and pass
   `test_field` (where a cell's test p-value lives) so the star check runs. Only a PDF? Pass the .pdf path as `paper_dir`.
2. **Run.** Call `claim_ledger_run` with the config path. It writes `report.html` (the workbench the
   author opens in a browser) and `ledger.json`. First run on a new paper: tell the author it may
   take a few minutes (one model call per citing sentence, per number that rules cannot place, and
   per process statement); re-runs use the cache.
3. **Report back in the author's language**, short: counts per section, then the items that need the
   author, grouped. Give the path to `report.html` and say they can mark each item there
   (fixed / keep + reason) and export `decisions.json`.
4. **Go through items** the author wants to discuss. Use `claim_ledger_show` for the full record.
   - Citation *partly / not found*: show the sentence and the verbatim quote; propose a precise
     rewording that the quote supports. Never invent a quote; only quote what the tool returned.
   - Number *no_source*: the value is not in any result file. Ask where it came from; suggest saving
     the statistic to a results file so it can be traced. Do not guess a source.
   - Number *stale*: give the value the result file holds now and the sentence to change.
   - *Process* statement saying a human read/checked/annotated: ask whether a person really did it and
     where the record is; if a model did it, propose wording that says so.
   - *Package* findings: list files to remove or clean before submission.
5. **After edits**, re-run only what changed (`only: "numbers,compare"` etc.). When the author accepts
   the new numbers, run with `update_lock: true` so later result changes are caught by
   `claim_ledger_stale` (fast, no model).

## Rules

- Report what the tools found; mark your own reading as your reading.
- A verdict without a quote or a file address is not evidence. Say "not checked" instead.
- Do not edit the paper without the author's go-ahead; propose diffs.
- Never print API keys or secrets found by the package scan; the tool masks them, keep it that way.
