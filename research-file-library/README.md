# 科研资料入库、版本管理与归档（research-file-library）

版本 1.5.0（2026-12-17）· Python 3.8+，只用标准库（PDF：有 `pdftotext` 就用它，没有就用自带的读取程序 `pdftext.py`；读不出的文件会写明原因）· 不联网 · 运行环境：DeepSeek Harness（平台）；对照用 Claude Haiku（见 `references/measured_gain.md`）

> **1.3.1 及以前的版本有错，请用本版。** 用真实文件测试时发现：数据文件会被误当成登记表、内容相同的两份文档只交付一份、相似的文档被说成新旧版本、`library_index` 只有摘要而不是每份文档一条。改动清单见 `SUBMISSION.md`，测量结果见 `references/measured_gain.md`。

一批要交接的科研文件（原始数据、稿件各版本、报告、扫描件、补充材料、改过名的备份）交给 Agent 后，它常见的做法是给一份漂亮的分类建议，或者把文件挪来挪去却不留清单；同名的后者覆盖前者，打不开的文件静默跳过，元数据靠文件名猜。本 Skill 让 Agent 用一个脚本完成真正的落库，并让每一步都能被别人核对：

- **每个输入文件都有去向**：复制并校验了哈希 / 作为某文件的完全相同副本只记录 / 跳过并写明原因（损坏、空文件、无权限、符号链接、不安全的压缩包成员）。
- **重复按内容判断**（sha256），**版本按说明文件、版本号、日期和正文判断**，不按文件名；每个判断都写出依据和冲突。
- **元数据每个值都有出处**：伴随表格的哪一行哪一列、文档内嵌属性、正文第几行，或文件名；其他来源的不同值保留。
- **修一个旧资料库**（1.3 新增）：读懂 `case.json` 里直接写的文档登记、别名、行政版本说明、元数据和工单；丢失或被覆盖的文件用**哈希与登记一致**的副本恢复，错误内容隔离保存；旧索引按原格式重建，逐行核对；工单逐条给出结果、前后哈希和依据，做不到的写明原因；最后删掉一份交付文件再用恢复脚本找回，实测恢复可用。
- **没有登记表的文件夹**（1.5 新增）：把说明、日志、邮件原文带行号印出来；谁替代谁、哪份撤回或损坏由 Agent 判断，工具核对文件和行号、保留原文作依据，再重排版本、索引和文件库。
- **源文件只读**：不移动、不改名、不覆盖；落库是复制，复制后重算哈希；所有操作写入日志，并生成可执行的恢复脚本。

## 目录

| 路径 | 内容 |
|---|---|
| `SKILL.md` | Agent 读的说明：7 步流程、判断规则、诚实状态、输出 |
| `scripts/rfl.py` | 全部功能（start / ingest / verify / ask / archive / result） |
| `scripts/repair.py` | 由 rfl.py 调用：案例自己声明了什么、每份登记文档的状态、工单、索引重建、版本关系图、恢复演练（1.3 新增） |
| `scripts/pdftext.py`、`scripts/test_pdftext.py` | 没有 PDF 工具时读 PDF 正文（1.3.1 新增）；9 项测试 |
| `scripts/test_repair.py` | 27 项测试（修库案例和它的其他写法、真实文件里见过的情况、大资料库、点名文档的检索） |
| `scripts/test_rfl.py` | 28 项测试（开发案例全流程、auto、换模板重入库、没有登记表的文件夹、Agent 的判断怎样生效、旧版 Python 语法 + 单元） |
| `benchmark/` | 十一个案例（其中六个文件夹由另一个模型编写）的生成脚本、标准答案、评分脚本、恢复规则的消融、逐次结果；说明见 `benchmark/README.md`，可直接用来测别的 Skill |
| `references/field_dictionary.md` | 目录模板字段、元数据字段、清单列、操作日志、版本角色的字典 |
| `references/measured_gain.md` | 与不加载 Skill 的基础 Agent 的对照记录 |
| `examples/minimal/` | 最小调用示例（输入 + 示意输出，均标明为示例） |
| `examples/repair/` | 修库示例（填好的 todo.json + 示意输出） |

## 调用

```sh
R="python3 scripts/rfl.py --case /input/case.json --work /app/work --out /app/output"
$R auto                          # 一条命令：start → ingest（修库案例同时恢复文件、重建索引、做工单）→ verify → ask → archive → result
$R result --todo /app/work/todo.json --final   # auto 把留给 Agent 的问题和工单条目写进 todo.json，编号和证据已填好；新旧、撤回、损坏的判断写在 status_changes；填完收尾
# 或者分步（zsh 里把 $R 写成 ${=R}）：
$R start                         # 盘点 + 哈希 + 类型 + 权限 + 字段（带出处）+ 重复/版本 + 说明文件 + 旧索引核对；写出 partial 的 result.json
$R ingest [--plan plan.json]     # 按目录模板复制落库（旧版本进 _versions/，重复只记录），复制后校验哈希，写清单/日志/恢复脚本
$R verify                        # 重新计算所有落库文件的哈希
$R ask --all                     # 用案例里的检索问题搜资料库（字段 + 正文），每个候选带出处
$R archive                       # 打包 library + 清单 + 校验和，重读每个成员核对
$R result --answers answers.json --final
```

目录模板默认 `{category}/{doc}/{name}`；案例写了模板（如 `{project}/{year}/{category}/{name}`）时自动采用，也可以用 `plan.json` 或 `--template` 指定。可用字段：`category doc doc_id name stem ext year project author version type date instrument`。没有值的字段落成 `unknown-<字段>`，不猜。

## 输出

`/app/output/` 下：`library/`（落库结果）、`manifest.csv`（每个源文件一行：去向、源哈希、复制后哈希、版本角色、字段及出处）、`versions.json`（每份文档的版本链：谁替代谁、依据、差异）、`ops.jsonl`（每个操作一行）、`recovery.sh`（`restore <id>` 恢复单个文件，`undo` 撤销整次入库）、`SHA256SUMS`、`library_index.csv`（新索引）、修库时另有按旧索引原格式重建的 `library/<旧索引名>` 和 `index_changes.csv`（逐行变化与依据）、`directory_tree.txt`、`archive/<case>_archive.zip` 与其 `.sha256`、`result.json`、`result.md`。

`result.json` 先写 `case_id`、`status`，然后是案例自己的 `output_contract` 字段（中英文字段名都能对上；`failures_and_recovery` 这类复合名同时放入两部分），再是 `summary`、`inventory`、`manifest`、`directory`、`metadata`、`versions`、`duplicates`、`checksums`、`operations`、`provenance`、`permissions`、`failures`、`recovery`、`index`、`answers`、`archive`、`rules_applied`、`unresolved`、`status_notes`、`uncertainty`、`change_records`。同一份内容只写一次。修库案例的版本关系用案例自己的文档编号写：`documents`（每份的角色）、`edges`（谁替代谁 + 说明原文）、`replaced_wrong_content`（被换掉的错误内容，这是修复，不算新版本）、`identical_copies`。1.2 起 result.json 是简表（一条记录一行，19 个文件约 35 KB；哈希只写前 16 位，长列表截断并指向旁边的文件），完整记录在 `manifest.csv`、`versions.json`、`SHA256SUMS`、`ops.jsonl`；每个字段的全部候选值在工作目录的 `manifest_full.json`（也打进归档包）。

## 关键做法

| 问题 | 做法 |
|---|---|
| 文件类型 | 按内容头字节判断（PDF、DOCX/XLSX/PPTX、ZIP、TAR、GZIP、PNG、JPEG、TIFF、HDF5、NetCDF、SQLite、文本类），扩展名不符记为问题 |
| 元数据 | PDF Info 与 XMP（有 `pdfinfo` 时用它，能读压缩对象流里的 Info）、Office `core.xml`、图片尺寸与 EXIF 时间、文本中的 title/author 行、DOI、正文第一处日期；伴随表格（CSV/TSV/XLSX/JSON）按文件名列对上文件；优先级：表格 > 内嵌属性 > 正文 > 文件名 |
| 同一文档 | 别名表、说明文件同一行提到两个文件、同 DOI 且正文有重合、同题名、正文规范化后相同、去掉版本/日期/副本/定稿标记后文件名相同（仅同类文件）、正文 5 词片段重合 ≥ 0.5 |
| 版本先后 | 说明文件里“A 替代 B / B → A / supersedes”优先；其次两边都有的版本号、定稿标记、说明/文件名里的日期、内嵌日期，最后才是修改时间（拷贝会改修改时间）；信号互相矛盾时写进 `conflicts` |
| 当前版本 | 说明文件指明“最终/当前/以此为准”的；否则是没被标为作废或损坏的最新版本 |
| 旧索引 | 每行路径 + 哈希：一致 / 内容变了 / 内容变了但别处有原内容（可恢复）/ 路径没了但内容在别处（移动或改名）/ 丢失；以及不在索引里的文件 |
| 登记的文档 | 记录的哈希对照实际文件：`ok`、`restored_content`（原位置内容不对，别处有对的）、`restored_missing`、`moved`、`restored_by_name`（没有哈希可证）、`candidate_not_confirmed`（同名但哈希不符，不采用）、`changed_no_good_copy`、`missing` |
| 工单 | 从 `case.json`、JSON/CSV 工单文件或 Agent 写的 `work_order.json` 读取；重新哈希交付文件后才写 `done`，否则是 `already_ok`、`done_with_open_items`、`done_not_hash_confirmed`、`not_possible`（附原因）、`needs_agent` |
| 压缩包 | 安全展开到工作目录（拒绝 `../` 和绝对路径成员，旧式 GBK 文件名转码），成员作为独立文件入库，路径写成 `包名!/成员` |
| 重复运行 | 同一计划重跑：目标位置已有相同哈希的文件记为 `already_present`，不重复复制；内容不同则另存 `__new` 并记冲突。换了计划（模板等）重跑：先撤回上次由本工具复制、哈希一致的文件，再按新计划入库，日志记 `undo_previous_ingest` |

## 异常处理

| 情况 | 处理 |
|---|---|
| 无读取权限 / 读失败 | 不哈希、不复制，清单记 `skipped` 与原因，`failures` 列出 |
| 损坏（PDF 无 `%%EOF`、ZIP 打不开）、空文件 | 照常入库并标出问题，版本角色为 `damaged`，不当作当前版本 |
| 复制后哈希不符 | 重试一次；仍不符记 `failed`，状态保持 `partial` |
| 重名冲突 | 不覆盖，新文件加 `__2`，写入 `conflict` 与日志 |
| 元数据缺失 / 冲突 | 缺失留空并列在 `metadata[].missing`；冲突两个值都保留并写出处 |
| 存储空间不足 | 复制前检查，不够则不开始复制并说明 |
| 案例列出的文件不存在 | 记入 `failures.missing_materials` |

## 适用范围与限制

适用：一批本地文件（几十到几千个）的整理入库、去重、版本梳理、元数据清单、旧索引核对、交接归档。不适用：在线网盘/文献管理软件账号内的操作；需要 OCR 才能读的扫描件正文（只记元数据并标注“无文字层”）；语义层面的“哪个结论更新”判断（只给内容差异，不替作者下结论）。

## 维护

作者 邢轲越。问题与改进通过 GitHub 仓库提交。修改脚本后运行 `python3 -m unittest scripts/test_rfl.py scripts/test_repair.py scripts/test_pdftext.py`。
