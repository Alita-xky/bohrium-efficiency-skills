#!/usr/bin/env bash
# 模拟队友演示（不是真实使用）：用 MindGrid 的独立克隆，一个"模拟队友B"和"成员A（演示）"
# 在两台"机器"上做一周里常见的事，通过互发快照文件协作。真实仓库 ~/Desktop/MindGrid 不被改动。
set -euo pipefail
D="$1"; CL=~/Desktop/bohrium_challenges/eff4/team-ledger/bin/collab.mjs; PY=~/Desktop/MindGrid/.venv/bin/python
rm -rf "${D:?}"; mkdir -p "$D"; cd "$D"
git clone -q --bare ~/Desktop/MindGrid remote.git
git clone -q -b s3-corridor remote.git A-mac
git clone -q -b s3-corridor remote.git B-server
(cd A-mac && git config user.name "成员A（演示）" && git config user.email "a@demo.invalid" && node $CL init --as 成员A --host Mac --results results >/dev/null)
(cd B-server && git config user.name "模拟队友B" && git config user.email "b@demo.invalid" && node $CL init --as 模拟队友B --host 实验室服务器 --results results >/dev/null)
EXP=(--variant base --seeds 1 --layouts fixed --configs-per-layout 4)

# ---------------- 模拟队友B（实验室服务器） ----------------
cd "$D/B-server"
node $CL claim "补跑 S2 基线，并把结果表统一成一位小数" --files "scripts/s2_experiment.py,paper/tables/results_*.tex" >/dev/null
# 1) run_episode 加一个必填参数 budget，并改好本文件里的调用，提交推送
python3 - <<'PYX'
p='scripts/s2_experiment.py'; s=open(p).read()
s=s.replace("def run_episode(env, policy: str, layout_id, layout, config, seed: int, max_steps: int) -> dict:","def run_episode(env, policy: str, layout_id, layout, config, seed: int, max_steps: int, budget: int) -> dict:\n    max_steps = min(max_steps, budget)")
s=s.replace("rows.append(run_episode(env, policy, layout_id, layout, config, seed,","rows.append(run_episode(env, policy, layout_id, layout, config, seed, args.max_steps,")
open(p,'w').write(s)
PYX
git commit -qam "s2: run_episode takes an explicit step budget" && git push -q origin s3-corridor
# 2) 重跑后更新结果表（中英两版一起改），提交推送
sed -i '' 's/^Claude Opus \& not told \& 50.0 \& 0.0 \& 100.0 \& 97.5/Claude Opus \& not told \& 50.0 \& 0.0 \& 100.0 \& 96.7/' paper/tables/results_en.tex
sed -i '' 's/97\.5 \& 49\.2 \& 0\.0 \& 98\.3/96.7 \& 49.2 \& 0.0 \& 98.3/' paper/tables/results_zh.tex
git commit -qam "S2 check accuracy after rerun (en + zh)" && git push -q origin s3-corridor
# 3) 跑一次 S2（之后又在 run_episode 里改了一处，没提交）
PYTHONPATH=. node $CL run -- $PY scripts/s2_experiment.py "${EXP[@]}" --csv results/s2_B.csv >/dev/null 2>&1 || true
sed -i '' 's/    u = env.unwrapped/    u = env.unwrapped  # B: keep the unwrapped env for logging/' scripts/s2_experiment.py
node $CL snapshot >/dev/null

# ---------------- 成员A（Mac，演示） ----------------
cd "$D/A-mac"
node $CL claim "S2 结果表改成一位小数，同步中文版" --files "paper/tables/results_en.tex,paper/tables/results_zh.tex" >/dev/null
# 没拉取；新写一个快速检查脚本，按旧参数调用 run_episode；只改英文结果表；提交但没推送
cat > scripts/s2_quick_check.py <<'PYX'
"""Quick sanity check of S2 policies on the fixed layout."""
from s2_experiment import run_episode, DEFAULT_LAYOUT
from mindgrid import make

def check(policy="s2_belief"):
    env = make("s2", max_steps=100)
    return run_episode(env, policy, "fixed", DEFAULT_LAYOUT, None, 0, 100)
PYX
sed -i '' 's/ \& what B does \& 97.5 \& 95.0/ \& what B does \& 97.4 \& 95.0/' paper/tables/results_en.tex
git add scripts/s2_quick_check.py paper/tables/results_en.tex && git commit -qm "quick S2 check; table to one decimal (en)"
# 在 run_episode 里也改了一处（没提交），然后把同一组实验又跑了一遍
sed -i '' 's/    obs, _ = env.reset(seed=seed, options={"config": config, "layout": layout})/    obs, _ = env.reset(seed=seed, options={"config": config, "layout": layout})  # A: fixed reset options/' scripts/s2_experiment.py
PYTHONPATH=. node $CL run -- $PY scripts/s2_experiment.py "${EXP[@]}" --csv results/s2_A.csv >/dev/null 2>&1 || true
node $CL snapshot >/dev/null

# ---------------- 不经过任何共享服务器：互发快照文件 ----------------
cp "$D/B-server/.collab/snapshots/"*@*.json "$D/to_A.json"
cp "$D/A-mac/.collab/snapshots/"*@*.json "$D/to_B.json"
(cd "$D/A-mac" && node $CL import "$D/to_A.json" >/dev/null)
(cd "$D/B-server" && node $CL import "$D/to_B.json" >/dev/null)
echo "demo ready: $D"
