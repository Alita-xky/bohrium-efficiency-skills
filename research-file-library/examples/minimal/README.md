# 最小调用示例（示例，不是正式案例结果）

输入由 `dev/make_dev_case.py` 生成（人为构造的 19 个文件：三版稿件 + 定稿、损坏的 v3、完全相同的副本、改名备份、原始 XRD 数据及修正版、中文和特殊字符文件名、压缩包、无权限文件、别名表、版本说明、元数据表、部分失效的旧索引、三个检索问题）。PDF/DOCX/PNG/ZIP 是二进制文件，提交包只收文本，所以这里放生成脚本而不是文件本身。

```sh
python3 dev/make_dev_case.py /tmp/rfl_demo
R="python3 scripts/rfl.py --case /tmp/rfl_demo/case.json --work /tmp/rfl_demo/work --out /tmp/rfl_demo/out"
$R start && $R ingest && $R verify && $R ask --all && $R archive
$R result --answers examples/minimal/answers.example.json --final
```

`example_output/` 是这样跑出来的示意输出（路径已换成 `<input>`、`<run>`）：`result.json`、`manifest.csv`、`versions.json`、`directory_tree.txt`、`SHA256SUMS.txt`、`library_index.csv`、`ops_head.txt`（操作日志 ops.jsonl 的前 12 行）、`result.md`。`answers.example.json` 只答了 1 个问题，所以示例的 `status` 是 `partial`，`status_notes` 写明另外 2 个未答。
