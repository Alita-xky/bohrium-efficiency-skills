# 修库示例（示例，不是正式案例结果）

输入由 `benchmark/make_repair_case.py` 生成（人为构造）：一个 9 份文档的小资料库，文档登记、别名、行政版本说明、检索和 8 条工单都写在 `case.json` 里；旧索引过期，一份文件丢失（备份里有好的），一份被占位内容覆盖，一份（DOC-99）哪里都没有。

```sh
python3 benchmark/make_repair_case.py /tmp/rfl_repair
R="--case /tmp/rfl_repair/case.json --work /tmp/rfl_repair/work --out /tmp/rfl_repair/out"
python3 scripts/rfl.py $R auto                       # zsh 里把 $R 写成 ${=R}
python3 scripts/rfl.py $R result --todo examples/repair/todo.example.json --final
```

`auto` 自己做完 7 条工单（W6 恢复 DOC-99 做不到，写明原因），把 4 个检索问题和 W8（要写一句中文摘要）列进 `<work>/todo.json`；`todo.example.json` 是填好的样子。`example_output/`：`result.json`、重建后的索引 `index.json`、`index_changes.csv`（旧索引 → 新索引逐行变化和依据）。`status` 是 `partial`，因为 DOC-99 找不回来。路径已换成 `<input>`、`<run>`，哈希只留前 16 位。
