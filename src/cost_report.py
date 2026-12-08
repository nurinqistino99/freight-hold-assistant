"""Part I: measured tokens and cost from the trace log (logs/llm_calls.jsonl). Prints numbers only, no prompts.
Run:  python src/cost_report.py"""
import json
from collections import defaultdict
from config import PROJECT_DIR, settings

LOG = PROJECT_DIR / "logs" / "llm_calls.jsonl"
by_prompt = defaultdict(lambda: {"calls": 0, "cached": 0, "in": 0, "out": 0, "usd": 0.0})
if LOG.exists():
    for line in LOG.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if "error" in (e.get("result") or {}):
            continue                                   # failed calls used no tokens: leave them out of the average
        s = by_prompt[e.get("prompt_version", "?")]
        s["calls"] += 1
        s["cached"] += 1 if e.get("cached") else 0
        s["in"] += e.get("tokens_in", 0); s["out"] += e.get("tokens_out", 0); s["usd"] += e.get("cost_usd", 0)
print(f"Model: {settings.ai_model}  price per 1M tokens USD in {settings.ai_price_in_per_m} / out {settings.ai_price_out_per_m}")
print("| Prompt | Calls | Cached | Avg tokens in | Avg tokens out | Avg USD per call |")
print("| --- | --- | --- | --- | --- | --- |")
for p, s in by_prompt.items():
    paid = max(s["calls"] - s["cached"], 1)
    print(f"| {p} | {s['calls']} | {s['cached']} | {s['in'] // paid} | {s['out'] // paid} | {s['usd'] / paid:.6f} |")
if not by_prompt:
    print("No calls logged yet.")