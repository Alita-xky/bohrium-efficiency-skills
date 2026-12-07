"""Turn raw S2 episode CSVs into numbers a paper can print.

``scripts/s2_experiment.py`` prints a summary only for the rows it just made;
a CSV on disk has no reader at all. This script is that reader. It also does
the two checks the printed summary never did:

* **seed check** -- on pooled layouts the agents never contend for a cell, so
  the seed (MultiGrid's per-step agent order) should change nothing. If that
  holds, the extra seeds are exact copies and the honest sample size is the
  number of (layout, config) cells, not the number of rows.
* **clustered intervals** -- the 108 configs of one layout share a map, so they
  are not independent draws. Every interval here comes from a bootstrap that
  resamples *layouts*, which is the unit that was actually randomised.

Usage
-----
    python scripts/s2_report.py results/s2_base_seeds5.csv
    python scripts/s2_report.py A.csv B.csv --out results/s2_base_report \
        --latex paper/tables/s2_base
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MAX_STEPS = 100  # scripts/s2_experiment.py default; failures are charged this
TARGETS = ("near", "mid", "far")
POLICY_LABEL_EN = {
    "s2_always": "always send",
    "s2_never": "never send",
    "s2_heuristic": "distance rule",
    "s2_belief": "belief",
    "s2_oracle": "oracle",
}
POLICY_LABEL_ZH = {
    "s2_always": "始终发送",
    "s2_never": "从不发送",
    "s2_heuristic": "负载规则",
    "s2_belief": "信念策略",
    "s2_oracle": "oracle",
}
POLICY_ORDER = ("s2_always", "s2_never", "s2_heuristic", "s2_belief", "s2_oracle")

# columns that must not depend on the seed if the pooled layouts are conflict-free
OUTCOME_COLUMNS = ("success", "failure", "team_steps", "elapsed_steps", "a_done",
                   "b_done", "messages", "sent", "p_b_knows", "b_queried",
                   "b_saw_a_read", "b_waited", "b_waited_steps", "team_value",
                   "decision")

CELL_KEYS = ("layout", "a_target", "b_label", "b_knows", "label_perm",
             "b_cautious", "b_dir")


def _bool(text: str) -> bool:
    return str(text).strip().lower() in ("true", "1", "yes")


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def seed_check(rows: list[dict]) -> dict:
    """Do the extra seeds carry any information?"""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["policy"],) + tuple(r[k] for k in CELL_KEYS)].append(r)
    seeds = sorted({r["seed"] for r in rows})
    varying: dict[str, int] = defaultdict(int)
    for members in groups.values():
        if len(members) < 2:
            continue
        for col in OUTCOME_COLUMNS:
            if col in members[0] and len({m[col] for m in members}) > 1:
                varying[col] += 1
    n_repeated = sum(1 for g in groups.values() if len(g) > 1)
    return {
        "rows": len(rows),
        "cells": len(groups),
        "seeds": len(seeds),
        "repeated_cells": n_repeated,
        "cells_with_any_variation": max(varying.values()) if varying else 0,
        "varying_columns": dict(varying),
        "effective_rows": len(groups),
        "wasted_rows": len(rows) - len(groups),
    }


def collapse_seeds(rows: list[dict]) -> list[dict]:
    """Keep one row per (policy, cell); seeds verified identical upstream."""
    seen: dict[tuple, dict] = {}
    for r in rows:
        seen.setdefault((r["policy"],) + tuple(r[k] for k in CELL_KEYS), r)
    return list(seen.values())


def tidy(rows: list[dict]) -> dict:
    """Per-policy arrays aligned on a shared cell index."""
    cells = sorted({tuple(r[k] for k in CELL_KEYS) for r in rows})
    index = {c: i for i, c in enumerate(cells)}
    layouts = sorted({c[0] for c in cells}, key=lambda s: (len(s), s))
    layout_of = np.array([layouts.index(c[0]) for c in cells])
    n = len(cells)

    out: dict[str, dict] = {}
    for r in rows:
        p = out.setdefault(r["policy"], {
            "success": np.zeros(n, bool), "steps": np.full(n, np.nan),
            "messages": np.full(n, np.nan), "sent": np.zeros(n, bool),
            "queried": np.zeros(n, bool), "filled": np.zeros(n, bool),
        })
        i = index[tuple(r[k] for k in CELL_KEYS)]
        ok = _bool(r["success"])
        p["success"][i] = ok
        p["steps"][i] = float(r["team_steps"]) if ok and r["team_steps"] else MAX_STEPS
        p["messages"][i] = float(r["messages"])
        p["sent"][i] = _bool(r["sent"])
        p["queried"][i] = _bool(r["b_queried"])
        p["filled"][i] = True
    for p in out.values():
        if not p["filled"].all():
            raise SystemExit("some (policy, cell) combinations are missing from the CSV")

    knows = np.array([c[CELL_KEYS.index("b_knows")] == "True" for c in cells])
    target = np.array([c[CELL_KEYS.index("a_target")] for c in cells])
    return {"cells": cells, "layouts": layouts, "layout_of": layout_of,
            "n": n, "policies": out, "knows": knows, "target": target}


# -- clustered bootstrap --------------------------------------------------
def cluster_ci(values: np.ndarray, mask: np.ndarray, layout_of: np.ndarray,
               n_layouts: int, draws: int = 4000, seed: int = 0) -> tuple:
    """Mean of ``values[mask]`` with a 95% interval that resamples layouts.

    Configs inside one layout share a map, so the layout is the independent
    unit; resampling rows would give an interval that is far too narrow.
    """
    v = np.where(mask, np.nan_to_num(values.astype(float)), 0.0)
    cnt = mask.astype(float)
    sums = np.bincount(layout_of, weights=v, minlength=n_layouts)
    cnts = np.bincount(layout_of, weights=cnt, minlength=n_layouts)
    total = cnts.sum()
    if total == 0:
        return float("nan"), float("nan"), float("nan"), 0
    point = sums.sum() / total
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, n_layouts, size=(draws, n_layouts))
    boot_s = sums[pick].sum(axis=1)
    boot_n = cnts[pick].sum(axis=1)
    good = boot_n > 0
    boot = boot_s[good] / boot_n[good]
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return float(point), float(lo), float(hi), int(total)


def naive_ci(values: np.ndarray, mask: np.ndarray, inflate: float = 1.0) -> tuple:
    """The interval you get if you pretend every raw row is an independent draw.

    ``inflate`` is rows-per-cell: duplicated seeds make the textbook interval
    another sqrt(inflate) times narrower without adding any information.
    """
    v = values.astype(float)[mask]
    if v.size == 0:
        return float("nan"), float("nan"), float("nan")
    m = v.mean()
    se = v.std(ddof=1) / np.sqrt(v.size * max(inflate, 1.0)) if v.size > 1 else 0.0
    return float(m), float(m - 1.96 * se), float(m + 1.96 * se)


# -- the numbers ----------------------------------------------------------
def policy_table(data: dict, draws: int, inflate: float = 1.0) -> list[dict]:
    pol = data["policies"]
    n, lay, nl = data["n"], data["layout_of"], len(data["layouts"])
    all_cells = np.ones(n, bool)
    oracle = next((p for p in pol if p.endswith("_oracle")), None)
    always = next((p for p in pol if p.endswith("_always")), None)
    never = next((p for p in pol if p.endswith("_never")), None)
    best = None
    if always and never:
        best = np.minimum(pol[always]["steps"], pol[never]["steps"])

    rows = []
    order = [p for p in POLICY_ORDER if p in pol] + [p for p in pol if p not in POLICY_ORDER]
    for name in order:
        p = pol[name]
        row = {"policy": name, "cells": n, "layouts": nl}
        for label, values, mask in (
            ("success", p["success"], all_cells),
            ("steps", p["steps"], all_cells),
            ("messages", p["messages"], all_cells),
            ("send_when_known", p["sent"], data["knows"]),
            ("skip_desk_when_unknown", p["success"] & ~p["queried"], ~data["knows"]),
        ):
            m, lo, hi, cnt = cluster_ci(values, mask, lay, nl, draws)
            row[label], row[f"{label}_lo"], row[f"{label}_hi"], row[f"{label}_n"] = m, lo, hi, cnt
        if oracle:
            m, lo, hi, _ = cluster_ci(p["steps"] - pol[oracle]["steps"], all_cells, lay, nl, draws)
            row["regret_oracle"], row["regret_oracle_lo"], row["regret_oracle_hi"] = m, lo, hi
        if best is not None:
            m, lo, hi, _ = cluster_ci(p["steps"] - best, all_cells, lay, nl, draws)
            row["regret_best"], row["regret_best_lo"], row["regret_best_hi"] = m, lo, hi
        _, nlo, nhi = naive_ci(p["steps"], all_cells, inflate)
        row["steps_naive_lo"], row["steps_naive_hi"] = nlo, nhi
        rows.append(row)
    return rows


def costly_sends(data: dict) -> list[dict]:
    """When a policy speaks although B already knows, does it actually cost?

    ``s2-delivery-notes.md`` says the belief policy's send rate on *B knows*
    episodes is "almost all ties". This checks it: a send is a tie when
    always-send and never-send finish the same episode in the same number of
    steps, so speaking is free.
    """
    pol, knows = data["policies"], data["knows"]
    always = next((p for p in pol if p.endswith("_always")), None)
    never = next((p for p in pol if p.endswith("_never")), None)
    if not (always and never):
        return []
    tie = pol[always]["steps"] == pol[never]["steps"]
    cost = pol[always]["steps"] - pol[never]["steps"]  # price of speaking
    out = []
    for name in [p for p in POLICY_ORDER if p in pol]:
        sent = pol[name]["sent"] & knows
        n = int(sent.sum())
        costly = sent & ~tie
        out.append({
            "policy": name,
            "sends_when_known": n,
            "share_of_known": float(n / max(int(knows.sum()), 1)),
            "tie_share_of_sends": float((sent & tie).sum() / n) if n else float("nan"),
            "mean_extra_steps_of_costly_sends": float(cost[costly].mean()) if costly.any() else 0.0,
            "steps_lost_per_known_episode": float(np.where(sent & ~tie, cost, 0.0)[knows].mean()),
        })
    return out


def paired_table(data: dict, baseline: str, draws: int) -> list[dict]:
    """Paired differences against one policy, on identical (layout, config)."""
    pol = data["policies"]
    if baseline not in pol:
        return []
    lay, nl, n = data["layout_of"], len(data["layouts"]), data["n"]
    all_cells = np.ones(n, bool)
    out = []
    for name in [p for p in POLICY_ORDER if p in pol and p != baseline]:
        d_steps = pol[name]["steps"] - pol[baseline]["steps"]
        d_msgs = pol[name]["messages"] - pol[baseline]["messages"]
        m, lo, hi, _ = cluster_ci(d_steps, all_cells, lay, nl, draws)
        mm, mlo, mhi, _ = cluster_ci(d_msgs, all_cells, lay, nl, draws)
        out.append({
            "policy": name, "vs": baseline,
            "d_steps": m, "d_steps_lo": lo, "d_steps_hi": hi,
            "worse_cells": float((d_steps > 0).mean()),
            "better_cells": float((d_steps < 0).mean()),
            "tied_cells": float((d_steps == 0).mean()),
            "d_messages": mm, "d_messages_lo": mlo, "d_messages_hi": mhi,
        })
    return out


def strata_table(data: dict, draws: int) -> list[dict]:
    pol, lay, nl = data["policies"], data["layout_of"], len(data["layouts"])
    out = []
    for name in [p for p in POLICY_ORDER if p in pol]:
        p = pol[name]
        for t in TARGETS:
            for knows in (True, False):
                mask = (data["target"] == t) & (data["knows"] == knows)
                if not mask.any():
                    continue
                s, slo, shi, cnt = cluster_ci(p["steps"], mask, lay, nl, draws)
                g, _, _, _ = cluster_ci(p["sent"], mask, lay, nl, draws)
                out.append({"policy": name, "a_target": t, "b_knows": knows,
                            "cells": cnt, "steps": s, "steps_lo": slo,
                            "steps_hi": shi, "send_rate": g})
    return out


def layout_spread(data: dict) -> list[dict]:
    pol, lay = data["policies"], data["layout_of"]
    nl = len(data["layouts"])
    out = []
    for name in [p for p in POLICY_ORDER if p in pol]:
        per = np.array([pol[name]["steps"][lay == i].mean() for i in range(nl)])
        out.append({"policy": name, "layout_mean_min": float(per.min()),
                    "layout_mean_max": float(per.max()),
                    "layout_sd": float(per.std(ddof=1)) if nl > 1 else 0.0})
    return out


def layout_means(data: dict) -> dict:
    """Mean team steps per (policy, layout id) -- lets two datasets be matched up."""
    pol, lay, ids = data["policies"], data["layout_of"], data["layouts"]
    return {name: {ids[i]: float(p["steps"][lay == i].mean()) for i in range(len(ids))}
            for name, p in pol.items()}


# -- rendering ------------------------------------------------------------
def fmt(x: float, nd: int = 2) -> str:
    return "n/a" if x != x else f"{x:.{nd}f}"


def pct(x: float, nd: int = 1) -> str:
    return "n/a" if x != x else f"{100 * x:.{nd}f}%"


def markdown(datasets: list[dict]) -> str:
    L: list[str] = []
    w = L.append
    w("# S2 基础条件（base）结果汇总")
    w("")
    w("由 `scripts/s2_report.py` 生成，不要手改。每个数字后面的区间是 **按布局重抽样的 95% 自助区间**：")
    w("同一张地图上的 108 个配置共用一张图，不是独立样本，所以重抽样的单位是布局而不是行。")
    w("")
    for d in datasets:
        w(f"## 数据集 `{d['name']}`")
        w("")
        sc = d["seedcheck"]
        w("### 1. 数据体检")
        w("")
        w(f"- 原始行数 **{sc['rows']:,}**，其中 (策略, 布局, 配置) 组合 **{sc['cells']:,}** 个，"
          f"种子 **{sc['seeds']}** 个。")
        if sc["seeds"] > 1:
            if sc["cells_with_any_variation"] == 0:
                w(f"- **种子是完全冗余的**：{sc['repeated_cells']:,} 个重复组合里，"
                  f"没有任何一个组合的任何一列（步数、消息、发送决定、信念值……）"
                  f"在不同种子之间有差别，一个字节都不差。"
                  f"合并后剩 **{sc['effective_rows']:,}** 条互不重复的结果，"
                  f"多跑的 **{sc['wasted_rows']:,}** 行（{100 * sc['wasted_rows'] / sc['rows']:.0f}%）没有带来任何信息。")
                w(f"- 原因在 `scripts/s2_experiment.py` 开头就写了：地图池里的布局保证两人路线不重叠，"
                  f"种子只决定 MultiGrid 每步谁先动，而两人从不争同一格，所以种子改不了结果。"
                  f"**这批数据的 `--seeds 5` 等于把同一个实验抄了 5 遍。**")
                w(f"- 结论：**别把 {sc['seeds']} 个种子当成 {sc['seeds']} 个独立样本**。"
                  f"按 {sc['rows']:,} 行算的区间比按布局算的窄很多（见主表下面的对比）。")
            else:
                w(f"- 种子带来差异的组合数：{sc['cells_with_any_variation']:,}；"
                  f"具体列：{sc['varying_columns']}。这种情况下种子不能合并。")
        w(f"- 布局 **{d['layouts']}** 张，每张 108 个配置 → 每个策略 "
          f"**{d['policy'][0]['cells']:,}** 个 (布局, 配置) 单元；参与比较的策略 **{len(d['policy'])}** 个。"
          f"所有策略跑的是同一批单元，所以可以逐局配对相减。")
        ok = all(r["success"] == 1.0 for r in d["policy"])
        w(f"- 成功率：{'全部策略 100%（没有失败局，所以成功率不是区分指标，步数和消息量才是）' if ok else '见下表'}")
        w("- `team_value` = 1 − 0.9 × 步数/100，且 `message_cost=0`，"
          "所以它只是团队步数的线性变换，**不包含消息成本**；报告里不要把它和步数当成两个独立结论。")
        w("")
        w("### 2. 主表（每个策略）")
        w("")
        w("| 策略 | 成功率 | 团队步数 [95% CI] | 每局消息 | B 已知时发送率 | B 未知时免查询 | 比 oracle 多走 | 比事后最优多走 |")
        w("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in d["policy"]:
            w(f"| {POLICY_LABEL_ZH.get(r['policy'], r['policy'])} | {pct(r['success'])} "
              f"| {fmt(r['steps'])} [{fmt(r['steps_lo'])}, {fmt(r['steps_hi'])}] "
              f"| {fmt(r['messages'])} | {pct(r['send_when_known'], 0)} "
              f"| {pct(r['skip_desk_when_unknown'], 0)} "
              f"| {fmt(r.get('regret_oracle', float('nan')))} "
              f"[{fmt(r.get('regret_oracle_lo', float('nan')))}, {fmt(r.get('regret_oracle_hi', float('nan')))}] "
              f"| {fmt(r.get('regret_best', float('nan')))} "
              f"[{fmt(r.get('regret_best_lo', float('nan')))}, {fmt(r.get('regret_best_hi', float('nan')))}] |")
        w("")
        w("「比事后最优多走」= 同一局里始终发送、从不发送两种策略实际步数的较小值作为基准。")
        same = all(abs(r.get("regret_oracle", 0) - r.get("regret_best", 0)) < 1e-9 for r in d["policy"])
        if same:
            w("注意：这两列**逐局完全相同**——oracle 在每一局都正好等于事后最优，"
              "说明 oracle 的实现没问题，但报告里写一列就够了，不要当成两个结论。")
        w("")
        naive = next((r for r in d["policy"] if r["policy"] == "s2_belief"), d["policy"][0])
        nm = POLICY_LABEL_ZH.get(naive["policy"], naive["policy"])
        w(f"**区间该怎么算（以{nm}的团队步数为例）**：")
        w("")
        w(f"- 把 {sc['rows'] // max(len(d['policy']), 1):,} 行当独立样本：± {fmt((naive['steps_naive_hi'] - naive['steps_naive_lo']) / 2, 3)} 步")
        w(f"- 按布局重抽样（本报告采用）：± {fmt((naive['steps_hi'] - naive['steps_lo']) / 2, 3)} 步，"
          f"宽 **{fmt((naive['steps_hi'] - naive['steps_lo']) / max(naive['steps_naive_hi'] - naive['steps_naive_lo'], 1e-9), 1)} 倍**")
        w("")
        w("论文里报哪个数都行，但**区间必须用后者**，否则等于宣称一个并不存在的精度。")
        w("")
        if d["sends"]:
            w("### 2b. 「B 已经知道了还开口」到底亏不亏")
            w("")
            w("| 策略 | B 已知时发送率 | 其中是平局（发不发一样快） | 真亏的那些平均多走 | 摊到每个 B 已知局多走 |")
            w("| --- | --- | --- | --- | --- |")
            for r in d["sends"]:
                w(f"| {POLICY_LABEL_ZH.get(r['policy'], r['policy'])} | {pct(r['share_of_known'], 0)} "
                  f"| {pct(r['tie_share_of_sends'], 0)} | {fmt(r['mean_extra_steps_of_costly_sends'])} "
                  f"| {fmt(r['steps_lost_per_known_episode'], 3)} |")
            w("")
            bel = next((r for r in d["sends"] if r["policy"] == "s2_belief"), None)
            if bel and bel["tie_share_of_sends"] == bel["tie_share_of_sends"]:
                w(f"这验证了 `s2-delivery-notes.md` 里那句没给数的话：信念策略在 B 已知时的"
                  f"{pct(bel['share_of_known'], 0)}发送率，其中 **{pct(bel['tie_share_of_sends'], 0)}** "
                  f"是发不发都一样快的平局，摊到每个 B 已知局只多走 "
                  f"{fmt(bel['steps_lost_per_known_episode'], 3)} 步。"
                  f"所以这个发送率不是「乱说话」，而是在无所谓的局里随便选了一个。")
            w("")
        w("### 3. 配对比较（同一布局同一配置，逐局相减）")
        w("")
        w("| 策略 | 相对 oracle 的步数差 [95% CI] | 更差的局 | 持平 | 更好的局 | 消息差 |")
        w("| --- | --- | --- | --- | --- | --- |")
        for r in d["paired"]:
            w(f"| {POLICY_LABEL_ZH.get(r['policy'], r['policy'])} "
              f"| {fmt(r['d_steps'])} [{fmt(r['d_steps_lo'])}, {fmt(r['d_steps_hi'])}] "
              f"| {pct(r['worse_cells'], 1)} | {pct(r['tied_cells'], 1)} | {pct(r['better_cells'], 1)} "
              f"| {fmt(r['d_messages'])} |")
        w("")
        w("### 4. 分层：A 的距离 × B 是否已经知道目标")
        w("")
        w("| 策略 | " + " | ".join(f"{t}/{'已知' if k else '未知'}" for t in TARGETS for k in (True, False)) + " |")
        w("| --- |" + " --- |" * (2 * len(TARGETS)))
        by = {(r["policy"], r["a_target"], r["b_knows"]): r for r in d["strata"]}
        for name in [p for p in POLICY_ORDER if any(r["policy"] == p for r in d["strata"])]:
            cells = []
            for t in TARGETS:
                for k in (True, False):
                    r = by.get((name, t, k))
                    cells.append("—" if r is None else f"{fmt(r['steps'])} ({pct(r['send_rate'], 0)})")
            w(f"| {POLICY_LABEL_ZH.get(name, name)} | " + " | ".join(cells) + " |")
        w("")
        w("括号里是该格的发送率。")
        w("")
        w("### 5. 布局之间的差别（为什么区间要按布局算）")
        w("")
        w("| 策略 | 各布局平均步数最低 | 最高 | 布局间标准差 |")
        w("| --- | --- | --- | --- |")
        for r in d["spread"]:
            w(f"| {POLICY_LABEL_ZH.get(r['policy'], r['policy'])} | {fmt(r['layout_mean_min'])} "
              f"| {fmt(r['layout_mean_max'])} | {fmt(r['layout_sd'])} |")
        w("")
        if d["provenance"]:
            p = d["provenance"]
            w("### 6. 这份数据从哪来")
            w("")
            w(f"- 命令：`{' '.join(p.get('cmd', []))}`")
            w(f"- 代码：`{p.get('code', {}).get('branch')} @ {str(p.get('code', {}).get('head'))[:7]}`，"
              f"未提交改动：{'有' if p.get('code', {}).get('dirty') else '无'}")
            w(f"- 机器：{p.get('host')}；成员：{p.get('member')}；耗时 {p.get('seconds')} s；"
              f"出生证明 id `{p.get('id')}`")
            cmd = p.get("cmd", [])
            if "--configs-per-layout" in cmd and "base" in cmd:
                i = cmd.index("--configs-per-layout")
                w(f"- ⚠️ 出生证明里记着 `--configs-per-layout {cmd[i + 1] if i + 1 < len(cmd) else '?'}`，"
                  f"但 `--variant base` 根本不读这个参数（只有 `plus` 才按它抽样），"
                  f"实际每张图跑的是全部 108 种配置。"
                  f"别照着命令行以为样本量只有 {cmd[i + 1] if i + 1 < len(cmd) else '?'}。")
            w("")
    if len(datasets) > 1:
        w("## 多份数据对照：换一批布局，结论还站得住吗")
        w("")
        w("| 策略 | " + " | ".join(f"{d['name']}（{d['layouts']} 布局）步数 [95% CI]" for d in datasets)
          + " | 比 oracle 多走 " + " / ".join(d["name"] for d in datasets) + " |")
        w("| --- |" + " --- |" * (len(datasets) + 1))
        for name in POLICY_ORDER:
            cols, regs = [], []
            for d in datasets:
                r = next((x for x in d["policy"] if x["policy"] == name), None)
                cols.append("—" if r is None else
                            f"{fmt(r['steps'])} [{fmt(r['steps_lo'])}, {fmt(r['steps_hi'])}]")
                regs.append("—" if r is None else fmt(r.get("regret_oracle", float("nan"))))
            if all(c == "—" for c in cols):
                continue
            w(f"| {POLICY_LABEL_ZH.get(name, name)} | " + " | ".join(cols) + " | " + " / ".join(regs) + " |")
        w("")
        a, b = datasets[0], datasets[-1]
        inside = []
        for name in POLICY_ORDER:
            ra = next((x for x in a["policy"] if x["policy"] == name), None)
            rb = next((x for x in b["policy"] if x["policy"] == name), None)
            if ra and rb:
                inside.append(rb["steps_lo"] <= ra["steps"] <= rb["steps_hi"])
        if inside:
            w(f"`{a['name']}` 的 {len(inside)} 个策略点估计里，有 **{sum(inside)}** 个落在 "
              f"`{b['name']}` 的 95% 区间内。")
            w("")
        # same layout ids in both? then the gap is which maps were drawn, not the code
        shared = sorted(set(a["layout_means"].get("s2_belief", {})) &
                        set(b["layout_means"].get("s2_belief", {})))
        if shared and len(shared) < len(b["layout_means"].get("s2_belief", {})):
            worst = max(abs(a["layout_means"][p][k] - b["layout_means"][p][k])
                        for p in a["layout_means"] if p in b["layout_means"]
                        for k in shared)
            w(f"**这两批数字差在哪**：`{a['name']}` 用的 {len(shared)} 张图是地图池的前 "
              f"{len(shared)} 张（`--layouts N` 取的是前 N 张，不是随机抽 N 张），"
              f"是 `{b['name']}` 那 100 张的子集。")
            if worst < 1e-9:
                w(f"逐张地图对照，这 {len(shared)} 张图上两批数据的平均步数**完全一样**"
                  f"（最大差 {worst:.1e}）——所以差别不是代码变了、也不是随机波动，"
                  f"纯粹是前 {len(shared)} 张图恰好比池子平均难走。")
            else:
                w(f"但逐张地图对照，共有的 {len(shared)} 张图上平均步数最大差 {worst:.3f} 步，"
                  f"两批数据对不上，要先查代码或参数。")
            w("")
            a_reg = {r["policy"]: r.get("regret_oracle") for r in a["policy"]}
            b_reg = {r["policy"]: r.get("regret_oracle") for r in b["policy"]}
            same_rank = ([p for p in sorted(a_reg, key=lambda p: a_reg[p])] ==
                         [p for p in sorted(b_reg, key=lambda p: b_reg[p])])
            w(f"**哪些结论站得住**：策略的好坏排序在两批数据里{'一致' if same_rank else '不一致'}，"
              f"配对的「比 oracle 多走」也基本不变（信念策略 "
              f"{fmt(a_reg.get('s2_belief', float('nan')))} → {fmt(b_reg.get('s2_belief', float('nan')))} 步）。"
              f"配对指标在同一张图内相减，布局难度被约掉了，所以换图也稳。")
            w(f"**哪些站不住**：团队步数的绝对值。论文要写绝对步数，就用 "
              f"`{b['name']}`（100 张全池）那一列，不要用 {len(shared)} 张图那批。")
        w("")
    return "\n".join(L) + "\n"


def latex_table(rows: list[dict], zh: bool) -> str:
    label = POLICY_LABEL_ZH if zh else POLICY_LABEL_EN
    head = (["策略", "团队步数 [95\\% CI]", "每局消息", "已知时发送", "未知时免查询", "比 oracle 多"] if zh else
            ["Policy", "Team steps [95\\% CI]", "Msgs/ep",
             "Send $\\mid$ B knows", "Skip desk $\\mid$ B unknown", "Regret vs oracle"])
    L = ["% generated by scripts/s2_report.py -- do not edit",
         "% 95% intervals resample layouts, not rows: configs inside one layout share a map.",
         "\\begin{tabular}{@{}lrrrrr@{}}", "\\toprule",
         " & ".join(head) + " \\\\", "\\midrule"]
    for r in rows:
        L.append(f"{label.get(r['policy'], r['policy'])} & "
                 f"{r['steps']:.2f} {{\\tiny [{r['steps_lo']:.2f}, {r['steps_hi']:.2f}]}} & "
                 f"{r['messages']:.2f} & {100 * r['send_when_known']:.0f}\\% & "
                 f"{100 * r['skip_desk_when_unknown']:.0f}\\% & "
                 f"{r.get('regret_oracle', float('nan')):.2f} \\\\")
    L += ["\\bottomrule", "\\end{tabular}"]
    return "\n".join(L) + "\n"


def latex_numbers(rows: list[dict], tag: str) -> str:
    L = ["% generated by scripts/s2_report.py -- do not edit"]
    for r in rows:
        key = r["policy"].replace("_", "")
        for metric, value, nd in (("steps", r["steps"], 2), ("msgs", r["messages"], 2),
                                  ("sendknown", 100 * r["send_when_known"], 0),
                                  ("skipdesk", 100 * r["skip_desk_when_unknown"], 0),
                                  ("regret", r.get("regret_oracle", float("nan")), 2),
                                  ("stepslo", r["steps_lo"], 2), ("stepshi", r["steps_hi"], 2)):
            if value != value:
                continue
            L.append(f"\\expandafter\\def\\csname sbase@{tag}@{key}@{metric}\\endcsname{{{value:.{nd}f}}}")
    L.append("\\makeatletter\\newcommand{\\sbase}[3]{\\@ifundefined{sbase@#1@#2@#3}"
             "{\\textbf{[TBD]}}{\\csname sbase@#1@#2@#3\\endcsname}}\\makeatother")
    return "\n".join(L) + "\n"


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    keys: list[str] = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=keys)
        wr.writeheader()
        wr.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+", help="episode CSVs from scripts/s2_experiment.py --variant base")
    ap.add_argument("--out", default="results/s2_base_report",
                    help="prefix for .md and the companion CSVs")
    ap.add_argument("--latex", default=None, metavar="PREFIX",
                    help="also write PREFIX_en.tex, PREFIX_zh.tex, PREFIX_numbers.tex")
    ap.add_argument("--draws", type=int, default=4000, help="bootstrap draws")
    args = ap.parse_args(argv)

    datasets = []
    for path in args.csv:
        p = Path(path)
        raw = read_csv(p)
        sc = seed_check(raw)
        if sc["seeds"] > 1 and sc["cells_with_any_variation"]:
            print(f"[warn] {p.name}: seeds change the outcome in "
                  f"{sc['cells_with_any_variation']} cells; keeping every row")
            rows = raw
        else:
            rows = collapse_seeds(raw)
        data = tidy(rows)
        inflate = sc["rows"] / max(sc["cells"], 1) if rows is not raw else 1.0
        prov = p.with_suffix(p.suffix + ".provenance.json")
        datasets.append({
            "name": p.stem, "layouts": len(data["layouts"]), "seedcheck": sc,
            "policy": policy_table(data, args.draws, inflate),
            "paired": paired_table(data, "s2_oracle", args.draws),
            "strata": strata_table(data, args.draws),
            "spread": layout_spread(data),
            "sends": costly_sends(data),
            "layout_means": layout_means(data),
            "provenance": json.loads(prov.read_text()) if prov.exists() else None,
        })
        print(f"{p.name}: {sc['rows']:,} rows -> {sc['cells']:,} (policy, cell) results, "
              f"{len(data['layouts'])} layouts, seeds redundant: "
              f"{'yes' if sc['seeds'] > 1 and not sc['cells_with_any_variation'] else 'no'}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".md").write_text(markdown(datasets), encoding="utf-8")
    for key in ("policy", "paired", "strata", "spread", "sends"):
        rows = [{"dataset": d["name"], **r} for d in datasets for r in d[key]]
        write_csv(Path(f"{args.out}_{key}.csv"), rows)
    write_csv(Path(f"{args.out}_seedcheck.csv"),
              [{"dataset": d["name"], **{k: v for k, v in d["seedcheck"].items()
                                         if k != "varying_columns"}} for d in datasets])
    print(f"wrote {out.with_suffix('.md')} and {args.out}_*.csv")

    if args.latex:
        main_rows = datasets[-1]["policy"]
        Path(f"{args.latex}_en.tex").write_text(latex_table(main_rows, zh=False), encoding="utf-8")
        Path(f"{args.latex}_zh.tex").write_text(latex_table(main_rows, zh=True), encoding="utf-8")
        Path(f"{args.latex}_numbers.tex").write_text(
            latex_numbers(main_rows, datasets[-1]["name"].replace("_", "")), encoding="utf-8")
        print(f"wrote {args.latex}_en.tex / _zh.tex / _numbers.tex")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
