"""Paths and small helpers shared by the scripts."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
sys.path.insert(0, str(ROOT / "src"))


def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def dumps(obj, depth=2, level=0):
    """JSON with one entry per line down to `depth`, so that diffs stay readable and files small."""
    if level < depth and isinstance(obj, (dict, list)) and obj:
        pad = " " * (level + 1)
        if isinstance(obj, dict):
            body = ",\n".join(f"{pad}{json.dumps(str(k), ensure_ascii=False)}: {dumps(v, depth, level + 1)}"
                              for k, v in obj.items())
            return "{\n" + body + "\n" + " " * level + "}"
        return "[\n" + ",\n".join(pad + dumps(v, depth, level + 1) for v in obj) + "\n" + " " * level + "]"
    return json.dumps(obj, ensure_ascii=False)


def save_json(path, obj):
    """Write to a temporary file first, so that an interrupted run never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(dumps(obj) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)
