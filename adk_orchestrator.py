"""ADK entry point — Google Agent Development Kit driving the Chance Electro pipeline.

Course concept: Agent / Multi-agent system (ADK), shown alongside A2A and MCP.

The three Chance Electro agents are plain A2A servers. This module wraps them in a
Google ADK agent so the SAME pipeline is also drivable from ADK — the Google
"MCP + ADK + A2A" pattern, demonstrated end to end:

  * ADK <-> MCP : an ADK `McpToolset` connects to our MCP pricing server and discovers
                  its 6 tools (list_operations, price_estimate, compute_margin, ...).
  * ADK <-> A2A : a custom ADK `BaseAgent` orchestrates the analyst -> (document_factory
                  || profitability) A2A pipeline and yields the verdict as an ADK Event.

It REUSES the running A2A agents unchanged (no rewrite of the working system) and needs
no API key under CAPSTONE_MOCK=1 — the ADK agent only relays, it runs no LLM of its own.
Our A2A transport stays on the pinned a2a-sdk; ADK is used for orchestration + MCP.

Run (agents must be up first):
    CAPSTONE_MOCK=1 python serve.py analyst 8001 &
    CAPSTONE_MOCK=1 python serve.py document_factory 8002 &
    CAPSTONE_MOCK=1 python serve.py profitability 8003 &
    CAPSTONE_MOCK=1 python mcp_server.py --http 8004 &
    python adk_orchestrator.py --text "2-room apartment, electric oven in the kitchen"
"""
import argparse
import asyncio
import os

import httpx
from a2a.types import DataPart, Part
from google.adk.agents import BaseAgent
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.genai import types

from orchestrator import PORTS, _parts_from, call, connect

MCP_URL = os.environ.get("CAPSTONE_MCP_URL", "http://127.0.0.1:8004/mcp")


async def discover_mcp_tools() -> list[str]:
    """ADK <-> MCP: an ADK McpToolset connects to our MCP pricing server, lists its tools."""
    toolset = McpToolset(connection_params=StreamableHTTPConnectionParams(url=MCP_URL))
    try:
        return [t.name for t in await toolset.get_tools()]
    finally:
        await toolset.close()


async def run_a2a_pipeline(text: str):
    """ADK <-> A2A: drive analyst -> (document_factory || profitability) over A2A, our client."""
    async with httpx.AsyncClient(timeout=180) as http:
        analyst = await connect(http, PORTS["analyst"])
        project = await call(analyst, _parts_from({}, text))
        df = await connect(http, PORTS["document_factory"])
        prof = await connect(http, PORTS["profitability"])
        documents, economics = await asyncio.gather(
            call(df, [Part(root=DataPart(data=project))]),
            call(prof, [Part(root=DataPart(data=project))]),
        )
    return project, documents, economics


class ChanceElectroADK(BaseAgent):
    """A Google ADK agent that orchestrates the Chance Electro A2A + MCP pipeline."""

    async def _run_async_impl(self, ctx):
        text = ""
        if ctx.user_content and ctx.user_content.parts:
            text = "".join(p.text for p in ctx.user_content.parts if getattr(p, "text", None))
        text = text.strip() or "2-room apartment, standard electrical fit-out."

        mcp_tools = await discover_mcp_tools()
        _project, documents, economics = await run_a2a_pipeline(text)

        proposal_total = documents.get("commercial_proposal", {}).get("total")
        cur = economics.get("currency", "")
        summary = (
            "ADK orchestrated the Chance Electro pipeline (keyless, mock).\n"
            f"  ADK<->MCP  : McpToolset discovered {len(mcp_tools)} pricing tools "
            f"[{', '.join(mcp_tools)}]\n"
            "  ADK<->A2A  : analyst -> document_factory || profitability\n"
            f"  Verdict    : {economics.get('recommendation')} | "
            f"revenue {economics.get('work_revenue')} {cur} | "
            f"margin {economics.get('margin_percent')}% | proposal total {proposal_total} {cur}"
        )
        yield Event(
            author=self.name,
            invocation_id=ctx.invocation_id,
            content=types.Content(role="model", parts=[types.Part(text=summary)]),
        )


async def main(text: str) -> None:
    agent = ChanceElectroADK(name="chance_electro_orchestrator")
    session_service = InMemorySessionService()
    runner = Runner(app_name="chance_electro_adk", agent=agent, session_service=session_service)
    await session_service.create_session(app_name="chance_electro_adk", user_id="estimator", session_id="s1")
    msg = types.Content(role="user", parts=[types.Part(text=text)])
    async for ev in runner.run_async(user_id="estimator", session_id="s1", new_message=msg):
        if ev.content and ev.content.parts:
            for p in ev.content.parts:
                if getattr(p, "text", None):
                    print(p.text)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default="2-room apartment, 6 sockets in the living room, electric oven in the kitchen.")
    asyncio.run(main(ap.parse_args().text))
