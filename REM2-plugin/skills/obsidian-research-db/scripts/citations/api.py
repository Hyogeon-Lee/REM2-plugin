"""Messages API client for cite_links.py: direct HTTPS calls, a cost ledger and a hard budget stop.

Settings are read from config.json beside this file (see references/citations.md of the skill):
  api_key_env   name of the environment variable that holds the API key (the key itself is never stored)
  workspace_id  sent as the anthropic-workspace-id header when not empty
  budget_usd    no new call starts once ledger.jsonl adds up to this amount
  usd_per_mtok  {model id: [input, output, cache read, cache write]} in USD per million tokens
"""
import functools
import json
import os
import pathlib
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
URL = "https://api.anthropic.com/v1/messages"
LEDGER = HERE / "ledger.jsonl"
_lock = threading.Lock()


@functools.lru_cache(maxsize=None)
def settings():
    """config.json, checked before the first call so that nothing is spent on a half-filled configuration."""
    cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    unpriced = [m for m in cfg["models"].values() if len(cfg["usd_per_mtok"].get(m, [])) != 4]
    problems = [text for bad, text in (
        (not os.environ.get(cfg["api_key_env"]), f"environment variable '{cfg['api_key_env']}' (api_key_env) is empty"),
        (cfg["budget_usd"] <= 0, "budget_usd is not set"),
        (not cfg["domain"], "domain is empty"),
        (unpriced, f"usd_per_mtok needs [input, output, cache read, cache write] for {unpriced}"),
    ) if bad]
    if problems:
        sys.exit("_citations/config.json:\n  " + "\n  ".join(problems))
    return cfg


def spent():
    if not LEDGER.exists():
        return 0.0
    return sum(json.loads(line)["usd"] for line in LEDGER.read_text(encoding="utf-8").splitlines() if line.strip())


def cost(rates, usage):
    """USD of one call: every token class of the usage block times its price per million tokens."""
    classes = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return sum(usage.get(k, 0) * r for k, r in zip(classes, rates)) / 1e6


def call(model, system, user, max_tokens=16000, effort="high", tag=""):
    """One Messages API request. Returns (text of the answer, full response) and appends the cost to the ledger."""
    cfg = settings()
    with _lock:
        if spent() >= cfg["budget_usd"]:
            raise RuntimeError(f"budget_usd {cfg['budget_usd']} reached")
    if isinstance(system, str) and len(system) > 8000:  # cache the long shared prefix (instructions + catalog)
        system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    body = {"model": model, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}], "thinking": {"type": "adaptive"}}
    if effort:
        body["output_config"] = {"effort": effort}
    headers = {"x-api-key": os.environ[cfg["api_key_env"]], "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    if cfg["workspace_id"]:
        headers["anthropic-workspace-id"] = cfg["workspace_id"]
    req = urllib.request.Request(URL, json.dumps(body).encode(), method="POST", headers=headers)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                res = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 529) and attempt < 5:
                time.sleep(10 * 2 ** attempt)
                continue
            raise RuntimeError(f"HTTP {e.code}: {msg}")
    usd = cost(cfg["usd_per_mtok"][model], res["usage"])
    with _lock, LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.time(), "tag": tag, "model": model, "usage": res["usage"], "usd": usd}) + "\n")
    text = "".join(b.get("text", "") for b in res["content"] if b["type"] == "text")
    return text, res
