"""In-app MCP client — the capstone agents call the Chance Electro pricing server
over the Model Context Protocol (streamable-http), the SAME protocol Claude Desktop
or any external MCP client would use.

This is what makes "the agent calls an MCP tool" literally true in the running
pipeline (not only in the standalone mcp_demo): Document Factory prices the proposal
by calling `price_estimate`, Profitability calls `compute_margin`, the Analyst reads
the nomenclature and load categories from the server. The price/economics engine is a
service behind the protocol, not a module the agents import — so it can be versioned,
swapped, or shared with other clients independently of the agents.
"""
from __future__ import annotations

import json
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

MCP_URL = os.environ.get("CAPSTONE_MCP_URL", "http://127.0.0.1:8004/mcp")


def _unwrap(result):
    """Return the tool's dict/list from a CallToolResult (structured or JSON text)."""
    sc = getattr(result, "structuredContent", None)
    if sc:
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    for block in result.content:
        if getattr(block, "type", None) == "text":
            try:
                return json.loads(block.text)
            except json.JSONDecodeError:
                return block.text
    return None


async def call_tool(name: str, arguments: dict):
    """Open an MCP session to the pricing server, call one tool, return its result.

    A fresh session per call keeps the agents stateless; the server is expected to be
    up alongside them (launched by run_all.sh / web.sh). No local fallback — the whole
    point is that the pricing really flows through MCP.
    """
    async with streamablehttp_client(MCP_URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return _unwrap(await session.call_tool(name, arguments))
