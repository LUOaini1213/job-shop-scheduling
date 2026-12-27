"""Fetch the public data files again and compare them with data/SHA256SUMS.json.

    python scripts/download_data.py            download, compare, write only files that are missing
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
MK = ("https://raw.githubusercontent.com/SchedulingLab/fjsp-instances/"
      "ac4c3402312bfbeafcf4472d78be567d4e6b46ab/brandimarte/")
FILES = {"or_library/jobshop1.txt": "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/jobshop1.txt",
         **{f"brandimarte/mk{i:02d}.txt": f"{MK}mk{i:02d}.txt" for i in range(1, 16)}}


def main() -> int:
    want = json.loads((DATA / "SHA256SUMS.json").read_text(encoding="utf-8"))
    bad = 0
    for rel, url in FILES.items():
        with urllib.request.urlopen(url, timeout=60) as r:
            body = r.read()
        ok = hashlib.sha256(body).hexdigest() == want[rel]
        bad += not ok
        print(rel, "ok" if ok else "DIFFERENT")
        if ok and not (DATA / rel).exists():
            (DATA / rel).write_bytes(body)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
