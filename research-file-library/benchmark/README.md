# 测试集、标准答案和评分脚本

这里的东西都可以直接拿去测别的 Skill 或 Agent。评分不用模型：只比较文件、哈希和文字。

| 文件 | 用途 |
|---|---|
| `make_repair_case.py OUT [--gold GOLD.json]` | 案例 1（人为构造，英文）：9 份登记文档、别名、行政版本说明、4 个检索、8 条工单；一份丢失、一份被占位内容覆盖、一份哪里都没有 |
| `make_repair_case2.py OUT [--gold …]` | 案例 2（人为构造，中文）：备份有新有旧、要求改名、有访问限制、两份文档数值不一致、10 条工单 |
| `make_real_case.py REPO OUT [--gold …]` | 案例 3（**真实文件**）：本仓库 13 份真实文档和它们真实的旧版本，损坏方式是模拟的。REPO 填本仓库的克隆目录 |
| `make_notes_case.py OUT [--gold …]` | 案例 4（人为构造，英文）：没有登记表，新旧、作废、损坏只写在日志里；三份文档写着同一个 DOI。`--score GOLD OUT` 评分 |
| `make_folder_case.py folders/NAME.json OUT [--gold …]` | 案例 5–10：六个课题文件夹（4 个英文、2 个中文），**由别的模型编写，它们不知道这个 Skill 是什么**；标准答案也由它们写，再对照文件逐条检查。`--score GOLD OUT` 评分 |
| `make_dev_case.py OUT` | 入库案例（人为构造，19 个文件）：没有标准答案文件，由 `scripts/test_rfl.py` 核对 |
| `score.py GOLD.json 输出目录 [--input 输入目录] [--json]` | 按标准答案评分。记录按编号查找，不限字段名，所以不用 Skill 的结果也能用同一把尺子量 |
| `ablation_restore.py [库数] [种子] [--git REPO] [--csv OUT]` | 恢复规则的消融：随机损坏的资料库，每份文档应得的哈希已知 |
| `results/` | 已跑出的结果（CSV，逐次、逐组）：`side_by_side.csv` 有无 Skill 对照，`folders_without_register.csv` 案例 4–10，`restore_*.csv` 恢复规则 |

## 评分口径

- 只对任务、工单、输出合同明确要求的项计分。没人要求、但细心的资料管理员会做的事（例如把丢失的文档也列进索引并标明缺失）另记为“额外项”，不进总分。
- 一条工单拆成几条记录、答案引用了另一份同样正确的来源、因为条件自相矛盾而说明理由后没有执行，都算对。
- 对照运行时，每次都关在系统沙盒里：读不到标准答案，也读不到别的运行的输出。早先没有隔离的一批结果已作废，没有使用。

## 自己跑一遍

```sh
python3 benchmark/make_repair_case2.py /tmp/case2 --gold /tmp/gold2.json
# 让 Agent 按 /tmp/case2/task.md 完成任务，结果写到 /tmp/out2
python3 benchmark/score.py /tmp/gold2.json /tmp/out2 --input /tmp/case2
python3 benchmark/ablation_restore.py 40 7                    # 约 1 分钟
python3 benchmark/ablation_restore.py 40 7 --git <任意 git 仓库>   # 用真实文件和真实旧版本
```
