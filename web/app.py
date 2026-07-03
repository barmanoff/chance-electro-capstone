"""Mini web UI for the Chance Electro AI Project Advisor.

A Starlette app that is itself an A2A client to the three agent servers. It mirrors
the estimator wizard: describe the object -> analyst asks questions -> build the
estimate -> documents + margin.

  POST /questions — napkin/text -> analyst once -> draft project + gaps (the quiz)
  POST /build     — napkin/text + answers -> analyst(refine) + docfactory ∥ profitability
  POST /recompute — project + sandbox -> economics (deterministic; instant; the sliders)
  POST /analyze   — one-shot (kept for the CLI-parity flow): napkin -> everything

Run the three agents first (serve.py), then `uvicorn web.app:app --port 8080`.
The web.sh launcher does both.
"""
import asyncio
import base64
import json
import os
import pathlib
import sys
import time

import httpx
from a2a.types import DataPart, Part
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.routing import Mount, Route

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from guardrails import (  # noqa: E402
    GUARDRAIL_SIGNATURE,
    GuardrailError,
    audit_snapshot,
    guard_demo_payload,
    looks_like_guardrail,
)
from office import extract_office  # noqa: E402
from orchestrator import PORTS, _parts_from, call, connect  # noqa: E402


def _guardrail_detail(exc) -> str:
    return str(exc).split(GUARDRAIL_SIGNATURE, 1)[-1].strip().lstrip(":").strip()


async def _on_guardrail(request, exc):
    """A guardrail refusal is a bad request, not a server error — return a clean 400."""
    return JSONResponse({"error": "Request rejected by a safety guardrail",
                         "detail": _guardrail_detail(exc)}, status_code=400)


async def _on_runtime(request, exc):
    """Agent errors arrive wrapped as RuntimeError; a guardrail one is a 400, else a 500."""
    if looks_like_guardrail(exc):
        return await _on_guardrail(request, exc)
    return JSONResponse({"error": "Internal error"}, status_code=500)

_INDEX = pathlib.Path(__file__).parent / "index.html"
_DEMOS = pathlib.Path(__file__).parent.parent / "data" / "demos.json"


async def index(request):
    return HTMLResponse(_INDEX.read_text())


def _read_demos() -> list[dict]:
    try:
        return json.loads(_DEMOS.read_text()).get("demos", [])
    except Exception:
        return []


async def demos(request):
    """Ready-made demo projects — loaded into the UI without calling Claude (zero tokens)."""
    if request.method == "POST":
        raw = await request.body()
        guard_demo_payload(len(raw))  # unauthenticated disk write — size-capped
        body = json.loads(raw)
        items = _read_demos()
        demo = {
            "id": "saved-" + str(int(time.time())),
            "client": (body.get("client") or "Client").strip(),
            "clientAddress": (body.get("clientAddress") or "").strip(),
            "project": (body.get("project") or "Project").strip(),
            "jobAddress": (body.get("jobAddress") or "").strip(),
            "draft": body.get("draft") or {},
            "lines": body.get("lines") or [],
            "desc": (body.get("desc") or "").strip(),
            "gaps": body.get("gaps") or [],
            "quiz": body.get("quiz") or {},
        }
        items.append(demo)
        _DEMOS.write_text(json.dumps({"demos": items}, ensure_ascii=False, indent=2))
        return JSONResponse({"ok": True, "demo": demo})
    return JSONResponse({"demos": _read_demos()})


async def analyze(request):
    form = await request.form()
    text = (form.get("text") or "").strip() or None
    answers = (form.get("answers") or "").strip() or None
    napkin = form.get("napkin")

    base_data: dict = {}
    if napkin is not None and hasattr(napkin, "read"):
        raw = await napkin.read()
        if raw:
            base_data["image_base64"] = base64.standard_b64encode(raw).decode()
            fn = (getattr(napkin, "filename", "") or "").lower()
            base_data["media_type"] = "image/png" if fn.endswith(".png") else "image/jpeg"

    async with httpx.AsyncClient(timeout=300) as http:
        analyst = await connect(http, PORTS["analyst"])
        # Analyst + one quiz round (web supplies answers as a text blob).
        project = await call(analyst, _parts_from(base_data, text))
        if answers and not project.get("ready") and project.get("gaps"):
            refine = {**base_data, "previous_project": project, "answers": answers}
            project = await call(analyst, _parts_from(refine, text))

        document_factory = await connect(http, PORTS["document_factory"])
        profitability = await connect(http, PORTS["profitability"])
        documents = await call(document_factory, [Part(root=DataPart(data=project))])
        economics = await call(profitability, [Part(root=DataPart(data=project))])

    return JSONResponse({"project": project, "documents": documents, "economics": economics})


def _base_data(body: dict) -> dict:
    """The uploaded object (napkin image OR project PDF), base64 in a JSON body."""
    base_data: dict = {}
    if body.get("image_base64"):
        base_data["image_base64"] = body["image_base64"]
        base_data["media_type"] = body.get("media_type") or "image/jpeg"
    elif body.get("pdf_base64"):
        base_data["pdf_base64"] = body["pdf_base64"]
    return base_data


def _merge_office(body: dict, text: str | None) -> str | None:
    """DOCX/XLSX aren't read natively by Claude — extract their text and fold it
    into the object description so the analyst reads it like a typed input."""
    ob = body.get("office_base64")
    if not ob:
        return text
    try:
        extracted = extract_office(ob, body.get("office_kind") or "docx")
    except Exception:
        extracted = ""
    if not extracted:
        return text
    name = body.get("office_name") or f"{body.get('office_kind', 'office')} document"
    return ((text + "\n\n") if text else "") + f"=== Document: {name} ===\n" + extracted


async def questions(request):
    """Step 1 — run the analyst once and return the draft project + its gaps (the quiz)."""
    body = await request.json()
    text = _merge_office(body, (body.get("text") or "").strip() or None)
    base_data = _base_data(body)
    async with httpx.AsyncClient(timeout=300) as http:
        analyst = await connect(http, PORTS["analyst"])
        project = await call(analyst, _parts_from(base_data, text))
    return JSONResponse({
        "project": project,
        "gaps": project.get("gaps", []),
        "ready": project.get("ready", False),
    })


async def build(request):
    """Step 2 — refine with the answers (if any), then documents ∥ profitability in parallel."""
    body = await request.json()
    text = _merge_office(body, (body.get("text") or "").strip() or None)
    answers = (body.get("answers") or "").strip() or None
    previous = body.get("previous_project")
    base_data = _base_data(body)

    async with httpx.AsyncClient(timeout=300) as http:
        analyst = await connect(http, PORTS["analyst"])
        if previous and answers and previous.get("gaps"):
            refine = {**base_data, "previous_project": previous, "answers": answers}
            project = await call(analyst, _parts_from(refine, text))
        elif previous:
            project = previous  # already ready — no extra Claude call
        else:
            project = await call(analyst, _parts_from(base_data, text))

        document_factory = await connect(http, PORTS["document_factory"])
        profitability = await connect(http, PORTS["profitability"])
        documents, economics = await asyncio.gather(
            call(document_factory, [Part(root=DataPart(data=project))]),
            call(profitability, [Part(root=DataPart(data=project))]),
        )

    return JSONResponse({"project": project, "documents": documents, "economics": economics})


# Claude Opus 4.8 API pricing, USD per 1M tokens (env-overridable if the model changes).
USD_PER_MTOK_IN = float(os.environ.get("CAPSTONE_USD_PER_MTOK_IN", "5"))
USD_PER_MTOK_OUT = float(os.environ.get("CAPSTONE_USD_PER_MTOK_OUT", "25"))


async def ops(request):
    """AgentOps observability — aggregate each agent's per-process LLM budget and
    guardrail audit trail (the spend lives in the agent processes, not here), plus
    an approximate cost so the UI can show what a run costs."""
    agents = {}
    async with httpx.AsyncClient(timeout=5) as http:
        for name, port in PORTS.items():
            try:
                agents[name] = (await http.get(f"http://localhost:{port}/ops")).json()
            except Exception:
                agents[name] = {"error": "unreachable"}
    calls = sum(a.get("budget", {}).get("calls", 0) for a in agents.values())
    tokens_in = sum(a.get("budget", {}).get("input_tokens", 0) for a in agents.values())
    tokens_out = sum(a.get("budget", {}).get("output_tokens", 0) for a in agents.values())
    events = sum(len(a.get("guardrail_events", [])) for a in agents.values()) + len(audit_snapshot())
    return JSONResponse({
        "agents": agents,
        "web": {"guardrail_events": audit_snapshot()},
        "totals": {
            "llm_calls": calls,
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "total_tokens": tokens_in + tokens_out,
            "guardrail_events": events,
            "approx_cost_usd": round(tokens_in / 1e6 * USD_PER_MTOK_IN
                                     + tokens_out / 1e6 * USD_PER_MTOK_OUT, 4),
        },
    })


async def recompute(request):
    body = await request.json()
    project = body.get("project") or {}
    sandbox = body.get("sandbox") or {}
    data = {**project, "sandbox": sandbox}
    async with httpx.AsyncClient(timeout=30) as http:
        profitability = await connect(http, PORTS["profitability"])
        economics = await call(profitability, [Part(root=DataPart(data=data))])
    return JSONResponse(economics)


app = Starlette(
    routes=[
        Route("/", index),
        Mount("/vendor", StaticFiles(directory=str(pathlib.Path(__file__).parent / "vendor")), name="vendor"),
        Route("/demos", demos, methods=["GET", "POST"]),
        Route("/ops", ops, methods=["GET"]),
        Route("/questions", questions, methods=["POST"]),
        Route("/build", build, methods=["POST"]),
        Route("/analyze", analyze, methods=["POST"]),
        Route("/recompute", recompute, methods=["POST"]),
    ],
    exception_handlers={GuardrailError: _on_guardrail, RuntimeError: _on_runtime},
)
