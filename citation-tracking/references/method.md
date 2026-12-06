# Method: edges, identity, expansion, related work, roles, paths

## 1. Where an edge comes from

A directed edge **A → B means "A cites B"**. Edges are read only from: Crossref `/works/{doi}` reference
lists (`message.reference[i]`, with `doi-asserted-by` = publisher or crossref), EuropePMC `/citations`
(each entry cites the list's article) and `/references` (the article cites each entry), JATS `<ref-list>`,
CSV/JSON edge tables with citing/cited columns, and DOIs printed in a PDF (first DOI on page 1 = the document,
later ones = cited). Each edge keeps file + position; the same edge seen in several files keeps all of them.
A citation list whose article is named only by an id (`MED:34449189`) is tied to a paper only through a
record carrying that id, or an explicit `--alias` the agent declares with its reason.

## 2. Identity

Records merge on a normalised DOI (`https://doi.org/`, `doi:`, case and trailing punctuation removed), PMID,
PMCID, or normalised title (≥ 20 characters) with years within one and no two different DOIs. The keys that
merged a paper are kept in `merge_evidence`. A Crossref reference entry is a partial record of the cited
paper (title, first author, year, journal from the citing paper's list): it merges by DOI but never creates a
metadata conflict, and a paper known only that way is marked `reference_only`.
**Versions**: same core title (subtitle after `:` / `—` removed), same first-author family name (from
"Anker, Stefan D.", "Anker SD" or "Stefan D. Anker"), years within 3, different DOIs → linked in
`version_evidence` with the kind of the other version (preprint by DOI prefix, conference by type, journal).
**Same title, different work**: other first author or years more than 3 apart → `same_title_different_work`.
**Notices**: titles starting with correction / erratum / corrigendum / retraction / expression of concern;
Crossref `update-to` entries are kept in `notes`.

## 3. Expansion, pruning, stop rule

Breadth-first from the seeds, `--direction both|backward|forward`. Level 1 keeps every neighbour of the seeds.
From level 2 on, new papers are ranked by
`relevance (search score, if a plan exists) + 1.5·log2(1 + links to visited papers) + 0.4·log10(1 + citations)`
and the best `--max-per-hop` continue; `--min-relevance` drops papers below a topical threshold. The run stops
at the depth limit, when a level finds nothing new, or when nothing passes the threshold; per level the result
records reached / kept / pruned / backward / forward and the stop reason.

## 4. Related work (not directly linked to a seed)

For a paper X that neither cites nor is cited by seed S:
co-citation(X, S) = papers citing both, strength = n / √(|citing(X)|·|citing(S)|);
coupling(X, S) = references shared, strength = n / √(|refs(X)|·|refs(S)|) (Salton). The shared papers are
listed as evidence. High citation counts are not a signal here — only shared neighbours are.

## 5. Network roles

Local network = seeds + expanded papers + related papers, undirected projection for betweenness (Brandes).
Foundational: cited by ≥ 2 papers inside the network and not newer than the oldest seed, ranked by those
local citations. Bridge: betweenness > 0, ranked by it. Recent: within two years of the newest paper and
citing at least one network paper, ranked by how many network papers it cites.

## 6. Paths

Shortest paths (≤ 4 hops) over edges used in either direction; each hop states "A cites B", whether it goes
backward or forward from the previous paper, the evidence and in how many files it is attested. Paths of equal
length are ordered by total attestations. Length 1 = direct, longer = indirect.

## 7. Edge table (`edges.csv`)

`citing_doi, citing_id, cited_doi, cited_id, citing_in_sources, cited_in_sources, source_file, source_pointer,
cited_text` — one row per attestation. `*_in_sources` = the paper has a record in the provided sources.

## 8. Relation to the seed and how a citing paper treats it

Every result carries `relation`: the seed cites it (level 1 backward: sources, methods, data, prior work); it cites
the seed (level 1 forward: follow-ups); parallel work (co-citation / coupling, no direct link); indirect (level ≥ 2).
For papers that cite the seed, `citing_cue` says how: the citation intent the source gives (Semantic Scholar
`methodology` / `background` / `result`, with up to two citation contexts), otherwise a heuristic from the citing
paper's own title and abstract — questions/critiques (limitation, controversy, no benefit, reappraisal …),
synthesises (meta-analysis, systematic review), extends (novel, improved, beyond …), applies (real-world, registry,
cost-effectiveness …) — always with the word that triggered it. It is a reading aid for the judge, not a verdict.

## 9. Seeds

A seed may be named by DOI, PMID, PMCID, arXiv id, OpenAlex id or title (≥ 75 % word overlap); `expansion.seed_resolution`
records how each seed was matched. A seed that matches nothing is reported, never guessed.
