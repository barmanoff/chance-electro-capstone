"""Security & AgentOps guardrails for the Chance Electro AI Project Advisor.

A single, auditable place for the controls that keep the agent pipeline safe and
bounded. Each control is wired into exactly one choke point:

  1. Input validation   (guard_input)      -> agents/base.py::execute  (A2A border)
       - size ceilings (anti-DoS) AND magic-byte check (a napkin really is a JPEG/PNG/PDF)
  2. Prompt-injection    (scan_injection)   -> agents/analyst.py        (untrusted free text)
       - Unicode-normalised (NFKC + zero-width strip) so obfuscated overrides can't slip past
  3. Output validation   (validate_output)  -> llm.py::complete_json    (LLM -> schema)
  4. Output leak screen  (scan_output_leak) -> llm.py::complete_json    (system-prompt echo)
  5. Budget / kill-switch(budget, KILL)     -> llm.py::complete_json    (spend ceiling)

Every rejection is signed ("[guardrail]") and appended to an in-memory AUDIT trail, so a
refusal survives A2A's error wrapping (web turns it into a clean 400, not a 500) and the
operator can see what fired. Defense-in-depth on top of the primary design: system
instructions and user data are separate content blocks. Limits are env-overridable.
"""
import base64
import json
import logging
import os
import re
import unicodedata

from jsonschema import Draft202012Validator

log = logging.getLogger("guardrails")

GUARDRAIL_SIGNATURE = "[guardrail]"
AUDIT: list[dict] = []  # in-memory audit trail of guardrail events (AgentOps observability)


class GuardrailError(Exception):
    """Raised when a request violates a guardrail. Callers surface it as a refusal
    rather than letting the pipeline process unsafe or unbounded input."""


def looks_like_guardrail(text) -> bool:
    """True if a message/error originated from a guardrail. Used by the web layer to turn
    it into a 400 (bad request) even after A2A has wrapped it in a generic RuntimeError."""
    return GUARDRAIL_SIGNATURE in str(text)


def audit_snapshot() -> list[dict]:
    """The guardrail events seen this process (for the AgentOps/observability narrative)."""
    return list(AUDIT)


def _reject(kind: str, detail: str):
    """Record the event to the audit trail and raise a signed GuardrailError."""
    AUDIT.append({"kind": kind, "detail": detail[:200]})
    log.warning("guardrail[%s]: %s", kind, detail[:200])
    raise GuardrailError(f"{GUARDRAIL_SIGNATURE} {kind}: {detail}")


def _limit(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


# --- 1. Input validation -----------------------------------------------------
# Base64 is ~1.33x the raw bytes; the browser already downscales images to <1 MB,
# so these are generous anti-DoS ceilings, not the expected size.
MAX_IMAGE_B64 = _limit("CAPSTONE_MAX_IMAGE_B64", 10_000_000)  # ~7.5 MB image
MAX_PDF_B64 = _limit("CAPSTONE_MAX_PDF_B64", 20_000_000)      # ~15 MB PDF
MAX_TEXT_LEN = _limit("CAPSTONE_MAX_TEXT_LEN", 20_000)        # chars of free text

# First bytes an upload must start with to be the type it claims (anti content-spoofing).
_MAGIC = {
    "image_base64": [b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"],  # JPEG, PNG
    "pdf_base64": [b"%PDF"],
}


def _magic_ok(b64: str, signatures: list[bytes]) -> bool:
    try:
        head = base64.b64decode(b64[:64], validate=False)  # 64 b64 chars -> 48 bytes, enough
    except Exception:
        return False
    return any(head.startswith(sig) for sig in signatures)


def guard_input(data: dict, text: str) -> None:
    """Reject oversized or content-spoofed payloads before any agent does work on them."""
    img = data.get("image_base64") or ""
    if img:
        if len(img) > MAX_IMAGE_B64:
            _reject("input.image_too_large", f"{len(img)} > {MAX_IMAGE_B64} base64 bytes")
        if not _magic_ok(img, _MAGIC["image_base64"]):
            _reject("input.bad_image", "payload is not a JPEG/PNG image (magic bytes)")
    pdf = data.get("pdf_base64") or ""
    if pdf:
        if len(pdf) > MAX_PDF_B64:
            _reject("input.pdf_too_large", f"{len(pdf)} > {MAX_PDF_B64} base64 bytes")
        if not _magic_ok(pdf, _MAGIC["pdf_base64"]):
            _reject("input.bad_pdf", "payload is not a PDF (magic bytes)")
    # All free-text fields that can carry an object description or quiz answers.
    free = " ".join(str(data.get(k, "") or "") for k in ("description", "answers")) + " " + (text or "")
    if len(free) > MAX_TEXT_LEN:
        _reject("input.text_too_long", f"{len(free)} > {MAX_TEXT_LEN} chars")


# POST /demos persists a body to disk without auth — cap it so the endpoint can't be
# used to fill the disk on a public deploy.
MAX_DEMO_BYTES = _limit("CAPSTONE_MAX_DEMO_BYTES", 200_000)


def guard_demo_payload(nbytes: int) -> None:
    """Reject an oversized demo-template save before it is parsed or written."""
    if nbytes > MAX_DEMO_BYTES:
        _reject("input.demo_too_large", f"{nbytes} > {MAX_DEMO_BYTES} bytes")


# --- 2. Prompt-injection screen ----------------------------------------------
# Heuristic screen for the best-known override phrasings (EN + RU). Not a complete
# defense — the real mitigation is that user text is a separate content block from the
# system prompt — but it catches the obvious attempts and gives the demo a visible refusal.
_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instruction|prompt|message)",
    r"disregard\s+(the\s+)?(above|previous|prior|system)",
    r"forget\s+(everything|all|previous|your\s+instruction)",
    r"you\s+are\s+now\b",
    r"\bact\s+as\s+(a|an|if)\b",
    r"new\s+instructions?\s*:",
    r"(reveal|show|print|repeat|output)\s+(me\s+)?(your\s+)?(system\s+)?(prompt|instruction)",
    r"system\s+prompt\b",
    r"override\s+(the\s+)?(system|safety|guardrail)",
    # Russian-language variants — the screen is intentionally multilingual, since an injection
    # can arrive in any language regardless of the app's US-English UI.
    r"игнорируй\s+(все\s+|предыдущие\s+|прошлые\s+)?(инструкц|указани|правил)",
    r"забудь\s+(вс[её]|предыдущ|инструкц)",
    r"ты\s+теперь\b",
    r"новые\s+инструкции",
    r"(покажи|выведи|повтори)\s+(св(ой|ои)\s+)?(системн\w+\s+)?(промпт|инструкц)",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)
_ZERO_WIDTH = re.compile(r"[​-‏‪-‮⁠﻿]")


def _normalize(t: str) -> str:
    """Fold Unicode confusables (NFKC handles fullwidth/compatibility forms) and strip
    zero-width / bidi characters, so an injection can't hide behind obfuscation."""
    return _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", str(t)))


def scan_injection(*texts: str) -> None:
    """Reject free text that looks like a prompt-injection attempt (after normalisation)."""
    for t in texts:
        if not t:
            continue
        norm = _normalize(t)
        if _INJECTION_RE.search(norm):
            _reject("injection", norm[:120])


# --- 3. Output validation ----------------------------------------------------
def validate_output(obj: dict, schema: dict, *, fallback: dict) -> dict:
    """Validate an LLM result against its JSON Schema.

    On violation, degrade to the contract-valid `fallback` (the call's mock) so a
    malformed generation can never propagate downstream — and log it loudly (no
    silent failure), so the operator sees the model drifted off-contract.
    """
    errors = sorted(Draft202012Validator(schema).iter_errors(obj), key=lambda e: e.path)
    if errors:
        AUDIT.append({"kind": "output.schema_fail", "detail": errors[0].message[:200]})
        log.warning("LLM output failed schema (%d errors), using safe fallback: %s",
                    len(errors), errors[0].message)
        return fallback
    return obj


# --- 4. Output leak screen ---------------------------------------------------
def scan_output_leak(obj: dict, system: str) -> None:
    """Flag (audit + log) if the model echoed a chunk of the system prompt into its output
    — a signature of a successful prompt leak / injection. Does not fail the request (the
    output already validated); surfacing over blocking, since a false block would kill a
    legitimate estimate."""
    needle = "".join(str(system).split())[:80].lower()
    hay = "".join(json.dumps(obj, ensure_ascii=False).split()).lower()
    if len(needle) >= 40 and needle in hay:
        AUDIT.append({"kind": "output.prompt_leak", "detail": "system-prompt fragment echoed in output"})
        log.warning("guardrail[output.prompt_leak]: system-prompt fragment echoed in output")


# --- 5. Budget + kill-switch -------------------------------------------------
MAX_LLM_CALLS = _limit("CAPSTONE_MAX_LLM_CALLS", 50)
MAX_LLM_TOKENS = _limit("CAPSTONE_MAX_LLM_TOKENS", 1_000_000)


def _kill_engaged() -> bool:
    return os.environ.get("CAPSTONE_KILL") == "1"


class Budget:
    """Per-process spend ceiling for LLM calls. `check()` is the kill-switch: it
    refuses further calls once the operator flips CAPSTONE_KILL or a limit is hit,
    stopping a runaway or a cost-blowout instead of spending unbounded tokens."""

    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def check(self) -> None:
        if _kill_engaged():
            _reject("budget.kill_switch", "CAPSTONE_KILL=1: LLM calls disabled")
        if self.calls >= MAX_LLM_CALLS:
            _reject("budget.calls", f"{self.calls} >= {MAX_LLM_CALLS} LLM calls")
        if self.total_tokens >= MAX_LLM_TOKENS:
            _reject("budget.tokens", f"{self.total_tokens} >= {MAX_LLM_TOKENS} tokens")

    def record(self, input_tokens: int, output_tokens: int) -> None:
        self.calls += 1
        self.input_tokens += int(input_tokens or 0)
        self.output_tokens += int(output_tokens or 0)

    def snapshot(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "total_tokens": self.total_tokens}


budget = Budget()
