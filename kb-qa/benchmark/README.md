# 测试集、标准答案和评分脚本

这里的东西都可以直接拿去测别的 Skill 或 Agent。评分不用模型：只比较文件、哈希和文字。

| 文件 | 用途 |
|---|---|
| `make_repair_case.py`、`make_repair_case2.py` | 先修库再回答的案例 1、2（人为构造，英文 / 中文），`--gold` 写出标准答案 |
| `make_real_case.py REPO OUT` | 案例 3（**真实文件**）：本仓库 13 份真实文档和它们真实的旧版本，损坏方式是模拟的；5 个问题，其中一个问的是已丢失的文档 |
| `make_dev_case.py OUT` | 问答案例（人为构造，19 个文件、6 个问题），由 `scripts/test_kbqa.py` 核对 |
| `score.py GOLD.json 输出目录 [--input 输入目录] [--json]` | 按标准答案评分：取值、来源文档、逐字引文、恢复的文件、索引、工单、哈希、版本 |
| `ablation_qa.py [文档数] [种子] [--csv OUT]` | 检索的消融（小节标题、版本权重、合并副本、简称各关掉一次），以及引用核对的错误注入：12 种答案，每种 40 个 |
| `ablation_real.py REPO [库数] [种子] [--csv OUT]` | 用一个 git 仓库的真实文档和真实旧版本测检索 |
| `results/` | 已跑出的结果（CSV，逐次、逐组） |

## 评分口径

- 只对任务、工单、输出合同明确要求的项计分；没人要求、但细心的人会做的事另记为“额外项”，不进总分。
- 引用了另一份同样正确的来源、把一条工单拆成几条记录，都算对。
- 对照运行时，每次都关在系统沙盒里：读不到标准答案，也读不到别的运行的输出。早先没有隔离的一批结果已作废，没有使用。

## 自己跑一遍

```sh
python3 benchmark/make_repair_case2.py /tmp/case2 --gold /tmp/gold2.json
# 让 Agent 按 /tmp/case2/task.md 完成任务，结果写到 /tmp/out2
python3 benchmark/score.py /tmp/gold2.json /tmp/out2 --input /tmp/case2
python3 benchmark/ablation_qa.py 40 7                          # 几秒
python3 benchmark/ablation_real.py <任意 git 仓库>               # 仓库里要有改过几次的 .md 文档
```
