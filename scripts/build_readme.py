"""Write README.md and docs/results.md from results/*.json. No number is typed by hand.

    python scripts/build_readme.py [--check]
"""
from __future__ import annotations

import sys

from common import RESULTS, ROOT, read_json
from jobshop.instance import FT, LA, MK
from run_experiments import CONFIG, SMALL, TEN

# Numbers in the text that are definitions, not results.
FIXED_NUMBERS = {1.5, 0.01, 2000.0}


def pct(x, d=1):
    return f"{x:.{d}f}%"


def bounds(p):
    return str(p[0]) if p[0] == p[1] else f"{p[0]} 到 {p[1]}"


def load_all():
    return {k: read_json(RESULTS / f"{k}.json") for k in ("summary", "config", "mutation", "rerun_check", "tuning")}


def results_page(s):
    t = s["static"]["table"]
    out = ["# 每个算例的结果", "",
           "由 `scripts/build_readme.py` 从 `results/summary.json` 生成。公布值的出处见 [sources.md](sources.md)。", "",
           "「是」表示求解器证明了没有更好的方案；「否」表示限时或限步数内没有证明，这时括号里是它给出的下界。", "",
           "规则的名字：SPT 用时最短的先做，LPT 用时最长的先做，MWKR 所属作业剩余工作最多的先做，LWKR 剩余工作最少的先做，"
           "FIFO 等得最久的先做，EDD 交货期最早的先做，WSPT 单位时间重要程度最高的先做，ATC 在 WSPT 的基础上再看离交货期还有多少宽裕。", "",
           "| 算例 | 作业 × 机器 | 公布值 | 最好的规则 | 约束规划 | 证明最优 | 整数规划 HiGHS | 证明最优 | 禁忌搜索平均 | 最好 | 最差 | 平均差距 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    yes = lambda ok, b: "是" if ok else f"否（{b}）"
    for n in FT + LA + MK:
        r = t[n]
        out.append(f"| {n.upper()} | {r['jobs']} × {r['machines']} | {bounds(r['published'])} | {r['rule_value']}（{r['rule']}） | {r['cp']} | "
                   f"{yes(r['cp_proven'], r['cp_bound'])} | {r['highs']} | {yes(r['highs_proven'], r['highs_bound'])} | {r['tabu_mean']} | "
                   f"{r['tabu_best']} | {r['tabu_worst']} | {pct(r['tabu_gap'], 2)} |")
    w = s["tardiness"]
    out += ["", "## 加权拖期", "", "交货期倍数：交货期 = 倍数 × 作业的总加工时间，向下取整。", "",
            "| 算例 | 交货期倍数 | 公布值 | 最好的规则 | 禁忌搜索平均 | 最好 | 最差 | 约束规划 | 证明最优 |", "|---|---|---|---|---|---|---|---|---|"]
    for key, r in w["table"].items():
        n, f = key.split()
        out.append(f"| {n.upper()} | {f} | {r['published']} | {r['rule_value']}（{r['rule']}） | {r['tabu_mean']} | {r['tabu_best']} | "
                   f"{r['tabu_worst']} | {r['cp']} | {yes(r['cp_proven'], r['cp_bound'])} |")
    b = s["controls"]["big_m"]
    out += ["", "## 大 M 的几种写法", "", f"HiGHS，每次最多 {b['seconds']} 秒。格子里是分支节点数；没有证明最优的加括号。", "",
            "| 算例 | 取紧 | 取成全部加工时间之和 | 取紧，去掉机器总负荷约束 | 取紧，关掉预处理 | 取松，关掉预处理 |",
            "|---|---|---|---|---|---|"]
    vs = list(b["variants"])
    for n in SMALL:
        cell = lambda v: str(b["variants"][v]["nodes"][n]) if b["variants"][v]["proven_each"][n] else f"（{b['variants'][v]['nodes'][n]}）"
        out.append(f"| {n.upper()} | " + " | ".join(cell(v) for v in vs) + " |")
    return "\n".join(out) + "\n"


TEMPLATE = (ROOT / "scripts" / "readme_template.md")


def values(d):
    """Every {placeholder} of the template."""
    s, c = d["summary"], d["config"]
    j, m, o = s["static"]["job_shop"], s["static"]["flexible"], dict(s["replan"]["overall"])
    o["free_vs_shift_abs"] = abs(o["free_vs_shift_percent"])
    o.update({f"changed_{k}": v for k, v in o["changed"].items()})
    cr, b, w = s["controls"]["critical_path"], s["controls"]["big_m"], s["tardiness"]
    e, tn = c["environment"], d["tuning"]
    v = {"j": j, "m": m, "o": o, "cr": cr, "b": b, "w": w, "wa": w["sum all"], "w13": w["sum 1.3"], "w15": w["sum 1.5"],
         "st": s["static"], "chk": s["checked"], "e": e, "mu": d["mutation"], "rr": d["rerun_check"]["total"],
         "rr_date": d["rerun_check"]["date"], "c": c["settings"], "tj": tn["job shop"]["chosen"], "tf": tn["flexible"]["chosen"],
         "all_proven_cp": j["cp_proven"] + m["cp_proven"], "all_n": j["instances"] + m["instances"],
         "all_proven_highs": j["highs_proven"] + m["highs_proven"],
         "bt": b["variants"]["tight"], "bl": b["variants"]["loose"], "bn": b["variants"]["tight, no load rows"],
         "bp": b["variants"]["tight, no presolve"], "bq": b["variants"]["loose, no presolve"],
         "mk10_cp": s["static"]["table"]["mk10"]["cp"], "mk10_tabu": s["static"]["table"]["mk10"]["tabu_best"],
         "mk10_pub": s["static"]["table"]["mk10"]["published"][1],
         "mk_open": "、".join(x.upper() for x in m["cp_not_proven"]) or "无",
         "j_open": "、".join(x.upper() for x in j["cp_not_proven"]) or "无",
         "j_worst": j["tabu_largest_gap"], "m_worst": m["tabu_largest_gap"], "js_n": len(TEN),
         "j_worst_name": j["tabu_largest_gap"][1].upper(), "m_worst_name": m["tabu_largest_gap"][1].upper()}
    names = {"shift": "只往后推", "0": "全部重排", "1": "重排，改一道算 1 个单位", "5": "重排，改一道算 5 个单位",
             "tie": "重排，先保完工时间，再少改动"}
    rows = []
    for g, title in (("job_shop", "作业车间"), ("flexible", "柔性")):
        for kind, kt in (("stop", "停机"), ("rush", "急单")):
            block = s["replan"][f"{g} {kind}"]
            for p, label in names.items():
                r = block[p]
                late = f"{r['rush_on_time']} / {block['cases']}" if kind == "rush" else "不适用"
                rows.append(f"| {title}，{kt} | {label} | {pct(r['delay_percent'], 2)} | {pct(r['start_changed_percent'])} | "
                            f"{pct(r['order_changed_percent'])} | {late} |")
    v["replan_rows"] = "\n".join(rows)
    v["failed"] = [k for k, bad in s["failed_criteria"].items() if bad]
    label = {"F6": "F6（每改一道算 1 个单位）", "F6 price 5": "F6（算 5 个单位）"}
    v["failed_text"] = "没有触发" if not v["failed"] else "触发的是 " + "和 ".join(label.get(k, k) for k in v["failed"])
    return v


def render():
    return TEMPLATE.read_text(encoding="utf-8").format(**values(load_all()))


if __name__ == "__main__":
    pages = {ROOT / "README.md": render(), ROOT / "docs" / "results.md": results_page(read_json(RESULTS / "summary.json"))}
    if "--check" in sys.argv:
        stale = [p.name for p, text in pages.items() if p.read_text(encoding="utf-8") != text]
        print("up to date" if not stale else f"differs from the results: {stale}")
        sys.exit(1 if stale else 0)
    for path, text in pages.items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print("wrote", path.name)
