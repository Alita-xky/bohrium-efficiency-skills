# 带版本和段落引用的科研知识库问答（research-kb-qa）

版本 1.5.1（2026-12-16）· Python 3.8+，只用标准库（PDF：有 `pdftotext` 就用它，没有就用自带的读取程序 `pdftext.py`；读不出的文件会写明原因）· 不联网 · 运行环境：DeepSeek Harness（平台）；对照用 Claude Haiku（见 `references/measured_gain.md`）

> **1.5.0 有错，请用本版。** 1.5.0 的 `rfl.py` 有一行写法只有 Python 3.12 以上认识，更早的 Python 一运行就报错；另外，没有 `pdftotext` 的机器上，PDF 里带括号的整行文字会被漏读且不提示。两处都已修复：在 Python 3.8、3.9、3.10、3.11、3.12、3.14（macOS）和 3.11（Linux）上跑通全部测试和四个案例，有无 `pdftotext` 都测过。

在一组项目资料里找到一段“看起来相关”的话还不够：它可能出自已被替代的旧版本，可能只是副本，也可能根本不支持当前答案。这个 Skill 让 Agent 的每个关键论断都落到**可回链的段落坐标**上，并由脚本逐条核对：

- **坐标**：`文件 · 文档编号 版本序号/版本总数（当前/旧版/作废/损坏）· 页码 · 段落（长段落再分句段 ¶3.2）· 行号`；表格到行；每段一个稳定的段落 id（如 `F011:p1:¶1.1`），全部段落写在工作目录的 `passages.jsonl`，任何人都能按 id 回到原文。
- **版本感知检索**：BM25（英文词干 + 中文二字片段），当前版本权重 1.0、旧版 0.8、作废 0.6、损坏 0.5；完全相同的副本合并为同一组段落（`= F017`），不会把同一句话当成两条证据。
- **缺证与冲突**：每个问题给出覆盖度（按稀有程度加权，资料里根本没有的词权重最高）、哪些词找不到、版本之间或文件之间数字不一致的段落对、以及问题点名却读不了的文件（无权限、损坏、无文字层）。
- **答案核对**：Agent 写好的每个论断的引用逐条检查——段落 id 是否存在、引文是否逐字出现在该段、论断与段落是否有共同词、是否引用了已被替代的旧版本；不通过的写入 `problems`，状态保持 `partial`。

- **先修库再回答**（1.5 新增）：案例给了文档登记、别名、行政版本说明或工单时，`auto` 先用哈希一致的副本恢复丢失或被覆盖的文件、重建索引、逐条做工单，答案引用的是恢复后的内容；`case.json` 里的记录（版本说明、元数据行）也能作为 `case:…` 段落被引用。只有问题、没有修复要求的案例不动资料库。

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | Agent 读的说明：6 步流程、答案格式、等级 |
| `scripts/kbqa.py` | 段落索引、检索、缺证/冲突判断、答案核对、result.json |
| `scripts/rfl.py` | 资料盘点、哈希、元数据与出处、重复与版本链（“科研资料入库”Skill 的 rfl 1.3.1，问答模式由 kbqa 打开）；需要落库/归档时也可直接用 |
| `scripts/repair.py` | 登记文档的状态、恢复、工单、索引重建、版本关系图（与入库 Skill 同源，1.5 新增） |
| `scripts/pdftext.py` | 没有 PDF 工具时读 PDF 正文（1.5.1 新增） |
| `scripts/test_kbqa.py`、`scripts/test_repair_qa.py`、`scripts/test_pdftext.py` | 30 项测试 |
| `dev/make_dev_case.py` | 开发用问答案例（人为构造：稿件 4 个版本含损坏版、完全相同的副本、报告、原始数据及修正版、压缩包内的补充表、无权限文件、别名表、版本说明、元数据表、6 个问题：有据、需看当前版本、中文、表格、资料没有、文件读不了） |
| `dev/make_repair_case.py` | 先修库再回答的案例（人为构造：9 份文档、别名、版本说明、4 个检索、8 条工单） |
| `references/method.md` | 分块、检索、版本区分、缺证判据、等级定义与边界 |
| `references/measured_gain.md` | 与不加载 Skill 的基础 Agent 的对照 |
| `examples/minimal/`、`examples/repair/` | 最小调用示例、先修库再回答的示例（标明为示例） |

## 调用

```sh
K="python3 scripts/kbqa.py --case /input/case.json --work /app/work --out /app/output"
$K auto                                    # 一条命令：start + ask（案例全部问题）+ 答案草稿 answers.draft.json（1.1 新增）
# 或者分步：
$K start                                   # 盘点 + 版本链 + 重复 + 段落索引；列出不能检索的文件及原因
$K ask --all                               # 案例里的问题：证据段落（坐标）、覆盖度、缺词、冲突、建议等级
$K ask "另一种问法"                          # 覆盖度低时换说法再问（最多再两轮）
#   写 /app/work/answers.json：每个论断 cites 段落 id，quote 逐字引文
$K answer --answers /app/work/answers.json # 核对引用，写 answers.md / evidence.csv
$K result --final                          # 有留给你的工单条目时加 --ops /app/work/ops.json（auto 已列好）
```

答案格式、等级定义见 `SKILL.md`。案例还要求整理/落库/归档时，用同目录的 `rfl.py ingest / verify / archive`（同一个 `--work`），`result` 会带上资料库部分。

## 输出

`result.json`：`case_id`、`status`、案例的 `output_contract` 字段（按字段名和说明逐词匹配；`a_and_b`、`A与B` 这类复合名放入两部分；映射写在 `contract_map`），然后 `summary`、`answers`（论断 + 引用 + 逐字引文核对 + 版本提醒）、`evidence`、`gaps`（没有完全支持的问题与缺什么）、`retrieval`、`uncertainty`、`conflicts`、`catalog`（每个文件的类型、大小、sha256 前 16 位、问题）、`index`（每个文件的段落数、不能检索的原因）、`versions`、`duplicates`、`permissions`、`failures`、`status_notes`、`change_records`；合同没要的库管理部分不写进去，列在 `not_included`；做过修复或工单时保留 `operations`、`recovery`、`aliases`、`unresolved`。result.json 一条记录一行，约 20 KB。另有 `answers.md`、`evidence.csv`（含段落原文和完整文件哈希），工作目录里 `passages.jsonl`（全部段落）。

## 异常处理

| 情况 | 处理 |
|---|---|
| 无读取权限 / 读失败 | 不读、不检索，`index` 写明原因；问题点名到它时建议等级 `blocked` |
| 损坏文件（PDF 无 `%%EOF`、PNG 无 `IEND`、ZIP 打不开） | 标为损坏，不检索，版本链中角色为 `damaged`，不会成为当前版本 |
| 扫描件无文字层 | 标为“无文字层，需 OCR”，不检索 |
| 目录为空 / 没有可检索文件 | 所有问题建议 `insufficient`，`status_notes` 说明 |
| 版本冲突 | 同一文档不同版本数字不同 → `conflicts` 标出，答案以当前版本为准并说明改了什么 |
| 不同文件互相矛盾 | 建议 `conflicting`，两方都引用 |
| 引用错误 | 段落 id 不存在、引文找不到、引用旧版未声明 → `problems`，状态保持 `partial` |

## 适用范围与限制

适用：一个项目文件夹（几十到几千个文件；PDF、DOCX、PPTX、XLSX、CSV/TSV、TXT/Markdown/LaTeX/JSON/HTML、压缩包）上的事实型问答与证据回链。限制：检索是词项匹配，不理解同义改写（覆盖度低时由 Agent 换说法再问）；扫描件需要 OCR；表格只取第一张工作表、前 2000 行；不判断论断在科学上是否正确，只判断资料里有没有、在哪里、哪个版本。

## 维护

作者 邢轲越。修改后运行 `python3 -m unittest scripts/test_kbqa.py scripts/test_repair_qa.py scripts/test_pdftext.py`。
