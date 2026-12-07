# DSH 运行记录说明（样例，最终版代码）

- 时间：2026-11-29 12:10:55–12:17:05 UTC
- DSH：deepseek-harness 源码 0.2.3-alpha.3，`--profile headless`；插件用 `dsh plugin --profile headless add <claim-ledger>` 安装；启动时加 `--patch dev/no-session-upload.yml`（关闭会话日志上传）
- 模型：DeepSeek 官方 API，`deepseek-official` / `deepseek-flash`（智能体与插件内部调用相同）
- 用户原话：见 `prompt.txt`
- 记录文件：
  - `final_answer.txt`：智能体最终回答（DSH stdout）
  - `reasoning.txt`：模型推理流（DSH stderr，无时间戳）
  - `tool_calls.jsonl`：插件记录的每次工具调用（参数、耗时、返回内容）
  - `trace.jsonl`：由以上三者拼成的对话记录（Playground 轨迹格式 2，`playground trace validate` 通过），由 `tools/build_trace.py` 生成，未改写内容，只缩短了本机路径
- 插件产物：`claim-ledger/sample/output_dsh/`（`model_calls.jsonl` 为插件内部 15 次模型调用逐条记录）
- 对照答案：`node claim-ledger/test/check_sample.mjs claim-ledger/sample/output_dsh/ledger.json` → 15/15 查出，8/8 无误报
- 用时与花费：约 6 分钟（其中台账 294 秒）；DeepSeek 0.13 元
