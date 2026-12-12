# 带版本和段落引用的科研知识库问答 Skill（research-kb-qa）

作者 邢轲越 · 版本 1.4.0 · GitHub：见 `GITHUB_URL.txt`

## 好任务：解决什么真实问题

团队问“这个数据最后是多少、出自哪份材料”时，Agent 常常给出通顺的回答，但引用指向的文件、段落或版本对不上：那句话可能出自已被替代的旧稿，可能是副本里的重复，也可能根本不支持答案；资料里没有的东西也被“答”了出来。读者既不能快速回到原文核对，也无法判断知识库里到底有没有依据。这个 Skill 让每个关键论断都落到可回链的“文件 · 版本 · 页码 · 段落”，并由程序逐条核对；资料没有、证据冲突、文件读不了时明确分级并说明缺什么。

## 好作品：怎么用

两个只用 Python 标准库的脚本：`rfl.py`（盘点、哈希、权限、元数据出处、按内容判重复、按说明/版本号/日期排版本链）和 `kbqa.py`（问答层）。Agent 按 `SKILL.md` 走 6 步：

1. `start`：盘点 + 版本链 + 段落索引（PDF 按页和段、DOCX 按段、表格按行、文本按段与行号），列出不能检索的文件及原因。
2. `ask`：每个问题的证据段落及坐标、覆盖度（按稀有程度加权）、找不到的词、版本间或文件间的数字冲突、问题点名却读不了的文件、建议等级。
3. Agent 写 `answers.json`：每个论断引用段落 id，尽量给逐字引文；没有依据写 `no_evidence` 与缺什么，读不了写 `blocked`。
4. `answer`：逐条核对引用（id 存在、引文逐字出现、共同词、是否引用了旧版本）。
5. 需要整理归档时用 `rfl.py ingest / verify / archive`。
6. `result`：`result.json` 先写案例要求的字段，附 `answers.md`、`evidence.csv`；全部段落写在工作目录的 `passages.jsonl`。

适用：项目文件夹上的事实型问答与证据回链（PDF、DOCX、PPTX、XLSX、CSV、文本、压缩包）。限制：词项检索不理解同义改写（由 Agent 换说法再问）；扫描件需 OCR；不判断结论的科学正确性。方法细节见 `references/method.md`，最小示例见 `examples/minimal/`（标明为示例）。

## 好效果：对比

开发用案例（人为构造的 19 个文件、6 个问题，覆盖版本差异、重复副本、压缩包内表格、资料没有、文件无权限），Claude Haiku 代跑（平台用 DeepSeek Harness，本地没有 DeepSeek 额度，这是替代对照）：

| | 不加载 Skill | 加载 Skill |
|---|---|---|
| 用时 / 花费 | 78 s / $0.021 | 61 s / $0.021 |
| 引用形式 | 自由文本（“page 1, body line 4”） | 段落 id → 文件 · 版本序号（当前/旧版）· 页 · 段 · 行，附 sha256 |
| 引用是否经程序核对 | 否 | 是（id、逐字引文、旧版本提醒） |
| 复核材料 | 只有 result.json | result.json + answers.md + evidence.csv（+ 工作目录 passages.jsonl） |
| 缺证/受阻 | 文字说明 | 等级 + 缺什么 + 点名读不了的文件 |

两边答案都合理；Skill 的增益在可核验性：任何人拿段落 id 就能在 `passages.jsonl`（工作目录）和原文里找到依据。详细记录见 `references/measured_gain.md`；11 项测试见 `scripts/test_kbqa.py`。
