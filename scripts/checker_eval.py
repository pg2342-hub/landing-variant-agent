"""Test the checks on 31 seeded pages (22 with one known defect, 9 clean edits) before trusting them.
Writes runs/checker_eval.json. No model calls."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lva.checks import Checker  # noqa: E402
from lva.seeded import cases  # noqa: E402


def main() -> int:
    rows = []
    with Checker() as ck:
        for cid, what, html, must in cases():
            r = ck.check(html, cid)
            ok = (must in r.failed) if must else r.passed
            rows.append({"id": cid, "what": what, "expect": must or "pass", "failed": r.failed, "ok": ok})
    broken = [r for r in rows if r["expect"] != "pass"]
    clean = [r for r in rows if r["expect"] == "pass"]
    out = {"caught": sum(r["ok"] for r in broken), "broken": len(broken),
           "false_flags": sum(not r["ok"] for r in clean), "clean": len(clean), "cases": rows}
    (ROOT / "runs" / "checker_eval.json").write_text(json.dumps(out, indent=1))
    print(f"caught {out['caught']}/{out['broken']} broken, {out['false_flags']}/{out['clean']} clean pages flagged")
    return 0 if out["caught"] == out["broken"] and out["false_flags"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
