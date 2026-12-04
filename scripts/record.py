"""Live run: Claude writes 8 test ideas, builds each variant, and repairs what the checks reject.
Saves every call to runs/claude/calls.json (for replay) and the full run to runs/claude/run.json.
Run in GitHub Actions with ANTHROPIC_API_KEY (workflow "live").

  python scripts/record.py            live run (one ideas call, then one Message Batch per round)
  python scripts/record.py --replay   rebuild run.json from the recorded calls, no API calls
  add --page-only for the comparison run: Claude sees the page and product but not the brand guide
  (the guide reaches it only through failed checks during repair); output in runs/claude/page_only/
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lva import agent, llm as L  # noqa: E402
from lva.checks import Checker  # noqa: E402



def usage(calls: dict) -> dict:
    cs = list(calls.values())
    tok = lambda k: sum(c.get("usage", {}).get(k, 0) for c in cs)  # noqa: E731
    return {"calls": len(cs), "batched_calls": sum(1 for c in cs if c.get("batch")),
            "cost_usd": round(sum(c.get("cost_usd", 0) for c in cs), 4),
            "tokens": {k: tok(k) for k in ("in", "out", "cache_read", "cache_write")},
            "model": next((c["model"] for c in cs if c.get("model")), None)}


def main() -> None:
    replay = "--replay" in sys.argv
    mode = "page_only" if "--page-only" in sys.argv else "brand_guide"
    out = L.run_dir(mode)
    llm = L.ReplayLLM(mode) if replay else L.ClaudeLLM(mode)
    with Checker() as ck:
        res = agent.run(llm, ck)
    if not replay:
        llm.save()
    res["usage"] = usage(llm.calls)
    res["mode"] = mode
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print(json.dumps(res["usage"]))
    for v in res["variants"]:
        print(v["id"], v["status"], [(r["stage"], r.get("failed")) for r in v["rounds"]])


if __name__ == "__main__":
    main()
