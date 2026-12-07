#!/usr/bin/env bash
# Build a small two-person, two-machine scenario with the usual collaboration troubles.
# Usage: bash sample/make_scenario.sh <empty work dir>
set -euo pipefail
W="$1"; CL="$(cd "$(dirname "$0")/.." && pwd)/bin/collab.mjs"
mkdir -p "$W" && cd "$W"
git init -q --bare --initial-branch=main remote.git
git clone -q remote.git seed && cd seed
git config user.name "Seed"; git config user.email "seed@example.org"
mkdir -p src paper results
cat > src/sim.py <<'PY'
import json, sys, random

def run_episode(seed, horizon):
    random.seed(seed)
    return sum(random.random() for _ in range(horizon)) / horizon

def evaluate(n_seeds, horizon=20):
    return [run_episode(s, horizon) for s in range(n_seeds)]

if __name__ == "__main__":
    out = sys.argv[sys.argv.index("--out") + 1]
    n = int(sys.argv[sys.argv.index("--seeds") + 1])
    import os; os.makedirs(out, exist_ok=True)
    scores = evaluate(n)
    json.dump({"mean": sum(scores) / len(scores), "n": n}, open(os.path.join(out, "score.json"), "w"))
PY
cat > paper/results.tex <<'TEX'
\begin{tabular}{lrr}
Method & Score & Seeds \\
Baseline & 49.2 & 10 \\
Ours & 61.5 & 10 \\
\end{tabular}
TEX
cat > paper/results_en.tex <<'TEX'
\begin{tabular}{lr}
Method & Accuracy (\%) \\
Baseline & 49.2 \\
Ours & 61.5 \\
\end{tabular}
TEX
cat > paper/results_zh.tex <<'TEX'
\begin{tabular}{lr}
方法 & 准确率（\%） \\
基线 & 49.2 \\
本文方法 & 61.5 \\
\end{tabular}
TEX
printf 'data/\n' > .gitignore
cat > paper/method.tex <<'TEX'
\section{Method}
Our agent plans with a horizon of 20 steps and is evaluated over 10 seeds.
TEX
git add -A && git commit -qm "initial project" && git push -q origin HEAD:main
cd .. && git clone -q remote.git machine1-jia && git clone -q remote.git machine2-yi
for d in machine1-jia machine2-yi; do (cd $d && git config user.email "$d@example.org"); done
(cd machine1-jia && git config user.name "Jia")
(cd machine2-yi && git config user.name "Yi")
# --- Yi (machine 2): updates the results table, changes the evaluate() signature, pushes
cd machine2-yi
node "$CL" init --results results --host machine2 >/dev/null
node "$CL" claim "rerun seeds and update results table" --files "paper/results.tex,results/*" >/dev/null
sed -i.bak 's/Ours \& 61.5 \& 10/Ours \& 63.0 \& 20/; s/Baseline \& 49.2 \& 10/Baseline \& 49.2 \& 20/' paper/results.tex && rm paper/results.tex.bak
sed -i.bak 's/Ours \& 61.5/Ours \& 63.0/' paper/results_en.tex && rm paper/results_en.tex.bak   # Chinese version not updated
sed -i.bak 's/def evaluate(n_seeds, horizon=20):/def evaluate(n_seeds, horizon, discount):/; s/return \[run_episode(s, horizon) for s in range(n_seeds)\]/return [run_episode(s, horizon) * discount for s in range(n_seeds)]/; s/scores = evaluate(n)/scores = evaluate(n, 20, 0.99)/' src/sim.py && rm src/sim.py.bak
git commit -qam "evaluate takes horizon and discount; results with 20 seeds" && git push -q origin HEAD:main
node "$CL" run -- python3 src/sim.py --seeds 20 --out results/yi_seed20 >/dev/null 2>&1
mkdir -p data && printf 'id,label\n1,a\n2,b\n3,c\n' > data/eval.csv && printf 'v2\n' > data/VERSION   # Yi's data (not in git)
cat > src/plots.py <<'PY'
def plot_scores(scores, path):
    import json; json.dump(scores, open(path, "w"))
PY
# Yi keeps editing run_episode without committing
sed -i.bak 's/    random.seed(seed)/    random.seed(seed + 1)  # yi: shift seeds/' src/sim.py && rm src/sim.py.bak
node "$CL" snapshot >/dev/null
cd ..
# --- Jia (machine 1): never pulled; claims a similar task; edits run_episode too; calls evaluate the old way
cd machine1-jia
node "$CL" init --results results --host machine1 >/dev/null
node "$CL" claim "rerun with more seeds and refresh the results table" --files "paper/results.tex" >/dev/null
sed -i.bak 's/    random.seed(seed)/    random.seed(seed * 7)  # jia: decorrelate seeds/' src/sim.py && rm src/sim.py.bak
cat > src/ablation.py <<'PY'
from sim import evaluate
print(evaluate(5))
PY
mkdir -p data && printf 'id,label\n1,a\n2,b\n' > data/eval.csv && printf 'v1\n' > data/VERSION   # Jia's older data (not in git)
cat > src/figures.py <<'PY'
def plot_scores(values, out_file):
    open(out_file, "w").write(str(values))
PY
node "$CL" run -- python3 src/sim.py --seeds 20 --out results/jia_seed20 >/dev/null 2>&1
git -c core.hooksPath=/dev/null add src/ablation.py && git commit -qm "ablation script" && true
node "$CL" snapshot >/dev/null
cd ..
# --- exchange snapshots through a shared folder (the two machines share no server)
mkdir -p shared
(cd machine2-yi && node "$CL" sync --folder ../shared >/dev/null)
(cd machine1-jia && node "$CL" sync --folder ../shared >/dev/null)
(cd machine2-yi && node "$CL" sync --folder ../shared >/dev/null)
echo "scenario ready in $W"
