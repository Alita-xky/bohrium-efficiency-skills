# Method notes: query planning, term expansion, ranking, deduplication

## 1. From a question to concepts

Split the question into 2–4 **concepts** that every relevant paper must be about (PICO for clinical
questions: population, intervention, comparison, outcome; for methods questions: task, method, data).
A concept is a set of interchangeable terms; a paper matches the concept when any term matches.
Mark a concept `required` only when a paper without it cannot answer the question. Study design
(RCT, meta-analysis, benchmark) usually belongs in `prefer`, not in a required concept — design words
are often missing from titles of the very trials you want.

## 2. Expanding terms (recall without noise)

For each concept list, in this order:
1. the exact phrase of the task (translated to English if needed);
2. **abbreviations and their long forms** (HFpEF / heart failure with preserved ejection fraction;
   SGLT2i / sodium-glucose cotransporter 2 inhibitor);
3. **spelling variants**: US/UK (randomized / randomised), hyphen/space (co-transporter; handled
   automatically), Greek letters spelled out (beta / β), plural forms (handled automatically);
4. **specific members of a class** (generic drug names, model names, specific methods) and older or
   broader names still used (diastolic heart failure);
5. **named entities that stand for the topic**: trial acronyms (EMPEROR-Preserved, DELIVER),
   datasets, benchmarks.
Then use `lit.py expand`: it proposes only terms that appear in the current top hits — abbreviations
defined in the text, recurring names, and phrases over-represented in the hits. Each adopted term goes
into a new round so the log shows its gain. Do not adopt terms that change the question (a comorbidity,
a different drug class) — they raise hits and lower precision.

## 3. Ranking

Score of a paper in a round = Σ over the round's concepts of the **best** term hit
(idf × field weight: title 3, keywords 1.5, abstract 1) — the best hit, not the sum, so long abstracts
that repeat synonyms do not outrank pivotal papers with short titles — plus:
preferred design (2.5 in title / publication type, 0.8 in abstract), 0.6·log10(1+citations),
seed (3.0) or direct citation link to a seed (1.2). The parts are kept in `score_parts`.
The machine ranking proposes; the judgment step decides. `priority` in judgments orders the included set.

## 4. Deduplication and metadata

Records merge when they share a normalised DOI (prefix/URL/case removed), a PMID or PMCID, or a
normalised title (≥ 20 characters) with years within one year and no two different DOIs.
Same title with two different DOIs = **versions** (preprint vs journal), linked, not merged.
Per merged paper, fields are taken in source order Crossref > JATS > PubMed > EuropePMC > OpenAlex >
Semantic Scholar > publisher HTML meta > BibTeX/RIS/CSV, and **every disagreement** (title, year,
venue — journal abbreviations are recognised —, first author) is kept with both values and files.

## 5. Library comparison (incremental import)

Files that hold the existing library (RIS/BibTeX, or names with library / import / zotero / existing /
endnote / mendeley; or `start --library a,b`) are compared with everything else:
already imported and found in the sources; imported but absent from all sources (metadata cannot be
checked); new results not yet imported; imported items whose metadata differs from the sources.

## 6. What this Skill does not do

No full-text reading or PDF parsing, no writing or polishing, no claims about literature outside the
provided sources, no invented DOIs, no "latest" or "complete coverage" claims.
