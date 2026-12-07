#!/usr/bin/env bash
# 模拟演示第四轮（不是真实使用）：结果在机器之间拷来拷去，机器会没。
#  - 模拟队友B 把现有结果放进网盘（共享文件夹），供不跑实验的人写论文用；
#  - 模拟队友C 在集群上试了一个没提交的改动（消息有代价 message_cost=0.05），跑实验，结果放网盘；
#    然后集群租期到了，C 的整个工作目录被清空（只剩 C 之前同步到网盘的快照）；
#  - 成员A 合并 C 的分支，把上一轮"合并后接不上"的旧名字改掉；再只凭网盘里那份结果的出生证明，复现 C 的实验；
#  - 新成员 模拟队友D（笔记本，只写论文）从网盘拷了 B 的结果；
#  - 之后 B 把种子数从 1 加到 3 重跑，覆盖了同一个结果文件 —— D 手里那份就过期了。
set -euo pipefail
D="$1"; CL=~/Desktop/bohrium_challenges/eff4/team-ledger/bin/collab.mjs; PY=~/Desktop/MindGrid/.venv/bin/python
SHARED="$D/shared-folder"; NET="$SHARED/results"; mkdir -p "$NET"
EXP=(--variant base --layouts fixed --configs-per-layout 4)

# ---------------- B：把现有结果连同出生证明放进网盘 ----------------
cd "$D/B-server"
cp results/s2_B.csv results/s2_B.csv.provenance.json "$NET/"

# ---------------- C（集群）：没提交的改动 + 跑实验 + 结果放网盘 + 同步；然后机器没了 ----------------
cd "$D/C-cluster"
perl -pi -e 's/message_cost: float = 0\.0,/message_cost: float = 0.05,/' mindgrid/tasks/s2_delivery.py
PYTHONPATH=. node $CL run -- $PY scripts/s2_experiment.py "${EXP[@]}" --seeds 2 --csv results/s2_C_cost.csv >/dev/null 2>&1
cp results/s2_C_cost.csv results/s2_C_cost.csv.provenance.json "$NET/"
node $CL sync --folder "$SHARED" >/dev/null
cd "$D" && rm -rf "$D/C-cluster"   # 租期到期，目录被清空

# ---------------- A：合并 C 的分支并改掉旧名字；凭出生证明复现 C 的实验 ----------------
cd "$D/A-mac"
git fetch -q --all
git merge -q --no-edit origin/s3-gpt
perl -pi -e 's/\bsource_snapshot\b/code_snapshot/g' scripts/s2_quick_check.py
perl -pi -e 's/\{tab:robust\}/{tab:robustness}/g' paper/main_en.tex
git commit -qam "use the new names from s3-gpt (code_snapshot, tab:robustness)"
git push -q origin s3-corridor
node $CL reproduce "$NET/s2_C_cost.csv.provenance.json" --quiet > "$D/repro_with_patch.txt" || true
node $CL reproduce "$NET/s2_C_cost.csv.provenance.json" --quiet --no-patch > "$D/repro_without_patch.txt" || true

# ---------------- D（笔记本，只写论文）加入；从网盘拷 B 的结果 ----------------
cd "$D"
git clone -q -b s3-corridor remote.git D-laptop
cd D-laptop
git config user.name "模拟队友D" && git config user.email "d@demo.invalid"
node $CL init --as 模拟队友D --host 笔记本 --results results >/dev/null
node $CL claim "写 S2 结果段落" --files "paper/main_en.tex,paper/main_zh.tex" >/dev/null
mkdir -p results && cp "$NET/s2_B.csv" "$NET/s2_B.csv.provenance.json" results/

# ---------------- B：拉取；种子数 1 → 3，重跑到同一个文件 ----------------
cd "$D/B-server"
git pull -q --no-rebase --no-edit origin s3-corridor
PYTHONPATH=. node $CL run -- $PY scripts/s2_experiment.py "${EXP[@]}" --seeds 3 --csv results/s2_B.csv >/dev/null 2>&1

# ---------------- 交换快照（C 已经不在了，只剩它留在网盘的最后一份快照） ----------------
for m in A-mac B-server D-laptop; do (cd "$D/$m" && git fetch -q --all && node $CL sync --folder "$SHARED" >/dev/null); done
for m in A-mac B-server D-laptop; do (cd "$D/$m" && node $CL sync --folder "$SHARED" >/dev/null); done
echo "round 4 ready"
