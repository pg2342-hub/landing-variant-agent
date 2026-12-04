"""Build docs/index.html from runs/claude/run.json and runs/checker_eval.json.

Re-renders every variant (drafts and final versions) in Chromium for the screenshots, and re-runs
the checks locally; any difference from the recorded result is printed and stops the build.

  python scripts/build_demo.py           build the page and screenshots
  python scripts/build_demo.py --check   rebuild in memory and fail if docs/index.html is stale
"""

from __future__ import annotations

import html
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lva.checks import CHECKS, SHORT, Checker, control_html  # noqa: E402

DOCS = ROOT / "docs"
SHOTS = DOCS / "shots"
REPO = "landing-variant-agent"
E = html.escape


def stage_label(s: str) -> str:
    return {"draft": "First draft", "repair 1": "Repair 1", "repair 2": "Repair 2"}.get(s, s)


def render(run: dict, prefix: str) -> list[str]:
    """Screenshots for the control and every round; returns mismatches between recorded and local checks."""
    bad = []
    with Checker(shots_dir=SHOTS) as ck:
        if prefix == "bg":
            ck.check(control_html(), "control")
        for v in run["variants"]:
            for i, r in enumerate(v["rounds"]):
                if "html" not in r:
                    continue
                rep = ck.check(r["html"], f"{prefix}-{v['id']}-r{i}")
                r["shots"] = rep.shots
                if rep.failed != r["failed"]:
                    bad.append(f"{prefix} {v['id']} {r['stage']}: recorded {r['failed']}, local {rep.failed}")
    return bad


def matrix_svg(run: dict, label: str) -> str:
    """Signature visual: every variant against every check, first draft vs final."""
    keys = list(CHECKS)
    vs = run["variants"]
    cw, ch, lw, top = 30, 30, 40, 104
    w, h = lw + cw * len(keys) + 8, top + ch * len(vs) + 8
    out = [f'<svg class="mx" viewBox="0 0 {w} {h}" role="img" aria-label="{E(label)}: which checks each variant failed on its first draft and after repair">']
    for j, k in enumerate(keys):
        x = lw + j * cw + cw / 2
        out.append(f'<text class="mxh" transform="translate({x + 4},{top - 8}) rotate(-60)">{E(SHORT[k])}</text>')
    for i, v in enumerate(vs):
        y = top + i * ch
        out.append(f'<text class="mxv" x="{lw - 10}" y="{y + ch / 2 + 5}" text-anchor="end">{E(v["id"])}</text>')
        rounds = [r for r in v["rounds"] if "failed" in r]
        first = set(rounds[0]["failed"]) if rounds else set()
        last = set(rounds[-1]["failed"]) if rounds else set()
        for j, k in enumerate(keys):
            x = lw + j * cw
            cls = "still" if k in last else "fixed" if k in first else "ok"
            label = {"still": "still failing", "fixed": "failed first draft, fixed", "ok": "passed"}[cls]
            out.append(f'<rect class="{cls}" x="{x + 3}" y="{y + 3}" width="{cw - 6}" height="{ch - 6}" rx="4"><title>{E(v["id"])}, {E(CHECKS[k])}: {label}</title></rect>')
    out.append("</svg>")
    return "".join(out)


LABELS = {"brand_guide": ("With the brand guide", "Claude sees the page and the full brand guide"),
          "page_only": ("Page only", "Claude sees the page and product, not the guide; it meets the rules only through failed checks")}


def stats(run: dict) -> dict:
    vs = run["variants"]
    first = [v["rounds"][0] for v in vs if v["rounds"]]
    return {"n": len(vs), "first_pass": sum(1 for r in first if r.get("passed")),
            "queued": sum(1 for v in vs if v["status"] == "queued"),
            "repaired": sum(1 for v in vs if v["status"] == "queued" and not v["rounds"][0].get("passed")),
            "first_fails": [(v["id"], c) for v in vs for c in (v["rounds"][0].get("failed") or [])]}


def cmp_row(mode: str, run: dict) -> str:
    st = stats(run)
    cells = []
    for v in run["variants"]:
        r0 = v["rounds"][0] if v["rounds"] else {}
        cls, what = ("pass", "passed every check on the first draft") if r0.get("passed") else \
            ("fix", "failed the first draft, fixed by repair") if v["status"] == "queued" else ("crit", "held back")
        cells.append(f'<span class="cell {cls}" title="{E(v["id"])}: {what}" aria-label="{E(v["id"])} {what}"></span>')
    name, desc = LABELS[mode]
    return (f'<div class="vrow cmp"><div class="vwho"><b>{E(name)}</b><span>{E(desc)}</span></div>'
            f'<div class="strip" role="group" aria-label="{E(name)}: every variant">{"".join(cells)}</div>'
            f'<div class="vscore"><b>{st["first_pass"]}</b><span>of {st["n"]} first drafts<br>passed every check</span></div>'
            f'<div class="vscore"><b>{st["queued"]}</b><span>of {st["n"]} queued{"<br>after repair" if st["repaired"] else ""}</span></div></div>')


def page(runs: dict, ev: dict) -> str:
    bg, po = runs["brand_guide"], runs["page_only"]
    sb, sp = stats(bg), stats(po)
    us = [r["usage"] for r in runs.values()]
    cost = sum(u["cost_usd"] for u in us)
    calls = sum(u["calls"] for u in us)
    batched = sum(u["batched_calls"] for u in us)
    cache_read = sum(u["tokens"]["cache_read"] for u in us)
    nvar = sb["n"] + sp["n"]
    po_fail = "; ".join(f"{vid} failed {SHORT[c].lower()}" for vid, c in sp["first_fails"]) or "none"
    data = {"checks": CHECKS, "short": SHORT, "setups": {}}
    for mode, run in runs.items():
        data["setups"][mode] = {"label": LABELS[mode][0], "variants": [
            {"id": v["id"], "title": v["idea"]["title"], "hypothesis": v["idea"]["hypothesis"],
             "change": v["idea"]["change"], "status": v["status"],
             "rounds": [{"stage": stage_label(r["stage"]), "summary": r.get("summary", ""),
                         "passed": r.get("passed"), "failed": r.get("failed", []),
                         "findings": r.get("findings", []), "shots": r.get("shots", {}),
                         "error": r.get("error")} for r in v["rounds"]]} for v in run["variants"]]}
    eval_cells = "".join(
        f'<a class="cell {"pass" if c["ok"] else "fail"}" href="#ev-{c["id"]}" data-case="{c["id"]}" '
        f'aria-label="{E(c["id"])} {"handled correctly" if c["ok"] else "missed"}"></a>' for c in ev["cases"])
    eval_rows = "".join(
        f'<tr id="ev-{c["id"]}"><td class="n">{E(c["id"])}</td><td class="tx">{E(c["what"])}</td>'
        f'<td>{E(CHECKS.get(c["expect"], "Passes every check"))}</td>'
        f'<td class="v {"ok" if c["ok"] else "bad"}">{"Caught" if c["ok"] and c["expect"] != "pass" else "Passed" if c["ok"] else "Missed"}</td></tr>'
        for c in ev["cases"])
    total = ev["broken"] + ev["clean"]
    desc = (f"With the brand guide, {sb['first_pass']} of {sb['n']} first drafts passed all {len(CHECKS)} browser checks; "
            f"with the page only, {sp['first_pass']} of {sp['n']}, and repair brought it to {sp['queued']} of {sp['n']}.")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Landing variant agent</title>
<meta name="description" content="{E(desc)}">
<style>
{STARTER_CSS}
/* ---- page-specific ---- */
.sumbar{{display:flex;flex-wrap:wrap;gap:12px 40px;padding:20px 24px;border-bottom:1px solid var(--rule)}}
.sumbar div b{{display:block;font:300 40px/1 var(--serif)}}
.sumbar div span{{display:block;color:var(--ink-2);font-size:13px;margin-top:6px}}
.board{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;padding:18px 24px}}
.tile{{all:unset;box-sizing:border-box;cursor:pointer;display:flex;flex-direction:column;gap:8px;padding:14px;border:1px solid var(--rule);border-radius:12px;background:var(--paper);min-height:118px}}
.tile:hover,.tile:focus-visible{{border-color:var(--ink)}}
.tile[aria-pressed=true]{{border-color:var(--ink);box-shadow:0 0 0 1px var(--ink);background:var(--paper)!important;color:var(--ink)!important}}
.tile .tid{{font:400 12px/1 var(--mono);color:var(--ink-2)}}
.tile .tt{{font:300 17px/1.25 var(--serif)}}
.tile .chips{{margin-top:auto;display:flex;flex-wrap:wrap;gap:4px}}
.chip{{font:400 11px/1 var(--mono);border:1px solid var(--rule);border-radius:999px;padding:4px 7px;color:var(--ink-2)}}
.badge{{display:inline-flex;align-items:center;min-height:24px;padding:0 10px;border-radius:999px;font:500 11px/1 var(--mono);letter-spacing:.06em;width:fit-content}}
.badge.go{{background:var(--green-wash);color:var(--green)}}
.badge.nogo{{background:var(--ink);color:var(--paper)}}
.badge.part{{border:1.5px dashed var(--ink);color:var(--ink)}}
.detail{{border-top:1px solid var(--rule);padding:20px 24px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);gap:24px}}
.detail h3{{margin:0 0 8px;font:300 22px/1.2 var(--serif)}}
.detail p{{margin:0 0 10px;font-size:15px}}
.detail .k{{font:500 12px/1.3 var(--mono);color:var(--ink-2);margin:14px 0 4px}}
.detail ul{{margin:0;padding-left:18px;font-size:14px}}
.shots{{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,1fr);gap:12px;align-items:start}}
.shots figure{{margin:0}}
.shots img{{width:100%;height:auto;border:1px solid var(--rule);border-radius:8px;display:block;background:var(--paper)}}
.shots figcaption{{font-size:12px;color:var(--ink-2);margin-top:4px}}
.rounds{{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 12px}}
.rounds button{{min-height:30px;padding:0 12px;border:1px solid var(--rule);border-radius:999px;background:var(--paper);font:500 13px/1 var(--sans);color:var(--ink-2);cursor:pointer}}
.rounds button[aria-pressed=true]{{background:var(--ink)!important;color:var(--paper)!important;background:var(--ink);color:var(--paper);border-color:var(--ink)}}
.mxwrap{{border:1px solid var(--rule);border-radius:16px;background:#f7f7f5;padding:18px 18px 8px;overflow-x:auto}}
.mx{{width:100%;max-width:520px;height:auto;display:block}}
.mx text{{font-family:var(--sans);font-size:11px;fill:var(--ink-2)}}
.mx .mxv{{font-family:var(--mono);font-size:12px;fill:var(--ink)}}
.mx rect.ok{{fill:var(--green)}}
.mx rect.fixed{{fill:var(--paper);stroke:var(--ink);stroke-width:1.5;stroke-dasharray:3 2}}
.mx rect.still{{fill:var(--ink)}}
.mxlegend{{display:flex;flex-wrap:wrap;gap:6px 18px;color:var(--ink-2);font-size:13px;margin:10px 0 6px}}
.mxlegend i{{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}}
.mxlegend .ok{{background:var(--green)}}.mxlegend .fixed{{border:1.5px dashed var(--ink)}}.mxlegend .still{{background:var(--ink)}}
.cell.fix{{background:var(--paper);border:1.5px dashed var(--ink)}}
.legend .fix{{border:1.5px dashed var(--ink)}}
.cmp .strip{{grid-template-columns:repeat(8,minmax(0,1fr));max-width:300px}}
.mxpair{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
.mxpair h3{{margin:0 0 4px;font:300 18px/1.2 var(--serif)}}
.ctrl{{display:flex;flex-wrap:wrap;gap:10px}}
@media (max-width:1000px){{.mxpair{{grid-template-columns:minmax(0,1fr)}}}}
.evrow{{grid-template-columns:minmax(0,15em) minmax(0,1fr) 7.5em}}
.evrow .strip{{grid-template-columns:repeat(15,minmax(0,1fr))}}
.costs{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:10px}}
.costs div{{border:1px solid var(--rule);border-radius:12px;padding:14px 16px;background:#f7f7f5}}
.costs b{{display:block;font:300 28px/1 var(--serif)}}
.costs span{{font-size:13px;color:var(--ink-2)}}
@media (max-width:1000px){{.board{{grid-template-columns:repeat(2,minmax(0,1fr))}}.detail{{grid-template-columns:minmax(0,1fr)}}.evrow{{grid-template-columns:minmax(0,1fr) auto}}.evrow .strip{{grid-column:1/-1;grid-row:2}}}}
@media (max-width:640px){{.board{{padding:14px 18px}}.sumbar,.detail{{padding:16px 18px}}.costs{{grid-template-columns:minmax(0,1fr)}}.evrow .strip{{grid-template-columns:repeat(15,minmax(0,1fr))}}}}
</style></head><body><main>

<div class="head">
<h1>Landing variant agent</h1>
<p class="lead">Claude proposes A/B test ideas for a landing page and builds each one as a full variant. Every variant is opened in a real browser at desktop and phone size and checked in code against the brand guide. Failures go back to Claude with the exact problem, and only variants that pass every check reach a person for approval.</p>
</div>

<section class="verdict" aria-labelledby="res-h">
  <div class="vhead"><h2 id="res-h">Same job, two setups, {len(CHECKS)} browser checks per variant</h2><p>Queued only if <b>every check passes</b></p></div>
  {cmp_row("brand_guide", bg)}
  {cmp_row("page_only", po)}
  <div class="legend"><span><i class="pass"></i>Passed on the first draft</span><span><i class="fix"></i>Failed, fixed by repair</span><span><i class="crit"></i>Held back</span><span>Each square is one variant.</span></div>
  <div class="vhead" style="border-top:1px solid var(--rule)"><div class="ctrl">
    <div class="seg" role="radiogroup" aria-label="Setup" style="margin:0" id="segSetup">
      <button type="button" role="radio" aria-checked="false" data-v="brand_guide">With the brand guide</button>
      <button type="button" role="radio" aria-checked="true" data-v="page_only">Page only</button></div>
    <div class="seg" role="radiogroup" aria-label="Version" style="margin:0" id="segVer">
      <button type="button" role="radio" aria-checked="true" data-v="first">First drafts</button>
      <button type="button" role="radio" aria-checked="false" data-v="final">After repair</button></div></div></div>
  <div class="sumbar" id="sumbar"></div>
  <div class="board" id="board" role="group" aria-label="Variants"></div>
  <div class="detail" id="detail"></div>
</section>

<div class="layout">
<div class="content">
  <h2 id="why">What the run showed</h2>
  <p class="point">With the brand guide in its prompt, Claude broke none of the {len(CHECKS)} rules on any of its {sb['n']} first drafts. Given only the page, it broke one: {E(po_fail)}, and one repair round fixed it. A strong model mostly follows written rules. What the checks buy is that a reviewer can approve {nvar} variants without checking each one by hand for broken layouts, lost tracking or unapproved numbers, and that only works if each customer's rules are written down as checks.</p>

  <h2 id="missed">What the checks missed, and Claude caught</h2>
  <p class="point">Three page-only drafts passed every check but carried a note to the reviewer, and two of the notes named real problems. V7 changed the button line to "Free forever for up to 3 clients" and asked the reviewer to confirm that "forever" is a promise Penwick wants to make, since the original page never says it. V5 added a second Start-free button in the navigation and pointed out that it shares the hero button's tracking event, so the test could not tell the two placements apart. Neither problem has a number, a color or a pixel size, so no check fired. The third note, on V8, suggested dropping step numbers that appeared twice on each card. The first two belong in the next version of the checks: promises the approved facts do not contain, and new buttons that need their own tracking label. Until then, this page marks any variant whose drafts carried a note to the reviewer, so the note stays visible after repair.</p>

  <h2 id="false-flag">The one false flag was the checker's</h2>
  <p class="point">The first page-only run flagged a how-it-works section because its step numbers 1 and 2 are not approved facts. The page was fine; the check was wrong. I changed the check to skip step markers (a number alone or a number with a period at the start of a line), added that page shape to the seeded tests as a clean case that must pass, and re-ran every recorded draft through the new check. I also added a defect case, a line that starts with an unapproved number, so the narrower rule cannot let one through. The seeded tests now cover both directions: defects that must be caught and clean pages that must pass.</p>

  <h2 id="matrix">Every variant against every check</h2>
  <div class="mxwrap"><div class="mxpair"><div><h3>{E(LABELS["brand_guide"][0])}</h3>{matrix_svg(bg, LABELS["brand_guide"][0])}</div><div><h3>{E(LABELS["page_only"][0])}</h3>{matrix_svg(po, LABELS["page_only"][0])}</div></div>
  <div class="mxlegend"><span><i class="ok"></i>Passed</span><span><i class="fixed"></i>Failed the first draft, fixed by repair</span><span><i class="still"></i>Still failing, held back</span></div></div>

  <h2 id="checks-tested">Testing the checks first</h2>
  <p class="note" style="margin-top:0">The checks are tested on {total} seeded pages: the original page with one known defect each ({ev["broken"]}), and ordinary edits a real test would make that must pass ({ev["clean"]}). The numbered-steps clean case and the defect with a number at the start of a line were added after the false flag above; the rest were in place before the first run.</p>
  <section class="verdict" style="margin-top:14px" aria-label="Seeded check test">
    <div class="vrow evrow"><div class="vwho"><b>Browser checks</b><span>{ev["caught"]} of {ev["broken"]} defects caught, {ev["false_flags"]} of {ev["clean"]} clean edits flagged</span></div>
    <div class="strip" role="group" aria-label="Seeded cases">{eval_cells}</div>
    <div class="vscore"><b>{ev["caught"] + ev["clean"] - ev["false_flags"]}</b><span>of {total} right</span></div></div>
    <div class="legend"><span><i class="pass"></i>Handled correctly</span><span><i class="fail"></i>Missed or false flag</span><span>Select a square to find its row.</span></div>
  </section>
  <details style="margin-top:14px"><summary>All {total} seeded cases</summary>
  <div class="scroll"><table class="t" id="cases"><thead><tr><th>#</th><th>What was changed</th><th>Check that should fire</th><th>Result</th></tr></thead><tbody>{eval_rows}</tbody></table></div></details>

  <h2 id="cost">What the runs cost</h2>
  <div class="costs"><div><b>${cost:.2f}</b><span>for both runs, {nvar} variants</span></div><div><b>{calls}</b><span>Claude calls ({batched} through the Message Batches API at half price)</span></div><div><b>{cache_read:,}</b><span>input tokens read from the prompt cache</span></div></div>
  <p class="note">The brand guide and original page sit in one cached system prompt shared by every call in a run. Variants and repairs are independent, so each round goes out as one batch. The checks are code and cost nothing to run. One recorded repair call is no longer used after the checker fix; its cost is included.</p>
</div>

<aside class="side" aria-label="About this build">
  <nav aria-label="On this page"><a href="#res-h">Results</a><a href="#why">What the run showed</a><a href="#missed">What the checks missed</a><a href="#false-flag">The checker's false flag</a><a href="#matrix">Every variant, every check</a><a href="#checks-tested">Testing the checks first</a><a href="#cost">What the runs cost</a></nav>
  <div><h3>Data</h3><p>Penwick is a made-up invoicing company. Its brand guide, approved facts, customer quote and original page were written for this demo. The test ideas, variants and repairs are two recorded live runs of {E(us[0]["model"] or "Claude")}; the screenshots are those pages rendered in headless Chromium.</p></div>
  <div><h3>Run it yourself</h3><p>Python 3.12 and Playwright. Replay rebuilds both runs from recorded calls with no API key.</p><pre>pip install -r requirements.txt
pytest -q
python scripts/record.py --replay
python scripts/record.py --replay --page-only</pre></div>
  <div><a class="pill" href="https://github.com/pg2342-hub/{REPO}">Code on GitHub</a></div>
</aside>
</div>
</main>
<script>
const D={json.dumps(data, ensure_ascii=False).replace("</", "<\\/")};
let setup='page_only', state='first', sel=null, pick=null;
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
const VS=()=>D.setups[setup].variants;
const rnd=(v,s)=>{{const rs=v.rounds.filter(r=>r.failed);return s==='first'?rs[0]:rs[rs.length-1];}};
function sum(){{
 const vs=VS(), rs=vs.map(v=>rnd(v,state)).filter(Boolean), pass=rs.filter(r=>r.passed).length;
 const fails=rs.reduce((a,r)=>a+r.failed.length,0);
 document.getElementById('sumbar').innerHTML= state==='first'
  ? `<div><b>${{pass}} of ${{vs.length}}</b><span>first drafts passed every check</span></div><div><b>${{fails}}</b><span>failed checks across the drafts</span></div><div><b>${{vs.length-pass}}</b><span>sent back to Claude with the failures</span></div>`
  : `<div><b>${{pass}} of ${{vs.length}}</b><span>queued for a person to approve</span></div><div><b>${{vs.filter(v=>v.status==='queued'&&!v.rounds[0].passed).length}}</b><span>fixed by repair before anyone saw them</span></div><div><b>${{vs.length-pass}}</b><span>held back with their reasons</span></div>`;
}}
function board(){{
 document.getElementById('board').innerHTML=VS().map(v=>{{const r=rnd(v,state);
  const b= !r?'<span class="badge nogo">ERROR</span>': state==='first'?(r.passed?'<span class="badge go">PASSED</span>':'<span class="badge part">SENT BACK</span>'):(r.passed?'<span class="badge go">QUEUED</span>':'<span class="badge nogo">HELD</span>');
  let chips=(r&&r.failed.length)?r.failed.map(c=>`<span class="chip">${{esc(D.short[c])}}</span>`).join(''):'';
  if(v.rounds.some(x=>x.summary&&/reviewer/i.test(x.summary)))chips+='<span class="chip">Note to reviewer</span>';
  return `<button class="tile" type="button" aria-pressed="${{v.id===sel}}" data-id="${{v.id}}"><span class="tid">${{v.id}}</span><span class="tt">${{esc(v.title)}}</span>${{b}}<span class="chips">${{chips}}</span></button>`}}).join('');
 document.querySelectorAll('.tile').forEach(t=>t.onclick=()=>{{sel=t.dataset.id;pick=null;board();detail();}});
}}
function detail(){{
 const v=VS().find(x=>x.id===sel), rs=v.rounds.filter(r=>r.failed);
 let i= pick!==null?pick:(state==='first'?0:rs.length-1); const r=rs[i];
 const tabs=rs.map((x,j)=>`<button type="button" aria-pressed="${{j===i}}" data-j="${{j}}">${{esc(x.stage)}}${{x.passed?'':' ('+x.failed.length+' failed)'}}</button>`).join('');
 const f=r&&r.findings.length?'<ul>'+r.findings.map(x=>`<li><b>${{esc(D.checks[x.check])}}</b> (${{esc(x.where)}}): ${{esc(x.detail)}}</li>`).join('')+'</ul>':'<p>Passed all checks.</p>';
 const sh=r&&r.shots.desktop?`<div class="shots"><figure><img loading="lazy" src="shots/${{r.shots.desktop}}" alt="${{esc(v.id)}} ${{esc(r.stage)}} at desktop size" width="1440" height="900"><figcaption>Desktop, 1440 by 900, first screen</figcaption></figure><figure><img loading="lazy" src="shots/${{r.shots.phone}}" alt="${{esc(v.id)}} ${{esc(r.stage)}} on a phone" width="390" height="844"><figcaption>Phone, 390 by 844</figcaption></figure></div>`:'';
 const ctl=`<div class="shots"><figure><img src="shots/control-desktop.jpg" alt="Original page at desktop size" width="1440" height="900"><figcaption>Original page, desktop</figcaption></figure><figure><img src="shots/control-phone.jpg" alt="Original page on a phone" width="390" height="844"><figcaption>Original page, phone</figcaption></figure></div>`;
 document.getElementById('detail').innerHTML=`<div><h3>${{esc(v.id)}}. ${{esc(v.title)}}</h3><div class="k">Hypothesis</div><p>${{esc(v.hypothesis)}}</p><div class="k">What changes</div><p>${{esc(v.change)}}</p><div class="k">Checks on this version</div>${{f}}${{r&&r.summary?`<div class="k">${{/reviewer/i.test(r.summary)?"Claude's note, with a flag for the reviewer":"Claude's note"}}</div><p>${{esc(r.summary)}}</p>`:''}}</div><div><div class="rounds" role="group" aria-label="Versions">${{tabs}}<button type="button" aria-pressed="${{i===-1}}" data-j="-1">Original page</button></div>${{i===-1?ctl:sh}}</div>`;
 document.querySelectorAll('.rounds button').forEach(b=>b.onclick=()=>{{pick=+b.dataset.j;detail();}});
}}
function firstSel(){{const vs=VS();const f=vs.find(v=>!v.rounds[0].passed);sel=(f||vs[0]).id;}}
function wire(id,fn){{const bs=[...document.querySelectorAll('#'+id+' button')];bs.forEach(b=>b.addEventListener('click',()=>{{bs.forEach(x=>x.setAttribute('aria-checked',String(x===b)));fn(b.dataset.v);pick=null;sum();board();detail();}}));}}
wire('segSetup',v=>{{setup=v;firstSel();}});wire('segVer',v=>{{state=v;}});
document.querySelectorAll('a.cell').forEach(c=>c.addEventListener('click',()=>{{document.querySelectorAll('#cases tr.lit').forEach(r=>r.classList.remove('lit'));const row=document.getElementById('ev-'+c.dataset.case);if(row){{row.closest('details').open=true;row.classList.add('lit');}}}}));
firstSel();sum();board();detail();
</script></body></html>"""


def starter_css() -> str:
    s = (ROOT / "scripts" / "starter.html").read_text()
    return s.split("<style>")[1].split("/* ---- page-specific rules go here ---- */")[0]


STARTER_CSS = ""


def main() -> int:
    global STARTER_CSS
    STARTER_CSS = starter_css()
    runs = {"brand_guide": json.loads((ROOT / "runs" / "claude" / "run.json").read_text()),
            "page_only": json.loads((ROOT / "runs" / "claude" / "page_only" / "run.json").read_text())}
    ev = json.loads((ROOT / "runs" / "checker_eval.json").read_text())
    bad = render(runs["brand_guide"], "bg") + render(runs["page_only"], "po")
    if bad:
        print("recorded and local checks differ:\n  " + "\n  ".join(bad))
    out = page(runs, ev)
    target = DOCS / "index.html"
    if "--check" in sys.argv:
        return 0
    DOCS.mkdir(exist_ok=True)
    target.write_text(out)
    (DOCS / ".nojekyll").write_text("")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_chrome.py"), str(target), "--repo", REPO], check=True)
    print("wrote", target)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
