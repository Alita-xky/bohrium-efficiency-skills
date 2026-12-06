# Measured gain: the same seed with and without this Skill

Agent: **Claude Haiku (Claude Code 2.1.337, headless `-p`)** as a stand-in — the platform runs DeepSeek
Harness, but our DeepSeek balance ran out (see the companion `literature-search` Skill for DeepSeek runs).
Same prompt and budget wording as the platform runtime (64 requests / 900 s); both arms with project settings
only, no MCP servers; the only difference is the Skill in the arm's `.claude/skills/`. One run per arm:
a qualitative check, not a score.
Case: our development case (not an official case), seed **EMPEROR-Preserved** (10.1056/NEJMoa2107038), real
API replies saved on 2026-12-05: Crossref `/works/{doi}` with reference lists for the seed, DELIVER and 7 papers
the seeds cite (1,886 reference entries in all), EuropePMC citation lists of both seeds (60 of 3,915 and 60 of
2,340), searches, a DELIVER EuropePMC record, a 3-entry RIS library.

| | without Skill | with Skill |
|---|---|---|
| wall time / turns | 238 s / 20 | 183 s / 30 |
| cost (Haiku) | $0.18 | $0.21 |
| key papers present (EMPEROR-Reduced, DELIVER, DAPA-HF, PARAGON-HF, 2022 guideline) | 5 / 5 | 5 / 5 |
| papers in the delivered set | 16 | 45 (131 judged: 39 included, 6 uncertain) |
| set entries with hop and a file + position for the edge | 16 / 16 | 45 / 45 |
| expansion recorded per level (reached / kept / pruned, stop reason) | no | level 1: 79 / 79 / 0; level 2: 1,420 / 40 / 1,380; stop: depth limit |
| edge table | 169 edges inside the JSON | `edges.csv`, 2,006 attestations (1,824 between papers in the sources) |
| related work | DAPA-HF, argued from a 2-hop path and co-citation in prose | ranked by Salton strength with the shared citing papers listed (DAPA-HF 0.83) |
| network roles + drawing | no | foundational / bridge / recent with metrics; `network.svg`, Mermaid |
| identity merges | seed record ↔ library entry (upper-case DOI) | 60 merged papers with the keys that merged them |
| contract fields / `case_id` | 8 / 8, yes | 8 / 8, yes |

Reading: the base agent did a careful small job — every one of its 16 papers has an edge with a position. The
Skill run covered three times as many papers with the same per-paper evidence, recorded how the expansion
was pruned and why it stopped, delivered a reusable edge table and a network drawing, and quantified the
related-work signal instead of arguing it, in less wall time (more, cheaper tool turns).

**Found by the side-by-side run and fixed**: the result had two keys named `network` (citation-network roles
and "was the internet used"); the second overwrote the first, so the roles the agent computed did not reach
`result.json`. The internet field is now `network_access`; `test_cite.py` checks that the roles survive.

## Deterministic tests (`python3 -m unittest scripts/test_cite.py`)

11 tests: the example end to end (level 1 keeps all 16 references of the seed, DAPA-HF reached at level 2 with
the edge position, a 2-hop indirect path with direction and evidence per hop, `edges.csv` rows all carry file
and position, every contract field present and `expanded_set` mapped to the results, a made-up DOI rejected,
network roles present in the result, `network.svg` and `network_mermaid.md` written); identity (preprint and journal version
linked with evidence, same title by another author 9 years earlier flagged as a different work, a correction
notice flagged, a reference entry merging without creating conflicts); graph (co-citation and coupling counted,
a directly linked paper excluded; level-1 keeps all, level-2 pruned to the cap, stop rule reported).
