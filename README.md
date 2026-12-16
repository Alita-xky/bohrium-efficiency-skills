# Bohrium efficiency-track skills

Agent Skills written for the Bohrium AI product weekly contest (efficiency track, round 3).
Each folder is a self-contained Skill (`SKILL.md` + scripts + templates + docs + a synthetic example).

| Folder | Challenge | What the Skill does |
|---|---|---|
| [`graphical-abstract/`](graphical-abstract/) | Graphical Abstract（图形摘要） | Source-bound graphical abstracts: evidence table with page/paragraph locators → JSON figure spec → audited, layered editable SVG + PDF/PNG, element-to-source map, contract-complete result.json; source-preserving SVG edits. |
| [`research-schematic/`](research-schematic/) | 科研示意图生成与编辑 | Relationship schematics: entities + quoted relations, category legend, source-preserving SVG edits. |
| [`research-data-chart/`](research-data-chart/) | 科研数据图表生成与编辑 | Charts bound to the case's own data (CSV/xlsx/table copies), units, n and error type checked, grouped bars/log axes. |
| [`bio-mechanism-pathway/`](bio-mechanism-pathway/) | 生物机制图与通路图 | Compartmentalised mechanism/pathway figures; every activation/inhibition/conversion arrow backed by a verbatim quote. |
| [`apparatus-technical-route/`](apparatus-technical-route/) | 实验装置与技术路线图 | Apparatus diagrams and ordered technical routes; conditions only when reported, order check. |
| [`paper-to-academic-ppt/`](paper-to-academic-ppt/) | 论文转学术 PPT | Paper → evidence-mapped deck: assertion titles, per-slide sources, figures cropped from the paper, charts/tables from its data, speaker notes, rendered previews. |
| [`academic-talk-organization/`](academic-talk-organization/) | 学术汇报内容组织 | Talk storyline with time budget, key messages, transitions and Q&A prep, plus the evidence-mapped deck. |
| [`ppt-template-adaptation/`](ppt-template-adaptation/) | 学术 PPT 模板与格式适配 | Maps content into a provided template's real layouts/placeholders, fixes format violations, compliance audit. |
| [`ppt-generation-editing/`](ppt-generation-editing/) | 学术 PPT 生成与编辑 | Source-preserving PPTX edits (text, slides, fonts, theme) with before/after log; untouched parts byte-identical. |
| [`literature-search/`](literature-search/) | 学术文献检索 | Source-bound literature search over the case's saved Crossref/EuropePMC/OpenAlex/S2 replies, reference and citation lists and RIS/BibTeX libraries: multi-round queries with per-round gain, expansion from abbreviations/names defined in the hits, cross-source dedup with conflicts kept, citation tracking with per-seed coverage, library diff, every paper traced to file + position |
| [`citation-tracking/`](citation-tracking/) | 引文追踪与关联文献发现 | From seed papers through the case's reference lists and citation lists: direction-aware multi-hop expansion with pruning and a stop rule, related work by co-citation and coupling with the shared papers as evidence, foundational / bridge / recent roles with an SVG network, shortest evidence paths with direction and source per hop, version merging with evidence, `edges.csv` |
| [`research-file-library/`](research-file-library/) | 科研资料入库、版本管理与归档 | Ingest a batch of research files into a template-driven library without touching the sources: sha256 inventory with types and permissions, metadata with the source of every value (tables, embedded properties, text, names), duplicates by content and version chains from notes / version numbers / dates / text, post-copy hash checks, operation log + recovery script, old-index reconciliation, search with evidence, verified archive; repairs an existing library (hash-matched restore, index rebuild in its own format, work order item by item with before/after hashes) |
| [`kb-qa/`](kb-qa/) | 带版本和段落引用的科研知识库问答 | Question answering over a project's files where every claim cites a passage id (file · document version · page · paragraph · lines); version-aware BM25 retrieval with identical copies folded, coverage / missing words / conflicts / unreadable-file hints per question, and a checker for every citation and verbatim quote; repairs the library first when the case asks for it |

## DeepSeek Harness research plugins (PKU 科学空间 efficiency-4)

| Folder | Challenge | Attempt ID | What the plugin does |
|---|---|---|---|
| [`claim-ledger-plugin/`](claim-ledger-plugin/) | 个人科研插件 | 126815 | 论断台账 Claim Ledger: checks every evidence-backed statement of a paper draft against its evidence (references, citation support with verbatim quotes, numbers → result-file fields, significance wording, process statements, submission-package leaks) |
| [`team-ledger-plugin/`](team-ledger-plugin/) | 科研协作插件 | 132536 | 协作台账 Team Ledger: per-machine work snapshots merged into one board (duplicate work, parallel edits, out-of-sync versions and numbers, pieces that do not fit), experiment provenance with cross-machine reproduction |

License: MIT (see LICENSE).

## Side-by-side cases
`benchmarks/side_by_side/` holds ten cases (task + contract, papers by arXiv link) and a one-command script to run an agent with and without any of these Skills; our observations are in each Skill's `references/measured_gain.md`.
