# 先修库再回答的示例（示例，不是正式案例结果）

输入由 `benchmark/make_repair_case.py` 生成（人为构造）：一个 9 份文档的小资料库，文档登记、别名、行政版本说明、4 个检索和 8 条工单都写在 `case.json` 里；旧索引过期，一份文件丢失（备份里有好的），一份被占位内容覆盖，一份（DOC-99）哪里都没有。

```sh
python3 benchmark/make_repair_case.py /tmp/kbqa_repair
K="--case /tmp/kbqa_repair/case.json --work /tmp/kbqa_repair/work --out /tmp/kbqa_repair/out"
python3 scripts/kbqa.py $K auto                      # zsh 里把 $K 写成 ${=K}
python3 scripts/kbqa.py $K answer --answers examples/repair/answers.example.json
python3 scripts/kbqa.py $K result --final --ops examples/repair/ops.example.json
```

看点：S1 用别名“coating SOP”找到当前版本；S3 的证据来自恢复后的文件（资料库里原来那份是占位内容），并且如实回答“没有文件解释原因”；S4 资料里没有。`example_output/`：`result.json`、`answers.md`、`index_changes.csv`。`status` 是 `partial`，因为 DOC-99 找不回来。路径已换成 `<input>`、`<run>`，哈希只留前 16 位。
