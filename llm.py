"""Thin Claude wrapper for the capstone agents.

- Default model: claude-opus-4-8 (latest Opus).
- CAPSTONE_MOCK=1 short-circuits every call to a deterministic mock, so the A2A
  pipeline can be verified end-to-end without spending tokens or needing an image.
- API key is loaded from ~/.env if not already in the environment.

Hardening note: this uses prompt-instructed JSON for SDK-version robustness.
To make the JSON contract enforced rather than instructed, switch to
output_config={"format": {"type": "json_schema", "schema": schema}}.
"""
import json
import os
import pathlib

import anthropic

from guardrails import budget, scan_output_leak, validate_output

MOCK = os.environ.get("CAPSTONE_MOCK") == "1"
MODEL = "claude-opus-4-8"

_client = None


def _load_env() -> None:
    if "ANTHROPIC_API_KEY" in os.environ:
        return
    # Project-local .env (capstone/.env) wins over the shared ~/.env.
    candidates = [pathlib.Path(__file__).parent / ".env", pathlib.Path.home() / ".env"]
    for path in candidates:
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        if "ANTHROPIC_API_KEY" in os.environ:
            return


def _get_client() -> "anthropic.Anthropic":
    global _client
    if _client is None:
        _load_env()
        _client = anthropic.Anthropic()
    return _client


def complete_json(system: str, content, schema: dict, mock: dict) -> dict:
    """Return a JSON object from Claude (or `mock` when CAPSTONE_MOCK=1).

    `content` is either a string or a list of Anthropic content blocks (for vision).
    """
    if MOCK:
        return mock
    budget.check()  # kill-switch + spend ceiling, before we spend anything
    full_system = (
        system
        + "\n\nReturn ONLY one JSON object — no markdown, no prose — that conforms "
        + "to this JSON Schema:\n"
        + json.dumps(schema)
    )
    resp = _get_client().messages.create(
        model=MODEL,
        max_tokens=4096,
        system=full_system,
        messages=[{"role": "user", "content": content}],
    )
    budget.record(resp.usage.input_tokens, resp.usage.output_tokens)
    text = "".join(b.text for b in resp.content if b.type == "text")
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in model response: {text[:200]!r}")
    # Output validation + leak screen before anything reaches downstream agents.
    result = validate_output(json.loads(text[start : end + 1]), schema, fallback=mock)
    scan_output_leak(result, full_system)
    return result
