"""Write README.md and docs/results.md from results/*.json. No number is typed by hand.

    python scripts/build_readme.py [--check]
"""
from __future__ import annotations

import sys

from common import RESULTS, ROOT, read_json
from jobshop.instance import FT, LA, MK
from run_experiments import CONFIG, SMALL, TEN

# Numbers in the text that are definitions, not results.
FIXED_NUMBERS = {1.5, 0.01, 2000.0, 9.3}        # 9.3 is the withdrawn value of the control experiment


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
           "FIFO 等得最久的先做，MOPNR 剩余工序最多的先做，LRM 做完这道以后剩余工作最多的先做，SPT/TWKR 用时除以作业剩余工作，小的先做，"
           "SPT/TWK 除以作业的总工作，EDD 交货期最早的先做，MDD 交货期和最早可能完成的时刻取较晚的、早的先做，S/OPN 平均每道剩余工序的宽裕最少的先做，"
           "WSPT 单位时间重要程度最高的先做，ATC 在 WSPT 的基础上再看离交货期还有多少宽裕（后面的数字是宽裕的折算系数，不写是 2）。"
           "queue 表示先空出来的机器自己挑活，active 表示活动排程，都不写表示挑出工序后交给最早做完它的机器。", "",
           "「最好的规则」是所有排法里最好的一种，「五种基本」只在 SPT、LPT、MWKR、LWKR、FIFO 里挑。", "",
           "| 算例 | 作业 × 机器 | 公布值 | 最好的规则 | 五种基本 | 约束规划 | 证明最优 | 整数规划 HiGHS | 证明最优 | 禁忌搜索平均 | 最好 | 最差 | 平均差距 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    yes = lambda ok, b: "是" if ok else f"否（{b}）"
    for n in FT + LA + MK:
        r = t[n]
        out.append(f"| {n.upper()} | {r['jobs']} × {r['machines']} | {bounds(r['published'])} | {r['rule_value']}（{r['rule']}） | {r['basic_rule_value']} | {r['cp']} | "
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
    for k in ("free_vs_shift", "free_vs_simple"):
        o[k] = {**o[k], "abs": abs(o[k]["percent"])}
    for k in ("changed", "fewer_changes_than_free", "unproven"):              # "0" and "1" cannot be used as keys in a template
        o.update({f"{k}_{p}": x for p, x in o[k].items()})
    o["unproven_priced"] = o["unproven"]["1"] + o["unproven"]["5"]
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
         "stop": s["replan"]["all stop"]["0"], "rush": s["replan"]["all rush"]["0"], "by_branching": j["highs_bound_is_optimal"] - j["of_these_by_load_row"],
         "spt_twkr": j["single_rules"]["SPT/TWKR"], "note": e.get("note", ""), "copt_version": f"coptpy {e['coptpy']}" if e.get("coptpy") else "没有装 coptpy",
         "j_worst_name": j["tabu_largest_gap"][1].upper(), "m_worst_name": m["tabu_largest_gap"][1].upper()}
    st = s["static"]
    v["copt_text"] = (
        f"COPT 只用来核对最优值：在 HiGHS 已经证明最优、而且规模不超过免费版上限（2000 行、2000 列）的算例里，核对了 {st['copt_checked']} 个，"
        f"得到同样的最优值的有 {st['copt_same']} 个。其余算例没有用 COPT 跑。" if st["copt_checked"] else
        "COPT 核对是可选的，这份结果是在没有装 COPT 的环境里算的，没有做这项核对。")
    v["copt_english"] = (f"COPT is used only to confirm optimal values ({st['copt_same']} of {st['copt_checked']} equal)" if st["copt_checked"]
                         else "The optional COPT cross-check was not run")
    names = {"shift": "只往后推", "simple": "不用求解器的做法里最好的", "0": "全部重排", "1": "重排，改一道算 1 个单位", "5": "重排，改一道算 5 个单位",
             "tie": "重排，先保完工时间，再少改动"}
    rows = []
    for g, title in (("job_shop", "作业车间"), ("flexible", "柔性")):
        for kind, kt in (("stop", "停机"), ("rush", "急单")):
            block = s["replan"][f"{g} {kind}"]
            for p, label in names.items():
                r = block[p]
                late = f"{r['rush_on_time']} / {block['cases']}" if kind == "rush" else "不适用"
                rows.append(f"| {title}，{kt} | {label} | {pct(r['delay_percent'], 2)} | {pct(r['changed_percent'])} | "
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
