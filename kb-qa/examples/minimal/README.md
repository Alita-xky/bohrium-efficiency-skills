# 最小调用示例（示例，不是正式案例结果）

输入由 `benchmark/make_dev_case.py` 生成（人为构造；PDF/DOCX/PNG/ZIP 是二进制文件，提交包只收文本，所以这里放生成脚本）。6 个问题：Q1 需要看当前版本（各版本数字不同），Q2 元数据表，Q3 中文报告，Q4 压缩包里的表格，Q5 资料里没有，Q6 需要的文件无读取权限。

```sh
python3 benchmark/make_dev_case.py /tmp/kbqa_demo
K="python3 scripts/kbqa.py --case /tmp/kbqa_demo/case.json --work /tmp/kbqa_demo/work --out /tmp/kbqa_demo/out"
$K start && $K ask --all
$K answer --answers examples/minimal/answers.example.json
$K result --final
```

`answers.example.json` 故意在 Q2 写了一个不存在的段落 id（`F099:row1`），用来展示核对：`example_output/answers.md` 里 Q2 的等级是 `supported_with_problems`，`result.json` 的 `status` 因此是 `partial`。`example_output/` 里：`result.json`、`answers.md`、`evidence.csv`。每个问题的证据、覆盖度、缺词、冲突、建议等级在 `<work>/ask.json`，全部段落在 `<work>/passages.jsonl`，按上面的命令跑一遍就有（约 23 KB 和 11 KB，提交包里不放）。路径已换成 `<input>`、`<run>`，哈希在示例里只留前 16 位。
