# 字段字典与目录规范

## 目录模板字段（`{字段}`）

| 字段 | 含义 | 取值来源（按优先级） | 缺失时 |
|---|---|---|---|
| `project` | 项目/课题号 | 伴随表格 project 列 → 案例/任务里唯一出现、且与表格一致的项目号（整批）→ 文件名里的“字母-数字”码（排除仪器+日期） | `unknown-project` |
| `year` | 年份 | 表格 year/date → 文件名日期 → 路径中的年份 → 文档内嵌创建时间 → EXIF → 正文第一处日期 | `unknown-year` |
| `category` | 资料类别 | 表格 type 列 → 按路径/文件名/类型的规则（manuscript、raw_data、analysis、supplement、figure、scan、admin、reference、document、table、archive、other） | `other` |
| `doc` | 文档名（同一文档的所有版本共用） | `plan.doc_names` → 当前版本文件名去掉版本/日期/副本/定稿标记 → 题名 | — |
| `doc_id` | 文档编号 D001… | 归并结果 | — |
| `name` / `stem` / `ext` | 原文件名 / 不含扩展名 / 扩展名 | 源文件（只把 `/ \ : * ? " < > |`、控制字符和空白换成 `_`） | — |
| `version` | `v1`、`v2`… | 版本链中的次序 | — |
| `author` | 第一作者姓 | 表格 author → Office creator → XMP/PDF Author → 正文 author 行 | `unknown-author` |
| `date`、`instrument`、`type` | 日期、仪器、内容类型 | 同上，仪器只来自表格 | `unknown-…` |

旧版本放在当前版本目录下的 `_versions/`，文件名加 `__v<次序>`，作废/损坏的再加 `_deprecated` / `_damaged`（`plan.old_versions`: `subfolder` | `suffix` | `same`）。完全相同的副本默认不复制（`plan.duplicates`: `record_only` | `copy`）。

## 清单列（`manifest.csv`）

`id` 源文件编号 · `source` 源路径（压缩包成员为 `包!/成员`）· `action` copied / not_copied_duplicate / already_present / skipped / failed · `target` 库内路径 · `sha256_source` / `sha256_target` · `verified` 复制后哈希一致 · `size` · `type`（按内容）· `category` · `doc_id` · `version_order` · `version_role` current / older version / deprecated / damaged · `current` · `duplicate_of` · `title` `author` `year` `date` `project` `doi` `version` · `field_sources` 每个字段的出处 · `missing_fields` · `mtime` · `mode` 源权限 · `reason` · `conflict` · `problems`

## 操作日志（`ops.jsonl`，一行一个操作）

`at` 时间 · `op` copy / dedupe / skip / skip_existing / conflict / verify / archive / abort · `file` 源 · `target` · `sha256` · `verified` · `error` / `reason`

## 版本记录（`versions.json`）

每份文档：`doc_id`、`label`、`current`、`current_because`、`versions[]`（次序、文件、角色、sha256、内容相同的副本、证据：版本号/日期/内嵌日期/修改时间/定稿标记）、`supersedes[]`（新、旧、依据、差异：大小、正文重合度、增删行数、第一处改动、字段变化）、`grouped_because`、`conflicts`、`notes_used`。

## 旧索引核对状态

`ok` 路径和哈希都一致 · `changed` 路径在、内容变了 · `changed_recoverable` 内容变了但别处有原内容 · `moved_or_renamed` 路径不在、内容在别处 · `missing` 都找不到 · `no_hash_in_index` 索引没给哈希。

## 没有登记表的文件夹（1.5 起）

`library_index` 每个文件一条：`doc_id`、`file`（输入路径）、`library_path`（库内路径）、`title`、`status`（`current` / `older version` / `withdrawn` / `damaged`）、`reason`（依据，说明文字原样引用）、`sha256`、`identical_copies`。`version_relations` 每步替代一条：`newer`、`older`、`doc_id`、`basis`。

`todo.json` 的 `status_changes`（也可以直接写成工作目录的 `relations.json`）：Agent 读说明、日志、邮件后得出的、和规则不一样的判断。

| 写法 | 意思 |
|---|---|
| `{"at": "notes/log.md line 12", "newer": "a.md", "older": "b.md"}` | a 替代 b |
| `{"at": …, "withdrawn": "c.md"}` | 撤回、不再使用，而且没有替代品 |
| `{"at": …, "damaged": "d.csv"}` | 损坏、只存下一部分、数据不可信 |
| `{"at": …, "current": "e.md"}` | 规则判错了，它仍然有效 |
| `{"at": …, "separate": ["f.md", "g.md"]}` | 是两份文档，不是两个版本 |

`at` 是读到这句话的文件和行号。文件或行号不存在、名字对不上、只写了 `newer` 没写 `older` 的不采用，原因会印出来。那一行没写文件名时照样采用，`reason` / `basis` 里注明 “the agent's reading”。同一行里一份写 `withdrawn`、另一份写 `current` 的，按新旧替代处理。

## 登记文档的状态（修库案例，1.3 起）

| 状态 | 含义 | 交付什么 |
|---|---|---|
| `ok` / `ok_no_recorded_hash` | 在登记的路径上，哈希一致 / 案例没登记哈希 | 原样 |
| `restored_content` | 登记的路径上是别的内容，别处有哈希一致的副本 | 哈希一致的那份；错误内容移到 `_quarantine/` |
| `restored_missing` | 登记的路径上没有文件，备份里（或内容登记为相同的另一份文档）有哈希一致的 | 那一份的副本 |
| `moved` | 文件在别的路径上，哈希一致 | 放回登记的路径 |
| `restored_by_name` | 只有同名文件，案例没登记哈希 | 同名文件，标明未确认 |
| `candidate_not_confirmed` | 有同名文件，但哈希与登记不符 | 不当作该文档，单独存放 |
| `changed_no_good_copy` | 登记的路径上内容变了，哪里都没有对的 | 原样保留，标明不是登记的那一版 |
| `missing` | 哪里都没有 | 不交付，写明找过哪些文件 |

## 工单结果

`done`（重新哈希交付文件后才写）、`already_ok`、`done_with_open_items`（做了，但有列出的遗留项）、`done_not_hash_confirmed`、`not_possible`（附原因）、`needs_agent`（要写句子或做判断，留给 Agent）。每条都带操作前后的完整 sha256 和依据。

## 检索结果里的提示

| 字段 | 含义 | 怎么写答案 |
|---|---|---|
| `words_in_no_file` | 问题里的词在任何文件里都没有 | 多半是“资料里没有” |
| `named_document_is_lost` | 问题点名的文档，文件已丢失（1.4 新增） | 写明文件已丢失，不用别的文档的内容代替 |
| `conflicts` | 两份现行文档的数值不同 | 两个都写，注明编号 |
| `numbers_in_no_file` | 答案里的数字在资料中找不到（1.4 新增） | 改正，或在 `computed` 里写明怎么算的 |
