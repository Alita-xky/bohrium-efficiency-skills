# Measured gain: the same case with and without this Skill

Agent: **DeepSeek Harness 0.2.3-alpha.3, headless, `deepseek-flash`** (the platform's harness), clean profile,
the same prompt and budget wording as the platform runtime (64 requests / 900 s / 16384 tokens per
response). The two arms differ only in whether the Skill is in the agent's skill directory.
Case: our own development case (not an official case): research question in Chinese, real API replies saved on
2026-12-05 — Crossref `/works` search (40 of 1,693,003 hits), EuropePMC search (40 of 7,215), Crossref
`/works/{doi}` for two seed trials with their reference lists (16 and 15 references), EuropePMC citation list
of one seed (60 of 3,915), and a 3-entry RIS library with planted problems (upper-case DOI, DOI only in the URL
field, an entry absent from every source). One run per arm: a qualitative check, not a score.

| | without Skill | with Skill (v0.9) | with Skill (v0.95) |
|---|---|---|---|
| wall time | 397 s | 274 s | 273 s |
| tool calls (≈ model requests) | 63 — at the 64-request limit | 62 | 57 |
| calls spent poking at JSON by hand | 26 | 32 | 16 |
| three pivotal trials (EMPEROR-Preserved, DELIVER, PRESERVED-HF) | ranks 1–3 | ranks 1–3 | ranks 1–3 |
| results with a file + position for every source record | **0 / 15** | **15 / 15** | **15 / 15** |
| per-paper score parts (concept match, design, citations, seed link) | — | yes | yes |
| merged duplicates reported with all their source positions | 6 groups | 8 merges | 8 merges |
| library: upper-case DOI, DOI only in URL, entry not in any source | all three | all three | all three |
| citing-list coverage stated (60 / 3,915) | yes | yes | yes |
| contract fields present / `case_id` | yes / yes | yes / yes | yes / yes |
| papers not in any source | none | none (2 planted ids rejected in tests) | none |

What the base agent did well on its own: it caught the planted library problems and stated the coverage of
the citing list. What it did not deliver: a position in a source file for any result (a reviewer cannot check
where a title, year or DOI came from), per-paper scores, and it used 63 of the 64 allowed requests on a small
case — a larger case would have run out.

**What the side-by-side runs changed in the Skill** (each found by reading the runs, then fixed):
- v0.9 → v0.95: the agent wrote its own scripts to read candidates' abstracts and to label study design, and
  edited `result.json` afterwards → added `review` (all candidates with design, citations, library state,
  matched terms and abstract in one call), automatic study-design labels with their basis (title words >
  publication type > abstract, abstract-only marked `?`), judgments may override the design, `result` prints
  the final list, and SKILL.md says not to hand-edit the result.
- v0.95 → v1.0: the agent switched to a relative `--case` path from another folder; `lit.py` silently treated
  the case as empty, `chase --alias` rebuilt an empty citation graph ("0 links"), and the agent spent ~10
  requests recovering → a missing `case.json` now fails loudly; `start` records all paths and every later
  command reuses them; `start` prints every source file with its kind, counts and reported totals; every option
  has `--help` text.
- A third run with v1.0 stopped after 84 s at its 31st call because the DeepSeek account ran out of balance
  ("Insufficient Balance"); it had not reached the judging step, so it is not counted above.

## Library and data checks (deterministic, `scripts/test_lit.py`)

`python3 -m unittest scripts/test_lit.py` — 6 tests: the whole pipeline on `examples/minimal` (partial result
after the first call, seed found in the library despite the upper-case DOI, judged result complete, every
result has source positions, a made-up DOI in the judgments is rejected, every contract field present, library
update issues reported, citing coverage 3,915 recorded, change records present, `check` passes); an empty search
stays empty and says so; DOI normalisation; merging across sources with the year conflict kept and the
journal abbreviation recognised; preprint and journal version linked, not merged; prefix and plural term
matching; DOIs from a PDF without `pdftotext`.
