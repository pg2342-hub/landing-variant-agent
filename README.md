# landing-variant-agent

An agent that writes landing page test variants, renders each one in a real browser, checks it against a brand guide, and fixes what fails before a person reviews it.

Demo page: https://pranavgudise.dev/landing-variant-agent/

## How it works

1. **Ideas.** Claude reads the brand guide (`brand/brand.json`) and the live page (`brand/control.html`) and proposes 8 A/B test ideas.
2. **Variants.** Claude builds each idea as a full page. All 8 go out as one Message Batch.
3. **Checks (code, no model).** Each variant is opened in headless Chromium at 1440x900 and 390x844. `lva/checks.py` reads what the browser drew: sideways scroll, the Start-free button above the fold and 44px tall on phone, every tracking event kept, images loading with alt text, brand colors and fonts only, WCAG AA contrast, numbers and quotes that match the approved facts, voice rules, and the footer.
4. **Repair.** Failed variants go back to Claude with the exact failures, up to 2 rounds, again as one batch per round.
5. **Review queue.** Only variants that pass every check are queued for a person to approve. Anything still failing is held with its reasons.

The checks are tested on 32 seeded pages: 23 with one known defect each and 9 clean edits. Two of them, a numbered-steps clean case and a line that starts with an unapproved number, were added after the checker's one false flag in the live runs (`lva/seeded.py`, `scripts/checker_eval.py`).

## Run it

```
pip install -r requirements.txt
pytest -q                          # checks + 32 seeded pages
python scripts/checker_eval.py     # writes runs/checker_eval.json
python scripts/record.py --replay  # rebuild the run from recorded Claude calls, no API key
python scripts/record.py --replay --page-only
python scripts/build_demo.py      # screenshots + docs/index.html
python scripts/record.py           # live run (needs ANTHROPIC_API_KEY)
```

Penwick is a made-up company; its brand guide, facts and quote are invented for this demo.

## Results (two recorded runs, details on the demo page)

- **With the brand guide in the prompt:** 8 of 8 first drafts passed all 12 checks.
- **Page only** (the guide reaches Claude only through failed checks): 7 of 8 passed; one nav button was 38px tall on phone and one repair round fixed it. All 8 queued.
- **What the checks missed:** three page-only drafts passed but left notes for the reviewer, and two named real problems: an unapproved "free forever" promise, and a new button sharing the hero button's tracking event. Both are rules to add next.
- **The one false flag was the checker's:** numbered steps read as unapproved numbers. Fixed, added as a clean seeded case with a matching defect case, and every recorded draft re-checked.
- Both runs cost $0.69 for 16 variants (Message Batches plus prompt caching).
