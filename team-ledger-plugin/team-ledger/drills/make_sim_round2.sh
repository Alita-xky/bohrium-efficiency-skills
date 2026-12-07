#!/usr/bin/env bash
# 模拟演示第二轮（不是真实使用）：按看板建议处理问题；第三位模拟队友C 加入；用共享文件夹交换快照。
set -euo pipefail
D="$1"; CL=~/Desktop/bohrium_challenges/eff4/team-ledger/bin/collab.mjs; PY=~/Desktop/MindGrid/.venv/bin/python
EXP=(--variant base --seeds 1 --layouts fixed --configs-per-layout 4)
SHARED="$D/shared-folder"; mkdir -p "$SHARED"

# ---------------- 模拟队友B：给新参数加默认值，旧调用不再坏；提交之前没提交的改动；用干净代码重跑 ----------------
cd "$D/B-server"
python3 - <<'PYX'
p='scripts/s2_experiment.py'; s=open(p).read()
s=s.replace("seed: int, max_steps: int, budget: int) -> dict:\n    max_steps = min(max_steps, budget)","seed: int, max_steps: int, budget: int | None = None) -> dict:\n    if budget is not None:\n        max_steps = min(max_steps, budget)")
open(p,'w').write(s)
PYX
git commit -qam "run_episode: budget is optional, old callers keep working; keep unwrapped env for logging" && git push -q origin s3-corridor
rm -f results/s2_B.csv results/s2_B.csv.provenance.json
PYTHONPATH=. node $CL run -- $PY scripts/s2_experiment.py "${EXP[@]}" --csv results/s2_B.csv >/dev/null 2>&1 || true
node $CL claim --done "$(python3 -c "import json;print([c['id'] for c in json.load(open('.collab/claims/模拟队友B.json')) if c['status']=='active'][0])")" >/dev/null

# ---------------- 成员A（演示）：撤回自己对 run_episode 的改动（交给 B）；拉取合并；同步中文表；推送；删掉重复的那份结果 ----------------
cd "$D/A-mac"
git checkout -- scripts/s2_experiment.py
git pull -q --no-rebase --no-edit origin s3-corridor
python3 - <<'PYX'
p='scripts/s2_quick_check.py'; s=open(p).read()
s=s.replace('return run_episode(env, policy, "fixed", DEFAULT_LAYOUT, None, 0, 100)','return run_episode(env, policy, "fixed", DEFAULT_LAYOUT, None, 0, 100, budget=100)')
open(p,'w').write(s)
PYX
sed -i '' 's/ \& 97.5 \& 95.0 \& 100.0 \& 87.5/ \& 97.4 \& 95.0 \& 100.0 \& 87.5/' paper/tables/results_zh.tex
git commit -qam "quick check passes the new budget; zh table in sync with en" && git push -q origin s3-corridor
rm -f results/s2_A.csv results/s2_A.csv.provenance.json .collab/runs/*-成员A-*.json .collab/runs/*-成员A-*.patch
node $CL claim --done "$(python3 -c "import json;print([c['id'] for c in json.load(open('.collab/claims/成员A.json')) if c['status']=='active'][0])")" >/dev/null
# A 本机的实验数据（旧版布局文件，不进 git）
mkdir -p data && printf '{"version": 1, "layouts": 20}\n' > data/s3_layouts.json && echo "data/" >> .git/info/exclude

# ---------------- 模拟队友C（GPU 集群）加入：认领 S3 的事；本机数据是新版 ----------------
cd "$D"
git clone -q -b s3-corridor remote.git C-cluster
cd C-cluster
git config user.name "模拟队友C" && git config user.email "c@demo.invalid"
node $CL init --as 模拟队友C --host GPU集群 --results results >/dev/null
node $CL claim "补跑 S3+ 的 GPT 条件" --files "scripts/s3_*.py,experiments/gpt_runs.md" >/dev/null
mkdir -p data && printf '{"version": 2, "layouts": 24, "note": "4 more corridor layouts"}\n' > data/s3_layouts.json && echo "data/" >> .git/info/exclude

# ---------------- 三人通过共享文件夹交换快照（例如网盘同步目录） ----------------
for m in A-mac B-server C-cluster; do (cd "$D/$m" && node $CL sync --folder "$SHARED" >/dev/null); done
for m in A-mac B-server C-cluster; do (cd "$D/$m" && node $CL sync --folder "$SHARED" >/dev/null); done
echo "round 2 ready"
