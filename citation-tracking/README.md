# 引文追踪与关联文献发现 Skill（citation tracking with evidence paths）

**一句话**：从种子论文出发，在案例提供的书目数据里（Crossref 题录及其参考文献表、EuropePMC 被引/参考文献列表、检索返回、OpenAlex/S2、JATS XML、RIS/BibTeX、PDF 里的 DOI）向后、向前多层追踪，用共被引和文献耦合找出不直接相连的平行工作，给出网络里的奠基/桥接/近期节点和逐跳可回指的引用路径，合并同一工作的不同版本。**交付的每篇文献都说得清它怎样连到种子：第几层、哪个方向、哪条引用边、这条边在哪个文件的哪个位置。**

版本 1.5（2026-12-07）· Python 3.8+，只用标准库 · 不联网 · 运行环境：DeepSeek Harness（平台）；对照用 Claude Haiku（见 `references/measured_gain.md`）

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | Agent 读的流程：8 步，每步命令、判断要点、诚实状态说明 |
| `scripts/lit.py` | 解析来源、身份合并、引用图、检索与打分、`hop`/`related`/`network`/`path`/`review`/`result`/`check` |
| `scripts/citegraph.py` | 多层扩展（剪枝与停止判据）、共被引与文献耦合、网络角色（Brandes 中介中心度）、证据路径、SVG/Mermaid 画图 |
| `scripts/test_cite.py` | 21 项测试（示例全流程、身份合并、关联信号、剪枝与停止、多种输入形态、接口错误返回、写结果出错时的保底、中文合同字段） |
| `references/method.md` | 方法与规则：边的来源、去重键、版本合并、剪枝、关联强度、角色定义、路径排序、边表字段 |
| `references/measured_gain.md` | 同一案例加载与不加载 Skill 的对照 |
| `examples/minimal/` | 最小示例（真实接口返回裁剪而成，**示例，不是正式案例**）：`input/`、`judgments.example.json`、`run_log.txt`、`example_output/`（含 `network.svg`、`edges.csv`） |

## 一个案例里常有几件事

这类案例往往同时要求：从种子追踪引用、按检索式检索并排序、多轮迭代、与已导入的文献库比对、说明重复与元数据冲突。`SKILL.md` 第 2 步先判断任务要哪几件，再分别做：

| 任务说 | 做什么 | 结果在 |
|---|---|---|
| 种子 / 引用 / 追踪 / 关联 / 路径 / 网络 | `trace` | `expansion`、`edges`、`related_work`、`paths`、`network`、`citation_tracking` |
| 检索 / 检索式 / 排序 / top-k | `plan.json` → `search` → 判断 | `results`、`search_log`、`screening` |
| 多轮 / 迭代 | `expand` 后加一轮，没有新增就停 | `search_log` |
| 去重 / 版本 / 元数据冲突 | 读 `identity`、`data_quality`，不悄悄取舍 | `identity`、`data_quality` |
| 增量 / 已导入 | 自动比对 | `library_diff` |

## 调用

```bash
L="python3 /skills/weekly-skill/scripts/lit.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output"
$L start                                   # 解析、合并、引用图；识别种子（DOI/PMID/PMCID/arXiv/OpenAlex/标题）；立即写出 status=partial 的 result.json
$L trace --depth 2 [--alias MED:id=DOI]    # 一次完成：多层追踪 + 关联文献 + 网络角色 + 证据路径 + 一行一篇的候选清单
$L review --top 40                         # 判断前必看：每篇的摘要开头、研究类型、连到种子的那条引用边（文件+位置）
$L result --judgments /app/work/judgments.json --final

# 需要逐步查看时，trace 的各步也可以单独运行：
$L hop --depth 2 [--seeds DOI,..] [--direction both|backward|forward] [--max-per-hop 40] [--min-relevance X] [--alias MED:id=DOI]
$L related --top 30                        # 共被引、文献耦合（附共同施引文献 / 共同参考文献）
$L network                                 # 奠基 / 桥接 / 近期 + network.svg、network_mermaid.md
$L path SEED_DOI OTHER_DOI                 # 最短证据路径，逐跳方向与来源
$L review --top 60                         # 每篇候选：层级、方向、引用边、关联信号、元数据来源
$L result --judgments /app/work/judgments.json --final
$L check
```

## 输出

`/app/output/result.json`（交付清单、`edges.in_delivered_set` = 交付集内每条引用边带来源文件与位置、扩展层级与停止原因、关联、网络、路径、身份合并、状态与不确定性；合同字段齐全——中英文字段名都能对上，映射写在 `contract_map`）、`result.md`、`evidence.csv`（文献 × 来源）、**`edges.csv`**、`network.svg`、`network_mermaid.md`（有转换工具时另出 `network.png`）。示例输出里不带 SVG：平台只接受 .py/.md/.json/.csv/.txt 作为 Skill 资源，SVG 在正式运行时生成。

**边表 `edges.csv` 字段**：`citing_doi, citing_id, cited_doi, cited_id, citing_in_sources, cited_in_sources, source_file, source_pointer, cited_text` —— 一行一条“A 引用 B”，同一条边在几个文件里出现就有几行（多源印证）。

**每篇结果**带 `relation`（种子引用的出处 / 引用种子的后续 / 平行工作 / 第 N 层间接）、`citation`（可直接放进综述的引文行），`result.md` 按关系分组；**`trace`**：`seed`、`hop`、`reached_by`（from、direction、relation “A 引用 B”、evidence [file, pointer]）、`related`（共被引/耦合的 n、强度、经由哪些文献）、`metadata_from`（题录记录 / 仅参考文献条目）、`identity`（合并证据、版本、同名异文、更正/撤稿）。

## 关键做法

1. **边都有出处**：引用边来自 Crossref 参考文献表、EuropePMC 被引/参考列表、Semantic Scholar 参考/被引列表（连同引用意图与语境）、OpenAlex `referenced_works`、JATS 参考文献、出版社页面 `citation_reference`、节点-边格式的引用图、任意列名的 CSV/JSON 边表、PDF 里的 DOI；每条边带文件和位置，`edges.csv` 可逐条复核。
2. **方向感知的多层扩展**：第 1 层保留种子的全部参考文献和施引文献（证据链本身）；从第 2 层起每层最多保留 N 篇，排序依据 = 与已访问文献的连接数 + 被引数 + （有检索计划时）主题相关度；停止判据：层数上限 / 没有新文献 / 都低于相关度门槛，写进结果。
3. **关联有依据**：共被引（同一批文献一起引用）和文献耦合（共享参考文献），按 Salton 余弦归一化，列出具体的共同施引文献/共同参考文献。
4. **网络结构可读**：奠基（网络内被引最多且早于种子）、桥接（中介中心度高）、近期（最近两年、引用网络内文献最多），每类附指标；SVG 按角色着色，可编辑。
5. **路径可解释**：最短路径上每一跳写明谁引用谁、方向、文件位置、被几个文件印证；直接与间接分开；同长路径按印证数排序。
6. **后续工作分清“用 / 改 / 综合 / 质疑”**：引用种子的文献优先用数据源给出的引用意图（Semantic Scholar），否则按其标题与摘要中的线索词标注，并注明是启发式判断及依据的原词。
7. **身份合并留证据**：DOI 标准化、PMID/PMCID、标题+年份合并，并记录是哪把钥匙合并的；同一核心标题（去副标题）+ 同一第一作者姓 + 年份差 ≤3 的不同 DOI 记为版本（预印本/会议/期刊）而不合并；标题改过的版本（同一第一作者、年份差 ≤2、标题词重合 ≥60%）也会关联并注明重合度；增补版指向原文；同名但第一作者不同或年份相距远的标为“同名异文”；更正、勘误、撤稿单独标出。参考文献条目只作为被引论文的部分记录，不参与元数据冲突判断。

## 异常处理

| 情况 | 处理 |
|---|---|
| 种子在来源里没有施引文献（新预印本、未提供被引列表） | `hop` 明确提示；前向结果为空不等于没人引用 |
| 被引列表只给 PMID、对不上文献 | `start` 提示；只在案例写明时用 `--alias` 声明对应 |
| 只出现在参考文献表里的文献 | 作为候选保留，`metadata_from` 标“仅参考文献条目” |
| 同名不同文 / 同文不同名 | 分别标出，不误合并、不漏关联 |
| 4 跳内无路径 | 写明“来源数据不足以连通”，不推断无关 |
| 接口错误返回（429 限流、403 无权限、5xx、`status: failed`、HTML 错误页） | 在 `sources_used` 里标为 `api_error`，写进 `status_notes` 和 `uncertainty`；状态保持 `partial`；依赖它的追踪写明“未完成”，不当作“无结果” |
| 文件损坏或缺失、无网络 | 写进 `status_notes`，其余照常 |
| 某一步程序出错 | 每条命令都留下合法的 `result.json`：出错时保留上一步结果并标 `partial`、写明错误；网络太小画不了图等情况只跳过这一步，追踪照常 |

## 适用范围与限制

适用：从种子出发的引用追踪、关联文献发现、引用网络与路径、版本合并。不适用：普通关键词检索（有 `search` 但只用于剪枝时的主题相关度）、全文阅读、引用语境理解、联网抓取。追踪深度受来源数据限制：没有自身参考文献表的文献，追踪在它这里停止。

## 维护

作者在 GitHub 维护（见 `GITHUB_URL.txt`）；问题与改进请提 issue。
