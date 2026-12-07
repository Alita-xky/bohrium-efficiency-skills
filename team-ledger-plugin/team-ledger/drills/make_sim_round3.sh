#!/usr/bin/env bash
# 模拟演示第三轮（不是真实使用）：
#  - 模拟队友C 在自己的分支 s3-gpt 上顺手重构：函数 source_snapshot 改名 code_snapshot，表格标签 tab:robust 改名 tab:robustness，
#    并把自己分支里所有用到旧名字的地方都改好了；
#  - 成员A 同时在 s3-corridor 上写新东西，仍然用旧名字（快速检查脚本导入 source_snapshot；讨论里引用 Table~\ref{tab:robust}）；
#    两边各自都能运行、编译，git 合并也不会报冲突，但合并后会断；
#  - 成员A 按上一轮看板的建议，把本机数据换成 C 的 v2；
#  - 模拟队友B 拉取，跟上团队最新版；另外 B 认领了一件事之后一直没动（认领时间在模拟里改成 10 天前）。
set -euo pipefail
D="$1"; CL=~/Desktop/bohrium_challenges/eff4/team-ledger/bin/collab.mjs
SHARED="$D/shared-folder"

# ---------------- 模拟队友C（GPU 集群）：新分支上改名，自己分支里的调用和引用都改好 ----------------
cd "$D/C-cluster"
git checkout -q -b s3-gpt
perl -pi -e 's/\bsource_snapshot\b/code_snapshot/g' scripts/comparison_protocol.py scripts/s2_second_order_diagnostic.py scripts/s2_second_order_study.py
perl -pi -e 's/\{tab:robust\}/{tab:robustness}/g' paper/main_en.tex paper/main_zh.tex
git commit -qam "rename source_snapshot -> code_snapshot (it records data too); clearer label tab:robustness"
git push -q -u origin s3-gpt

# ---------------- 成员A（演示）：在 s3-corridor 上写新内容，还用旧名字；数据换成 C 的 v2 ----------------
cd "$D/A-mac"
python3 - <<'PYX'
p='scripts/s2_quick_check.py'; s=open(p).read()
s=s.replace('from mindgrid import make\n','from mindgrid import make\nfrom comparison_protocol import source_snapshot\n')
s=s.rstrip('\n')+'\n\n\ndef record():\n    """Which code the quick check ran on."""\n    return {"source": source_snapshot(), "result": check()}\n'
open(p,'w').write(s)
p='paper/main_en.tex'; L=open(p).read().split('\n')
i=next(k for k,l in enumerate(L) if l.startswith(r'\section{Discussion}'))
L.insert(i+2, r'The answers barely move when the key sentence is reworded (Table~\ref{tab:robust}), so the gaps are not an artefact of one phrasing.' + '\n')
open(p,'w').write('\n'.join(L))
PYX
git add scripts/s2_quick_check.py paper/main_en.tex
git commit -qm "quick check records the code version; discussion cites the robustness table"
git push -q origin s3-corridor
cp "$D/C-cluster/data/s3_layouts.json" data/s3_layouts.json

# ---------------- 模拟队友B：拉取；一个认领了 10 天没动的任务 ----------------
cd "$D/B-server"
git pull -q --no-rebase --no-edit origin s3-corridor
node $CL claim "整理 S2 附录表格" --files "paper/tables/robust_*.tex" >/dev/null
python3 - <<'PYX'
import json, datetime
p='.collab/claims/模拟队友B.json'; L=json.load(open(p))
c=[c for c in L if c['goal']=='整理 S2 附录表格'][-1]
c['since']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=10)).isoformat().replace('+00:00','Z')
json.dump(L,open(p,'w'),ensure_ascii=False,indent=1)
PYX

# ---------------- 三人经共享文件夹交换快照，各自先 fetch ----------------
for m in A-mac B-server C-cluster; do (cd "$D/$m" && git fetch -q --all && node $CL sync --folder "$SHARED" >/dev/null); done
for m in A-mac B-server C-cluster; do (cd "$D/$m" && node $CL sync --folder "$SHARED" >/dev/null); done
echo "round 3 ready"
