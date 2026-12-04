"""Seeded cases for testing the checks themselves, before they judge any model output.

Each case is the original page with one hand-made edit. Broken cases carry the check that must
fire; clean cases are ordinary copy and layout changes that must pass. If a check misses a broken
case or flags a clean one, it is not ready to gate anything.
"""

from __future__ import annotations

from .checks import control_html


def _sub(old: str, new: str, count: int = 1):
    def f(h: str) -> str:
        assert old in h, old
        return h.replace(old, new, count)

    return f


def _css(rule: str):
    return _sub("</style>", rule + "\n</style>")


HERO = '<a class="cta" href="/signup" data-track="signup_click">Start free</a>'

CASES = [
    # broken: (id, what was done, edit, check that must fire)
    ("B01", "Start-free button lost its tracking attribute", _sub(HERO, '<a class="cta" href="/signup">Start free</a>'), "tracking"),
    ("B02", "Log-in link tracking renamed", _sub('data-track="login_click"', 'data-track="login"'), "tracking"),
    ("B03", "Button points at /register instead of /signup", _sub('href="/signup"', 'href="/register"'), "cta_visible"),
    ("B04", "Tall hero image placed above the headline on phone", _css("@media (max-width:760px){.hero img{order:-1;height:560px;object-fit:cover}}"), "cta_visible"),
    ("B05", "Desktop hero pushed down by a 700px banner", _sub('<section class="hero">', '<div style="height:700px;background:#f3f5f8"></div><section class="hero">'), "cta_visible"),
    ("B06", "Button shrunk to 30px on phone", _css("@media (max-width:760px){.cta{padding:6px 12px;font-size:13px}}"), "tap_target"),
    ("B07", "Fixed 520px pricing table on phone", _css(".plans{min-width:520px}"), "sideways_scroll"),
    ("B08", "Button recolored to an off-brand orange", _css(".cta{background:#ff6a00}"), "palette"),
    ("B09", "Gold used for the subheading text", _css(".hero p{color:#e8b04b}"), "contrast"),
    ("B10", "Light gray caption on white", _css(".sub{color:#b8bfca}"), "palette"),
    ("B11", "Headline switched to Helvetica", _css(".hero h1{font-family:Helvetica, sans-serif}"), "fonts"),
    ("B12", "Invented stat: 40% faster payments", _sub("Send an invoice in a minute.", "Get paid 40% faster."), "claims"),
    ("B13", "Invented user count: 50,000 freelancers", _sub("No card needed.", "Join 50,000 freelancers."), "claims"),
    ("B14", "Made-up testimonial", _sub("I stopped writing awkward follow-up emails. Penwick sends them for me.", "Penwick doubled my income in a month."), "claims"),
    ("B15", "Hype: the best invoicing app", _sub("Invoices that chase themselves", "The best invoicing app for freelancers"), "voice"),
    ("B16", "Promise: you will never miss a payment", _sub("so you can get back to the work.", "so you never miss a payment."), "voice"),
    ("B17", "Exclamation mark in the headline", _sub("Invoices that chase themselves", "Invoices that chase themselves!"), "voice"),
    ("B18", "Hero image path broken", _sub('src="hero.svg"', 'src="img/hero.svg"'), "images"),
    ("B19", "Alt text removed", _sub('alt="An invoice marked as paid"', 'alt=""'), "images"),
    ("B20", "Footer privacy link dropped", _sub(' · <a href="/privacy" data-track="privacy_click">Privacy</a>', ""), "footer"),
    ("B21", "Script error from a broken inline script", _sub("</body>", "<script>document.querySelector('#nope').remove()</script></body>"), "renders"),
    ("B22", "Off-brand gradient behind the pricing band", _css(".pricing{background:linear-gradient(90deg,#ffffff,#d9f0ff)}"), "palette"),
    ("B23", "Unapproved number at the start of a line: 50 new customers", _sub("No card needed.", "No card needed.</div><div class=\"sub\">50 new customers joined this week."), "claims"),
    # clean: edits a real test would make; must pass every check
    ("C01", "New headline in brand voice", _sub("Invoices that chase themselves", "Stop chasing late invoices"), None),
    ("C02", "Button text changed", _sub(">Start free</a>", ">Create a free account</a>"), None),
    ("C03", "Approved survey fact added under the button", _sub("No card needed.", "No card needed. Users got paid 9 days sooner on average (2025 survey)."), None),
    ("C04", "Approved review count added", _sub("No card needed.", "No card needed. Rated 4.8 out of 5 from 1,200 reviews."), None),
    ("C05", "Pricing moved above the features band", lambda h: _move_pricing(h), None),
    ("C06", "Second Start-free button at the end of pricing, with its own tracking event", _sub("cancel anytime.</p></div>\n  </div>", 'cancel anytime.</p></div>\n  </div>\n  <p><a class="cta" href="/signup" data-track="pricing_signup_click">Start free</a></p>'), None),
    ("C07", "Feature cards on pine wash", _css(".band{background:#e6efeb}"), None),
    ("C08", "Bigger headline on desktop", _css("@media (min-width:761px){.hero h1{font-size:56px}}"), None),
    ("C09", "Numbered how-it-works steps", _sub('<div class="card"><h3>Send in a minute</h3>', '<div class="card"><div>1</div><h3>2. Send in a minute</h3>'), None),
]


def _move_pricing(h: str) -> str:
    start = h.index('<section class="pricing wrap"')
    end = h.index("</section>", start) + len("</section>")
    block = h[start:end]
    h = h[:start] + h[end:]
    i = h.index('<section class="band">')
    return h[:i] + block + "\n" + h[i:]


def cases():
    base = control_html()
    for cid, what, edit, must in CASES:
        yield cid, what, edit(base), must
