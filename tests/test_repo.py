"""The repository as a whole: stored plans, README numbers, page, data files."""
import hashlib
import json
import re
import runpy

import pytest

from helpers import ROOT
from jobshop.check import check_record

RES = ROOT / "results"
pytestmark = pytest.mark.skipif(not (RES / "summary.json").exists(), reason="no results in this copy")
NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w]|\.\d)")


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_data_files_are_the_published_ones():
    for rel, digest in load_json(ROOT / "data" / "SHA256SUMS.json").items():
        assert hashlib.sha256((ROOT / "data" / rel).read_bytes()).hexdigest() == digest, rel


def test_every_stored_plan_passes_the_checker_and_matches_the_reported_value():
    count = 0
    for path in sorted((RES / "schedules").glob("*.json")):
        runs = load_json(RES / "runs" / path.name)
        for rec in load_json(path):
            assert check_record(rec) == [], (path.name, rec["label"])
            run = runs[rec["label"]]
            want = run.get("makespan", run.get("value", run.get("best")))
            key = "weighted_tardiness" if "due" in rec else "makespan"
            if path.stem in ("replan", "page"):
                want = run["makespan"]
            assert rec["claimed"][key] == want, (path.name, rec["label"])
            count += 1
    assert count == load_json(RES / "summary.json")["checked"]["schedules"]


def test_summary_is_what_the_runs_give(tmp_path, monkeypatch):
    before = (RES / "summary.json").read_text(encoding="utf-8")
    import summarize
    written = {}
    monkeypatch.setattr(summarize, "save_json", lambda path, obj: written.update(obj))
    summarize.main()
    assert json.loads(json.dumps(written)) == json.loads(before)


def numbers(obj, out):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(abs(float(obj)))
    elif isinstance(obj, str):
        out.update(float(x) for x in re.findall(r"\d+(?:\.\d+)?", obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            numbers(k, out)
            numbers(v, out)
    else:
        for v in obj:
            numbers(v, out)


def unsupported(text, values):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)              # commands
    text = re.sub(r"`[^`\n]*`", " ", text)                          # file names and identifiers
    text = re.sub(r"\]\([^)]*\)|https?://\S+", " ", text)           # links
    bad = []
    for tok in NUM.findall(text):
        d = len(tok.split(".")[1]) if "." in tok else 0
        if not any(f"{v:.{d}f}" == tok for v in values):
            bad.append(tok)
    return bad


def test_readme_is_generated_from_the_results():
    import build_readme
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert text == build_readme.render()
    values = set()
    for name in ("summary.json", "config.json", "mutation.json", "rerun_check.json", "tuning.json"):
        numbers(load_json(RES / name), values)
    assert unsupported(text, values | build_readme.FIXED_NUMBERS) == []
    assert unsupported("gap 98765.4 and `x 99`", values) == ["98765.4"]


def test_sentences_about_the_big_m_comparison_hold():
    v = load_json(RES / "summary.json")["controls"]["big_m"]["variants"]
    assert v["tight"]["nodes_on_common"] == v["loose"]["nodes_on_common"]
    a, b = v["tight, no presolve"]["nodes"], v["loose, no presolve"]["nodes"]
    assert a["ft06"] > b["ft06"] and a["la01"] < b["la01"]
    assert v["tight"]["bound_gap"] < v["tight, no load rows"]["bound_gap"]


def test_page_is_generated_from_the_results():
    import build_page
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert html == build_page.render()
    assert "src=" not in html.split("<script id=")[0] and "@import" not in html


def test_mutation_and_rerun_results_are_clean():
    m = load_json(RES / "mutation.json")
    assert m["caught"] == m["total"] >= 12
    r = load_json(RES / "rerun_check.json")
    assert r["differences"] == [] and r["total"]["different"] == 0


def test_mutation_patterns_still_match_the_code():
    mod = runpy.run_path(str(ROOT / "scripts" / "mutation_test.py"))
    for rel, old, new, what in mod["MUTANTS"]:
        assert (ROOT / rel).read_text(encoding="utf-8").count(old) == 1, what
        assert old != new
    assert len(mod["MUTANTS"]) == load_json(RES / "mutation.json")["total"]


def test_comparison_of_two_runs_notices_any_change(tmp_path):
    import shutil
    from reproduce import compare
    for part in ("runs", "schedules"):
        (tmp_path / part).mkdir()
        shutil.copy(RES / part / "rules.json", tmp_path / part)
    old = tmp_path / "old"
    shutil.copytree(tmp_path / "runs", old / "runs")
    shutil.copytree(tmp_path / "schedules", old / "schedules")
    assert compare(old, tmp_path)["total"]["identical"] == 53 and compare(old, tmp_path)["differences"] == []
    runs = load_json(tmp_path / "runs" / "rules.json")
    runs["la01"]["best"] += 1
    (tmp_path / "runs" / "rules.json").write_text(json.dumps(runs), encoding="utf-8")
    plans = load_json(tmp_path / "schedules" / "rules.json")
    next(p for p in plans if p["label"] == "la02")["rows"][0][3] += 1
    (tmp_path / "schedules" / "rules.json").write_text(json.dumps(plans), encoding="utf-8")
    assert compare(old, tmp_path)["differences"] == ["rules: la01", "rules: la02"]
