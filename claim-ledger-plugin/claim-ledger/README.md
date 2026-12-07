# 论断台账 Claim Ledger（DeepSeek Harness 插件）

投稿或改终稿之前，把论文里每一句“有依据”的话和它的依据逐条对上：

| 检查 | 查什么 | 依据是什么 |
|---|---|---|
| 参考文献 | 论文是否存在；标题、作者、年份、发表处是否对得上 | arXiv / DBLP / Crossref / OpenReview 记录，网页类引用检查网址和标题 |
| 引用支持 | 被引论文是否真的说过本句归给它的内容 | 原文摘要与全文段落；模型必须摘一句原文，程序核对这句原文真实存在，否则判断作废 |
| 数字出处 | 稿中每个数来自哪个结果文件的哪个字段；结果更新后哪些数过期 | 结果文件（json/csv/md）里的确切地址与取值，按稿中小数位核对取整；`numbers.lock.json` 记录绑定 |
| 比较与显著性 | “A 低于 B”是否有检验支撑；表格星号与检验是否一致；多重比较是否交代 | 结果文件里的检验记录（p 值） |
| 过程说法 | “我们阅读了…”“由读者确认”这类话：谁做的、有没有记录 | 作者提供的记录文件；写明由模型完成则单独标出 |
| 投稿包 | 姓名、用户名、邮箱、本机路径、密钥、非匿名链接、致谢、PDF/媒体元数据、编译文件 | 逐个文件（含 zip 内、PDF 元数据与正文） |

**输入**：LaTeX 源码（主 .tex + .bib，自动跟随 `\input`），或只有 PDF（需要 `pdftotext`；编号式 [3] 与作者-年份式 (Smith et al., 2020) 引用都能识别，参考文献列表由模型解析、无模型时按规则解析）。PDF 输入时表格没有结构，数字核对只针对正文。

结果写进 `report.html`（工作台：逐条显示位置、判断和证据，可标“已修改 / 保留不改 / 工具判错了”并导出 `decisions.json`）、`ledger.json`（全部记录）和 `numbers.lock.json`。

## 安装与启动（DSH 0.2.3-alpha.3 实测）

需要 Node.js ≥ 24.22.3 或 ≥ 26.13.1（DSH 本身的要求）。插件只用 Node 自带模块；可选用 `pdfinfo` / `pdftotext`（poppler）读 PDF 元数据和正文，没有也能运行。

**安装（任选一种 DSH 运行方式，命令前缀分别是 `dsh` 或源码目录里的 `pnpm dsh`）：**

```sh
# 1. 把插件装进一个 profile（会在 $DSH_HOME/profiles/<名字> 里登记，不改 DSH 本体）
dsh plugin --profile web add /path/to/claim-ledger
# 2. 启动
dsh web --profile web
```

打开 `http://127.0.0.1:3080`，在 **设置 → 模型** 填入你自己的 DeepSeek API 密钥。插件不带任何密钥；它的模型调用走 DSH 里配置的提供方（插件配置 `provider` / `model`，默认 `deepseek-official` / `deepseek-flash`，可在 `cordis.patch.yml` 改）。

**处理未公开的稿件前，请先关闭 DSH 的会话日志上传。** 使用 DeepSeek 官方接口时，DSH 默认会把完整会话日志（含工具参数与结果、工作区路径）随后续请求上传。关闭方法：Web **设置 → 通用** 关掉“在使用官方模型 API 时上传 Session Log”；或启动时加 `--patch /path/to/claim-ledger/dev/no-session-upload.yml`。插件自己对模型的调用只发送待核对的句子和原文片段。

开发时也可以不安装、临时挂载：`pnpm dsh web --patch /path/to/claim-ledger/dev/cordis.yml`（先把文件里的绝对路径改成本机路径）。

**一次性任务（无界面）：**

```sh
dsh plugin --profile headless add /path/to/claim-ledger      # 一次
DEEPSEEK_API_KEY=... dsh --profile headless "用 claim-ledger 检查 /path/to/paper 这篇论文，结果文件在 /path/to/results"
```

**不经过 DSH 的命令行（同一套代码）：**

```sh
node bin/claim-ledger.mjs /path/to/claim-ledger.json --backend none        # 只跑规则部分，不用模型
CLAIM_LEDGER_BASE_URL=https://api.deepseek.com CLAIM_LEDGER_API_KEY=... CLAIM_LEDGER_MODEL=deepseek-flash \
  node bin/claim-ledger.mjs /path/to/claim-ledger.json --backend openai
```

## 在 DSH 里怎么用

对智能体说“检查这篇论文”即可；插件自带的 `claim-ledger` Skill 会让它按顺序调用：

1. `claim_ledger_init`：指定论文文件夹（或一个 PDF 文件）、结果文件夹（数字来自哪里）、要提交的文件夹或 zip，生成 `claim-ledger.json`。表格标签和结果字段名不同时（如表头 `Pin+`、字段 `S+PinHard`），给 `aliases`。
2. `claim_ledger_run`：跑全部检查，返回统计和需要作者处理的条目，生成 `report.html`。
3. `claim_ledger_show`：查看某一节某条的完整记录（原句、引文、出处地址、候选值），智能体据此解释和给出改法。
4. 改稿后再跑；接受新数字后 `update_lock: true`。之后结果文件一变，`claim_ledger_stale` 不用模型就能列出过期的数。
5. `claim_ledger_scan_package`：交稿前扫描要提交的文件夹 / zip / PDF。

## 用样例跑一遍并核对结果

`sample/` 是脱敏样例（虚构论文与结果文件，带人为埋入的错误与答案表 `test/EXPECTED_sample.md`）：

```sh
node sample/plant_secret.mjs                                     # 先在样例投稿包里放一个假密钥（不随包分发，避免被上传扫描当成真泄露）
node bin/claim-ledger.mjs sample/claim-ledger.json --backend none   # 规则部分
# 或在 DSH 中：「用 claim-ledger 检查 <绝对路径>/sample」
```

打开 `sample/.claim-ledger/report.html`，对照 `test/EXPECTED_sample.md` 逐条核对每一处埋入的错误是否被查出、证据是否指向正确位置；或运行 `node test/check_sample.mjs` 自动打勾。包里的 `sample/output_dsh/` 是作者在 DSH 中用 DeepSeek 跑出的同一份结果（15/15 查出、8/8 无误报），`run_records/` 是那次运行的对话记录。

**模拟“结果更新后数字过期”：** 跑过一次后（会生成 `numbers.lock.json`），把 `sample/results/main_results.json` 里 `llama2-13b.rag.acc` 从 0.583 改成 0.571，再在 DSH 里说“结果文件更新了，看看哪些数过期”（调用 `claim_ledger_stale`），应报告表 1 的 58.3 需改为 57.1。

## 测试

```sh
node --test test/            # 8 组单元测试，不联网、不调模型
node test/plugin_smoke.mjs   # 不启动 DSH、不调模型，逐个调用插件注册的 5 个工具
node test/check_sample.mjs   # 对照样例答案表（加参数 sample/output_dsh/ledger.json 可核对随包附带的 DSH 运行结果）
```

真实使用、准确率测量和与原做法的比较见 `CASE.md`。

## 设计要点

- **判断必须带证据**：引用支持要逐字原文（程序校验存在），数字要结果文件地址（程序校验取整），否则标“未核对”而不是“通过”。
- **模型只做需要理解的那几步**：抽出数字含义、在规则筛出的候选中选出处、判断原文是否支撑；其余全部是确定性的程序。所有模型调用记在 `model_calls.jsonl`，相同问题走缓存，重跑不花钱、结果可复现。
- **作者拍板**：工具不改稿；工作台记录作者对每条的处理与理由，导出的 `decisions.json` 放进输出文件夹后，下次报告自动带入。
- **宁缺毋滥**：模型拿不准的数字不硬配出处，报“无出处 / 待确认”；表格同一行部分数字找不到出处时，找到的那几个也降为待确认（常见于抄自旧版结果文件）。

## 来源与改进

未复用其他作品的代码。外部服务：arXiv API、DBLP、Crossref、OpenReview（公开接口，有本地缓存与限速）。
