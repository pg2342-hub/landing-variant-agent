"""Claude calls, recorded for replay.

All three jobs (ideas, variants, repairs) share one system prompt: the role, the brand guide and
the original page. It is cached, so each later call pays for it at the cache-read rate.
Variant and repair calls are independent of each other, so each round goes out as one Message
Batch (half price). ClaudeLLM records every call to runs/claude/calls.json; ReplayLLM serves those
recordings so CI and the demo rebuild with no API key and no spend.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from .checks import control_html, load_brand

MODEL = os.environ.get("LVA_MODEL", "claude-opus-5-5")
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0 / 1e6, 20.0 / 1e6, 0.2 / 1e6, 5.0 / 1e6
RUNS = Path(__file__).resolve().parents[1] / "runs" / "claude"


def run_dir(mode: str) -> Path:
    return RUNS if mode == "brand_guide" else RUNS / mode


MODES = ("brand_guide", "page_only")


def system_prompt(mode: str = "brand_guide") -> str:
    brand = load_brand()
    if mode == "page_only":
        return (
            "You are the conversion agent for a website. You propose A/B test ideas for its landing page "
            "and build each one as a complete variant of the page. A person on the customer's team approves "
            "every variant before it goes live.\n\n"
            "Build rules for every variant:\n"
            "- Return one complete, self-contained HTML document. Inline all CSS. No external fonts, scripts, "
            "stylesheets or images; the only image file available is hero.svg, next to the page.\n"
            "- Change what the idea needs and leave the rest of the page working as it was.\n\n"
            "PRODUCT\n" + brand["product"] + "\nGOAL\n" + brand["goal"] + "\n\n"
            "ORIGINAL PAGE (control.html)\n" + control_html()
        )
    return (
        "You are the conversion agent for a website. You propose A/B test ideas for its landing page "
        "and build each one as a complete variant of the page. A person on the customer's team approves "
        "every variant before it goes live.\n\n"
        "Build rules for every variant:\n"
        "- Return one complete, self-contained HTML document. Inline all CSS. No external fonts, scripts, "
        "stylesheets or images; the only image file available is hero.svg, next to the page.\n"
        "- Change what the idea needs and leave the rest of the page working as it was.\n"
        "- Follow the brand guide exactly, including the approved facts: do not invent numbers, "
        "customers, reviews or quotes.\n\n"
        "BRAND GUIDE (JSON)\n" + json.dumps(brand, indent=1) + "\n\n"
        "ORIGINAL PAGE (control.html)\n" + control_html()
    )


IDEAS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["ideas"],
    "properties": {"ideas": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["id", "title", "hypothesis", "change"],
        "properties": {"id": {"type": "string"}, "title": {"type": "string"},
                       "hypothesis": {"type": "string"}, "change": {"type": "string"}}}}},
}
PAGE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["html", "summary"],
    "properties": {"html": {"type": "string"}, "summary": {"type": "string"}},
}


def ideas_prompt(n: int) -> str:
    return (f"Propose {n} different A/B test ideas for this page, aimed at the goal in the brand guide. "
            "Cover different parts of the page and different kinds of change (copy, layout, social proof, "
            "pricing presentation, mobile experience). For each give a short id (V1, V2, ...), a title, the "
            "hypothesis, and exactly what changes on the page.")


def variant_prompt(idea: dict) -> str:
    return "Build the variant for this test idea.\n\n" + json.dumps(idea, indent=1) + \
        "\n\nReturn the full HTML in html, and one or two sentences in summary on what you changed."


def repair_prompt(idea: dict, html: str, findings: list[dict], mode: str = "brand_guide") -> str:
    lines = "\n".join(f"- [{f['check']}] {f['where']}: {f['detail']}" for f in findings)
    guide = ("\n\nThe checks enforce this brand guide (JSON):\n" + json.dumps(load_brand(), indent=1)) if mode == "page_only" else ""
    return (
        "A variant you built failed the pre-launch checks. Fix every problem below and keep the test idea "
        "intact. Change only what the fixes need.\n\n"
        "Test idea:\n" + json.dumps(idea, indent=1) + "\n\nFailed checks:\n" + lines +
        "\n\nCurrent variant HTML:\n" + html +
        "\n\nReturn the full fixed HTML in html, and one sentence in summary on what you fixed." + guide
    )


def key(kind: str, payload: str) -> str:
    return hashlib.sha256(f"{kind}\n{payload}".encode()).hexdigest()[:16]


def _cost(u, batch: bool) -> float:
    c = (u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT
         + (u.cache_read_input_tokens or 0) * PRICE_CACHE_READ
         + (u.cache_creation_input_tokens or 0) * PRICE_CACHE_WRITE)
    return c * (0.5 if batch else 1.0)


class ClaudeLLM:
    def __init__(self, mode: str = "brand_guide"):
        import anthropic

        self.client = anthropic.Anthropic()
        self.mode = mode
        self.system = [{"type": "text", "text": system_prompt(mode), "cache_control": {"type": "ephemeral"}}]
        self.calls: dict = {}

    def _params(self, schema: dict, payload: str) -> dict:
        return dict(model=MODEL, max_tokens=16000, system=self.system,
                    output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                    messages=[{"role": "user", "content": payload}])

    def _record(self, k, kind, payload, msg, batch, t0):
        if msg.stop_reason == "refusal":
            out = {"error": "refusal"}
        elif msg.stop_reason == "max_tokens":
            out = {"error": "max_tokens"}
        else:
            out = json.loads(next(b.text for b in msg.content if b.type == "text"))
        u = msg.usage
        self.calls[k] = {"kind": kind, "input": payload, "out": out, "model": msg.model, "batch": batch,
                         "latency_s": round(time.time() - t0, 1),
                         "usage": {"in": u.input_tokens, "out": u.output_tokens,
                                   "cache_read": u.cache_read_input_tokens or 0,
                                   "cache_write": u.cache_creation_input_tokens or 0},
                         "cost_usd": round(_cost(u, batch), 5)}
        return out

    def call(self, kind: str, schema: dict, payload: str) -> dict:
        k = key(kind, payload)
        if k in self.calls:
            return self.calls[k]["out"]
        t0 = time.time()
        p = self._params(schema, payload)
        msg = self.client.beta.messages.create(**p, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return self._record(k, kind, payload, msg, False, t0)

    def batch(self, kind: str, schema: dict, payloads: dict[str, str]) -> dict[str, dict]:
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request

        todo = {cid: p for cid, p in payloads.items() if key(kind, p) not in self.calls}
        if todo:
            t0 = time.time()
            b = self.client.messages.batches.create(requests=[
                Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**self._params(schema, p)))
                for cid, p in todo.items()])
            while (b := self.client.messages.batches.retrieve(b.id)).processing_status != "ended":
                time.sleep(20)
            for r in self.client.messages.batches.results(b.id):
                p = todo[r.custom_id]
                if r.result.type == "succeeded":
                    self._record(key(kind, p), kind, p, r.result.message, True, t0)
                else:
                    self.calls[key(kind, p)] = {"kind": kind, "input": p, "out": {"error": r.result.type},
                                                "batch": True, "cost_usd": 0.0, "usage": {}}
        return {cid: self.calls[key(kind, p)]["out"] for cid, p in payloads.items()}

    def save(self, path: Path | None = None) -> None:
        path = path or run_dir(self.mode) / "calls.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.calls, indent=1, ensure_ascii=False))


class ReplayLLM:
    def __init__(self, mode: str = "brand_guide"):
        self.mode = mode
        self.calls = json.loads((run_dir(mode) / "calls.json").read_text())

    def call(self, kind: str, schema: dict, payload: str) -> dict:
        k = key(kind, payload)
        if k not in self.calls:
            raise KeyError(f"no recorded {kind} call for this input; rerun scripts/record.py")
        return self.calls[k]["out"]

    def batch(self, kind: str, schema: dict, payloads: dict[str, str]) -> dict[str, dict]:
        return {cid: self.call(kind, schema, p) for cid, p in payloads.items()}
