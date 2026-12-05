# 学术文献检索 Skill（source-bound literature search）

**一句话**：在案例提供的书目来源里（保存好的 Crossref / EuropePMC / OpenAlex / Semantic Scholar 返回、出版社 JATS/HTML 元数据、参考文献表、被引列表、RIS/BibTeX/CSV 文献库）做多轮检索、去重、追引用、和已有文献库比对，交付一份**每篇文献、每个元数据字段、每条筛选理由都能回到具体文件和位置**的结果。

版本 1.0（2026-12-05）· Python 3.8+，只用标准库 · 不需要联网（`live` 子命令可选）· 实测 DSH：deepseek-harness 0.2.3-alpha.3（headless）

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | Agent 读的流程：9 步，每步调用什么、怎么判断、预算怎么分 |
| `scripts/lit.py` | 全部确定性处理：解析 9 种来源格式、去重合并、引用图、多轮检索与打分、扩展词、引用追踪、库比对、写结果、自查 |
| `references/method.md` | 方法说明：概念拆分、关键词扩展顺序、打分公式、去重规则、库比对规则、不做什么 |
| `references/measured_gain.md` | 不加载 / 加载 Skill 的同案例对照记录 |
| `examples/minimal/` | 最小调用示例（真实接口返回裁剪而成，**示例，不是正式案例**）：`input/`、`plan.json`、`judgments.example.json`、`run_log.txt`、`example_output/` |

## 调用

```bash
L="python3 /skills/weekly-skill/scripts/lit.py --case /input/case.json --task /input/task.md --work /app/work --out /app/output"
$L start                                  # 解析、去重、引用图、库文件；立即写出 status=partial 的 result.json
$L search --plan /app/work/plan.json      # 多轮检索：每轮查询、命中、新增、过滤原因；候选排序（分项得分）
$L expand                                 # 扩展词：原文定义的缩写、反复出现的专名、共现短语
$L chase [--seeds DOI,..] [--alias MED:id=DOI]   # 向前/向后追引用
$L result --judgments /app/work/judgments.json --final [--fill fill.json]
$L check                                  # 每条结果都能回到来源文件；合同字段齐全；case_id 一致
$L show W12                               # 看一篇的摘要、全部来源、冲突
```
路径不同就换参数；来源文件不在 case.json 旁边时加 `--materials DIR`。

## 输入

`case.json`（`case_id`、`task`、`materials`、`output_contract`）+ `task.md` + 来源文件。能识别的来源：

| 格式 | 识别方式 | 取出的内容 |
|---|---|---|
| Crossref `/works` 检索、`/works/{doi}` | `message.items` / `message` | 题录、被引数、**参考文献表（含 DOI）**、`update-to`（撤稿/更正） |
| EuropePMC 检索、`/citations`、`/references` | `resultList` / `citationList` / `referenceList` | 题录、PMID/PMCID、摘要、关键词与 MeSH、出版类型、预印本、被引关系 |
| OpenAlex、Semantic Scholar | `results[].authorships` / `data[].paperId` | 题录、摘要、引用 |
| PubMed XML、JATS XML | `PubmedArticle` / `article-meta` | 题录、摘要、JATS 参考文献表 |
| 出版社网页 | `<meta name="citation_*">` | 题录 |
| RIS、BibTeX、CSV/TSV、JSON/JSONL | 扩展名与字段名 | 题录；CSV 里的 citing/cited 列当作引用边 |

## 输出（`/app/output/`）

`result.json`：`case_id`、`status`（逐条判断过才是 `complete`，否则 `partial`）、`search_log`（每轮查询、命中、新增、过滤）、`results`（排名、DOI/PMID、题录、分项得分、命中的词与位置、纳入理由、引用关系、**每条合并记录的文件与位置**、元数据冲突、版本、是否已在库中、缺失字段）、`screening`（纳入/存疑/排除/拒收）、`citation_tracking`、`library_diff`、`data_quality`、`sources_used`、`status_notes`、`uncertainty`，以及案例 `output_contract` 的每个字段（同名直接给，否则按含义映射，映射写在 `contract_map`）。另有 `result.md`（可读版）和 `evidence.csv`（每篇 × 每个来源一行）。

## 关键做法

1. **先交中间结果**：第一次调用就写出 `status=partial` 的 `result.json`，预算用完也有可交的东西。
2. **多轮检索留痕**：每轮单独记录查询式、命中数、**本轮新增**；扩展词放进新的一轮，日志能看出它带来了什么；某轮不再新增相关文献就记为饱和。
3. **扩展词有出处**：只建议在当前命中里真实出现的词——原文里“长形式（缩写）”定义的缩写、反复出现的试验/数据集名、在命中里明显多于全体的短语。
4. **排序可解释**：每个概念取最好的一次命中（标题 > 关键词 > 摘要），不累加同义词；研究设计、被引数、与种子的引用关系分别加分；分项全部写进结果。
5. **去重不丢信息**：DOI 标准化、PMID/PMCID、标题加年份；同题不同 DOI 视为版本（预印本/正式版）只关联不合并；来源之间不一致的字段两个值都保留。
6. **防补造**：判断文件里出现来源中没有的编号或 DOI，直接拒收并记在 `screening.rejected_not_in_sources`；种子参考文献里有 DOI 但材料里没题录的文献单列，不冒充已核实结果。
7. **覆盖范围说实话**：每个来源“共报告 N 条、文件里只有 M 条”写进状态说明。

## 异常处理

| 情况 | 处理 |
|---|---|
| 检索为空 | 结果为空，`search_log` 给出每轮查询、命中与过滤原因 |
| 来源冲突 | 两个值连同文件位置写进 `conflicts`；期刊缩写与全称自动识别为一致 |
| 元数据缺失 | 每篇的 `missing` 字段；`data_quality` 计数 |
| 被引列表只给 PMID、对不上文献 | `start` 立即提示；Agent 只有在案例写明时才用 `--alias` 声明对应，并写明依据 |
| 文件损坏、案例列出的文件不存在 | 写进 `status_notes`，其余照常 |
| 无网络、限流（使用 `live` 时） | 失败原因写进 `status_notes`；成功的原始返回先存盘再解析 |
| PDF、付费全文 | 不解析全文，说明范围 |

## 自查

`lit.py check`：每条结果的来源文件存在、DOI 在来源记录里、无重复 DOI、合同字段齐全、`case_id` 一致。`result` 命令结束时自动执行一次。

## 适用范围与限制

适用：围绕主题/方法/对象检索、筛选、排序文献；滚雪球式引用追踪；多来源去重与元数据核对；增量导入比对。
不适用：单篇全文阅读与解析、写作润色、文献库整理。检索只覆盖提供的来源；相关性判断依赖 Agent 读标题与摘要，摘要缺失时只能按标题判断。

## 维护

作者在 GitHub 维护（见 `GITHUB_URL.txt`）。问题和改进建议请提 issue。
