"""The loop: ideas -> variants -> checks -> repair (up to 2 rounds) -> review queue.

Claude writes the ideas, the variants and the repairs. Code decides what passes: a variant reaches
the review queue only when every check in checks.py passes on the rendered page. A variant that
still fails after two repair rounds is held back with its reasons, never queued.
"""

from __future__ import annotations

from . import llm as L
from .checks import Checker

N_IDEAS = 8
REPAIR_ROUNDS = 2


def run(llm, checker: Checker, log=print) -> dict:
    ideas = llm.call("ideas", L.IDEAS_SCHEMA, L.ideas_prompt(N_IDEAS))["ideas"][:N_IDEAS]
    log(f"{len(ideas)} ideas")
    by_id = {i["id"]: i for i in ideas}
    trace = {i["id"]: {"idea": i, "rounds": []} for i in ideas}

    outs = llm.batch("variant", L.PAGE_SCHEMA, {i["id"]: L.variant_prompt(i) for i in ideas})
    current = {}
    for vid, out in outs.items():
        if "error" in out:
            trace[vid]["rounds"].append({"stage": "draft", "error": out["error"]})
            continue
        current[vid] = out

    for rnd in range(REPAIR_ROUNDS + 1):
        stage = "draft" if rnd == 0 else f"repair {rnd}"
        failing = {}
        for vid, out in current.items():
            rep = checker.check(out["html"], f"{vid}-r{rnd}")
            trace[vid]["rounds"].append({"stage": stage, "summary": out["summary"], "html": out["html"],
                                         "passed": rep.passed, "failed": rep.failed, "findings": rep.findings})
            if not rep.passed:
                failing[vid] = rep.findings
        log(f"{stage}: {len(current) - len(failing)} of {len(current)} pass")
        if not failing or rnd == REPAIR_ROUNDS:
            break
        fixes = llm.batch("repair", L.PAGE_SCHEMA, {
            vid: L.repair_prompt(by_id[vid], current[vid]["html"], f, llm.mode) for vid, f in failing.items()})
        for vid, out in fixes.items():
            if "error" in out:
                trace[vid]["rounds"].append({"stage": f"repair {rnd + 1}", "error": out["error"]})
                current.pop(vid)
            else:
                current[vid] = out
        current = {vid: current[vid] for vid in failing if vid in current}

    variants = []
    for vid, t in trace.items():
        last = t["rounds"][-1] if t["rounds"] else {}
        status = "queued" if last.get("passed") else "held"
        variants.append({"id": vid, **t, "status": status})
    return {"ideas": ideas, "variants": variants}
