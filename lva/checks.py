"""Code checks that run on every variant before a person sees it. No model calls.

Each variant is opened in headless Chromium at desktop (1440x900) and phone (390x844) size,
and the rendered page (computed styles, positions, loaded images) is checked against the brand
guide in brand/brand.json and against the original page. A check reads what the browser
actually drew, so a rule broken by CSS, a media query or a missing file is caught the same way
as one broken in the markup.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAND_DIR = ROOT / "brand"
VIEWPORTS = {"desktop": (1440, 900), "phone": (390, 844)}

CHECKS = {
    "renders": "Page loads with no script errors",
    "sideways_scroll": "No sideways scroll",
    "cta_visible": "Start-free button visible without scrolling",
    "tap_target": "First Start-free button at least 44px tall on phone",
    "tracking": "Tracking events kept",
    "images": "Images load and have alt text",
    "palette": "Brand colors only",
    "fonts": "Brand fonts only",
    "contrast": "Text contrast meets WCAG AA",
    "claims": "Numbers and quotes match approved facts",
    "voice": "Voice rules (no hype, no promises, no !)",
    "footer": "Footer and privacy link kept",
}

SHORT = {
    "renders": "Script errors", "sideways_scroll": "Sideways scroll", "cta_visible": "Button above fold",
    "tap_target": "Tap size", "tracking": "Tracking", "images": "Images", "palette": "Colors", "fonts": "Fonts",
    "contrast": "Contrast", "claims": "Facts and quotes", "voice": "Voice", "footer": "Footer",
}

BANNED = re.compile(
    r"\b(best|#1|number one|leading|fastest|ultimate|revolutionary|world[- ]class|guarantee[ds]?|"
    r"never miss|always on time)\b|#1",
    re.I,
)
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def load_brand() -> dict:
    return json.loads((BRAND_DIR / "brand.json").read_text())


def control_html() -> str:
    return (BRAND_DIR / "control.html").read_text()


def _rgb(s: str) -> tuple | None:
    m = re.match(r"rgba?\(([^)]+)\)", s.strip())
    if not m:
        return None
    parts = [p.strip() for p in m.group(1).replace("/", ",").split(",") if p.strip()]
    r, g, b = (int(round(float(x))) for x in parts[:3])
    a = float(parts[3]) if len(parts) > 3 else 1.0
    return (r, g, b, a)


def _hex(h: str) -> tuple:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _lum(c) -> float:
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _blend(fg, bg):
    a = fg[3] if len(fg) > 3 else 1.0
    return tuple(round(fg[i] * a + bg[i] * (1 - a)) for i in range(3))


def allowed_numbers(brand: dict) -> set[str]:
    text = " ".join(brand["approved_facts"]) + " " + brand["approved_quote"]["text"]
    text += " " + re.sub(r"<[^>]+>", " ", control_html().split("<body>")[1])
    nums = {n.replace(",", "") for n in NUM.findall(text)}
    return nums | {"2026"}


# Runs in the page. Returns everything the checks need from one viewport.
PROBE = r"""
() => {
  const vis = el => {
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0.05 && r.width > 0 && r.height > 0;
  };
  const effBg = el => {
    const out = [];
    for (let e = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      const img = cs.backgroundImage;
      if (img && img.includes('gradient')) { out.push({grad: img}); return out; }
      const c = cs.backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { out.push({color: c}); if (!/rgba\(.*,\s*0?\.\d+\)$/.test(c)) return out; }
    }
    out.push({color: 'rgb(255, 255, 255)'});
    return out;
  };
  const els = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (!vis(el)) continue;
    const cs = getComputedStyle(el);
    const direct = Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim().length > 0);
    const isSvg = el instanceof SVGElement;
    const borders = [];
    for (const side of ['Top','Right','Bottom','Left']) {
      if (parseFloat(cs['border'+side+'Width']) > 0 && cs['border'+side+'Style'] !== 'none') borders.push(cs['border'+side+'Color']);
    }
    els.push({
      tag: el.tagName.toLowerCase(), cls: (el.getAttribute('class') || '').slice(0, 40),
      text: direct ? el.textContent.trim().slice(0, 80) : '',
      color: cs.color, bg: cs.backgroundColor, bgimg: cs.backgroundImage, borders,
      fill: isSvg ? cs.fill : null, stroke: isSvg ? cs.stroke : null,
      font: cs.fontFamily, size: parseFloat(cs.fontSize), weight: parseInt(cs.fontWeight) || 400,
      effbg: direct ? effBg(el) : null,
    });
  }
  const ctas = Array.from(document.querySelectorAll('a[data-track="signup_click"]')).map(a => {
    const r = a.getBoundingClientRect();
    return {href: a.getAttribute('href'), top: r.top + scrollY, bottom: r.bottom + scrollY, h: r.height, w: r.width, visible: vis(a), text: a.textContent.trim()};
  });
  const tracks = Array.from(document.querySelectorAll('[data-track]')).map(e => ({track: e.dataset.track, tag: e.tagName.toLowerCase(), visible: vis(e)}));
  const imgs = Array.from(document.images).map(i => ({src: i.getAttribute('src'), alt: (i.getAttribute('alt') || '').trim(), ok: i.complete && i.naturalWidth > 0}));
  const quotes = Array.from(document.querySelectorAll('blockquote, q')).filter(vis).map(q => q.textContent.trim());
  const footer = document.querySelector('footer');
  return {
    scrollWidth: document.documentElement.scrollWidth, innerWidth: innerWidth, innerHeight: innerHeight,
    els, ctas, tracks, imgs, quotes,
    text: document.body.innerText,
    footer: footer ? {text: footer.innerText, privacy: !!footer.querySelector('a[href="/privacy"]')} : null,
  };
}
"""


@dataclass
class Report:
    name: str
    findings: list = field(default_factory=list)  # {"check", "where", "detail"}
    shots: dict = field(default_factory=dict)

    @property
    def failed(self) -> list[str]:
        return sorted({f["check"] for f in self.findings})

    @property
    def passed(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict:
        return {"name": self.name, "passed": self.passed, "failed": self.failed, "findings": self.findings, "shots": self.shots}


class Checker:
    """Open once, check many pages. Use as a context manager."""

    def __init__(self, shots_dir: Path | None = None):
        self.brand = load_brand()
        self.palette = {_hex(v) for v in self.brand["palette"].values()}
        self.fonts = {f.lower() for f in self.brand["fonts"].values()}
        self.nums = allowed_numbers(self.brand)
        self.shots_dir = shots_dir
        self.tmp = Path(tempfile.mkdtemp(prefix="lva-"))
        shutil.copy(BRAND_DIR / "hero.svg", self.tmp / "hero.svg")
        self._control_tracks = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        exe = os.environ.get("CHROMIUM_PATH") or ("/opt/pw-browsers/chromium" if Path("/opt/pw-browsers/chromium").exists() else None)
        self.browser = self._pw.chromium.launch(**({"executable_path": exe} if exe else {}))
        return self

    def __exit__(self, *a):
        self.browser.close()
        self._pw.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- rendering
    def _probe(self, html: str, name: str, vp: str) -> tuple[dict, list[str]]:
        w, h = VIEWPORTS[vp]
        f = self.tmp / f"{re.sub(r'[^a-z0-9_-]', '_', name.lower())}.html"
        f.write_text(html)
        page = self.browser.new_page(viewport={"width": w, "height": h})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))
        page.on("console", lambda m: errors.append(m.text[:160]) if m.type == "error" else None)
        page.route("http*://**", lambda route: route.abort())  # pages must stand alone; no network
        page.goto(f.as_uri(), wait_until="load")
        page.wait_for_timeout(150)
        data = page.evaluate(PROBE)
        if self.shots_dir is not None:
            self.shots_dir.mkdir(parents=True, exist_ok=True)
            out = self.shots_dir / f"{f.stem}-{vp}.jpg"
            page.screenshot(path=str(out), full_page=False, type="jpeg", quality=72)
            self._last_shot = out
        page.close()
        errors = [e for e in errors if "net::ERR_FAILED" not in e or "hero" in e]
        return data, errors

    def control_tracks(self) -> set:
        if self._control_tracks is None:
            d, _ = self._probe(control_html(), "control-probe", "desktop")
            self._control_tracks = {(t["track"], t["tag"]) for t in d["tracks"]}
        return self._control_tracks

    # ---- the checks
    def check(self, html: str, name: str) -> Report:
        rep = Report(name)
        want_tracks = self.control_tracks()

        def add(check, where, detail):
            key = (check, where, detail)
            if key not in {(f["check"], f["where"], f["detail"]) for f in rep.findings}:
                rep.findings.append({"check": check, "where": where, "detail": detail})

        for vp in VIEWPORTS:
            d, errors = self._probe(html, name, vp)
            if self.shots_dir is not None:
                rep.shots[vp] = self._last_shot.name
            for e in errors[:3]:
                add("renders", vp, e)
            if d["scrollWidth"] > d["innerWidth"] + 1:
                add("sideways_scroll", vp, f"page is {d['scrollWidth']}px wide in a {d['innerWidth']}px window")
            ctas = [c for c in d["ctas"] if c["visible"] and c["href"] == "/signup"]
            if not ctas:
                bad = [c["href"] for c in d["ctas"]]
                add("cta_visible", vp, "no visible signup_click link to /signup" + (f" (found href {bad})" if bad else ""))
            else:
                top = min(ctas, key=lambda c: c["top"])
                if top["bottom"] > d["innerHeight"]:
                    add("cta_visible", vp, f"first Start-free button ends at {round(top['bottom'])}px, below the {d['innerHeight']}px fold")
                if vp == "phone" and top["h"] < 44:
                    add("tap_target", vp, f"button is {round(top['h'])}px tall")
            have = {(t["track"], t["tag"]) for t in d["tracks"]}
            for t, tag in sorted(want_tracks - have):
                add("tracking", "page", f'data-track="{t}" on a <{tag}> is missing')
            for i in d["imgs"]:
                if not i["ok"]:
                    add("images", vp, f"image {i['src']} did not load")
                if not i["alt"]:
                    add("images", "page", f"image {i['src']} has no alt text")
            for el in d["els"]:
                self._colors(el, add)
                if el["text"]:
                    fam = el["font"].split(",")[0].strip().strip("'\"").lower()
                    if fam not in self.fonts:
                        add("fonts", "page", f"<{el['tag']}> \"{el['text'][:40]}\" uses {fam}")
                    if el["tag"] in ("h1", "h2", "h3") and fam != self.brand["fonts"]["headings"].lower():
                        add("fonts", "page", f"<{el['tag']}> heading uses {fam}, not {self.brand['fonts']['headings']}")
                    self._contrast(el, vp, add)
            if vp == "desktop":
                self._text(d, add)
                if not d["footer"] or "© 2026 Penwick" not in d["footer"]["text"] or not d["footer"]["privacy"]:
                    add("footer", "page", "footer, copyright line or privacy link missing")
        return rep

    def _colors(self, el, add):
        cands = []
        if el["text"]:
            cands.append(("text", el["color"]))
        cands.append(("background", el["bg"]))
        cands += [("border", b) for b in el["borders"]]
        if el["fill"]:
            cands.append(("fill", el["fill"]))
        if el["stroke"]:
            cands.append(("stroke", el["stroke"]))
        if el["bgimg"] and "gradient" in el["bgimg"]:
            cands += [("gradient", m) for m in re.findall(r"rgba?\([^)]+\)", el["bgimg"])]
        for kind, c in cands:
            if not c or c in ("none", "transparent"):
                continue
            rgb = _rgb(c)
            if rgb is None or rgb[3] == 0:
                continue
            if rgb[:3] not in self.palette:
                hx = "#%02x%02x%02x" % rgb[:3]
                where = el["text"][:30] or el["cls"] or el["tag"]
                add("palette", "page", f"{kind} {hx} on <{el['tag']}> \"{where}\"")

    def _contrast(self, el, vp, add):
        fg = _rgb(el["color"])
        if fg is None:
            return
        bgs = []
        for b in el["effbg"] or []:
            if "color" in b:
                bgs.append(_rgb(b["color"]))
            else:
                bgs += [_rgb(m) for m in re.findall(r"rgba?\([^)]+\)", b["grad"])]
        base = next((b for b in reversed(bgs) if b and b[3] >= 1), (255, 255, 255, 1))
        layers = [b for b in bgs if b]
        worst = None
        for b in layers:
            bg = _blend(b, base) if b[3] < 1 else b[:3]
            r = contrast(_blend(fg, bg), bg)
            worst = r if worst is None else min(worst, r)
        if worst is None:
            return
        large = el["size"] >= 24 or (el["size"] >= 18.66 and el["weight"] >= 700)
        need = 3.0 if large else 4.5
        if worst < need:
            add("contrast", vp, f"\"{el['text'][:40]}\" is {worst:.1f} to 1 (needs {need:g})")

    def _text(self, d, add):
        text = d["text"]
        # Step markers ("1", "2." alone on a line, or "1. " at the start of one) are labels, not claims.
        counted = "\n".join(re.sub(r"^\s*\d{1,2}\.?\s*$|^\s*\d{1,2}\.\s+", "", ln) for ln in text.split("\n"))
        for n in NUM.findall(counted):
            k = n.replace(",", "").rstrip(".")
            if k not in self.nums:
                i = text.find(n)
                add("claims", "page", f"number {n} is not in the approved facts (\"{text[max(0, i - 30): i + 30].strip()}\")")
        ok_quote = re.sub(r"\W+", " ", self.brand["approved_quote"]["text"]).strip().lower()
        for q in d["quotes"]:
            if re.sub(r"\W+", " ", q).strip().lower() != ok_quote:
                add("claims", "page", f"quote is not the approved customer quote (\"{q[:50]}\")")
        for m in BANNED.finditer(text):
            add("voice", "page", f"\"{m.group(0)}\" is on the banned list")
        if "!" in text:
            i = text.find("!")
            add("voice", "page", f"exclamation mark (\"{text[max(0, i - 30): i + 1].strip()}\")")
