"""Part 8/10: the ONLY place that talks to the AI model (OpenAI-compatible: OpenAI, Gemini, Ollama).

Harness features (README section 6):
  * timeout and retries with back-off; a clear error when the model is slow or down
  * rate limit per hour and a daily cost cap (from .env)
  * cache: the same masked prompt is answered from data/llm_cache, not paid for twice
  * leak check: the gateway's final check runs on every prompt BEFORE it leaves this computer
  * trace: every call is logged to logs/llm_calls.jsonl with prompt version, tokens and cost
    (the logged text is the masked prompt, so the log holds no personal data)
"""
import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from config import PROJECT_DIR, settings

CACHE = settings.data_dir / "llm_cache"
LOG = PROJECT_DIR / "logs" / "llm_calls.jsonl"


class LLMUnavailable(Exception):
    """No key, rate limit, cost cap, timeout or server error: the caller falls back to a manual reply."""


def _usage_today() -> tuple[int, float]:
    """(calls in the last hour, cost today in USD) from the trace log."""
    if not LOG.exists():
        return 0, 0.0
    now, calls, cost = datetime.now(timezone.utc), 0, 0.0
    for line in LOG.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        at = datetime.fromisoformat(entry["at"])
        if entry.get("cached") or "error" in (entry.get("result") or {}):
            continue                                       # only successful paid calls count towards the limit
        if (now - at).total_seconds() < 3600:
            calls += 1
        if at.date() == now.date():
            cost += entry.get("cost_usd", 0)
    return calls, cost


def chat_json(system: str, user: str, prompt_version: str, gateway=None, ticket_id=None) -> dict:
    """Send a masked prompt, get a JSON object back. Raises LLMUnavailable."""
    if gateway is not None:
        gateway.assert_clean(system + "\n" + user)       # last check: nothing personal leaves
    key = hashlib.sha256(f"{settings.ai_model}|{system}|{user}".encode()).hexdigest()
    cached = CACHE / f"{key}.json"
    if cached.exists():
        result = json.loads(cached.read_text(encoding="utf-8"))
        _trace(prompt_version, ticket_id, user, result, 0, 0, cached=True)
        return result
    if not settings.ai_api_key:
        raise LLMUnavailable("no AI_API_KEY set")
    calls, cost = _usage_today()
    if calls >= settings.ai_rate_per_hour:
        raise LLMUnavailable(f"rate limit reached ({settings.ai_rate_per_hour} calls per hour)")
    if cost >= settings.ai_daily_cap_usd:
        raise LLMUnavailable(f"daily cost cap reached (USD {settings.ai_daily_cap_usd})")

    payload = {"model": settings.ai_model, "temperature": 0, "response_format": {"type": "json_object"},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    last_error = ""
    for attempt in range(3):                                # retries with back-off: 0 s, 2 s, 4 s
        if attempt:
            time.sleep(2 * attempt)
        request = urllib.request.Request(settings.ai_base_url.rstrip("/") + "/chat/completions",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": f"Bearer {settings.ai_api_key}"})
        try:
            with urllib.request.urlopen(request, timeout=settings.ai_timeout_ms / 1000) as response:
                data = json.loads(response.read())
            content = data["choices"][0]["message"]["content"]
            result = json.loads(content[content.find("{"):content.rfind("}") + 1])
            usage = data.get("usage", {})
            tokens_in, tokens_out = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
            CACHE.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(result), encoding="utf-8")
            _trace(prompt_version, ticket_id, user, result, tokens_in, tokens_out)
            return result
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="ignore")[:300]     # the provider's error text (no personal data)
            last_error = f"HTTP {exc.code}: {detail}"
            # Some models refuse temperature 0 or JSON mode (HTTP 400): drop that setting and try again
            if exc.code == 400 and "temperature" in detail and "temperature" in payload:
                payload.pop("temperature"); continue
            if exc.code == 400 and "response_format" in detail and "response_format" in payload:
                payload.pop("response_format"); continue
            if exc.code in (400, 401, 403, 404):           # will not get better by retrying
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
            last_error = type(exc).__name__
    _trace(prompt_version, ticket_id, user, {"error": last_error}, 0, 0)
    raise LLMUnavailable(f"model call failed: {last_error}")


def _trace(prompt_version, ticket_id, prompt, result, tokens_in, tokens_out, cached=False) -> None:
    cost = tokens_in / 1e6 * settings.ai_price_in_per_m + tokens_out / 1e6 * settings.ai_price_out_per_m
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "model": settings.ai_model,
                                 "prompt_version": prompt_version, "ticket_id": ticket_id, "cached": cached,
                                 "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": round(cost, 6),
                                 "prompt_masked": prompt, "result": result}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    # Quick check of the AI settings with a harmless prompt:  python src/llm.py
    print("model:", settings.ai_model, " base:", settings.ai_base_url)
    try:
        print(chat_json("Reply with JSON only.", 'Return {"ok": true}', "ping_v1"))
    except LLMUnavailable as exc:
        print("FAILED:", exc)