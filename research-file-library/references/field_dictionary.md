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
