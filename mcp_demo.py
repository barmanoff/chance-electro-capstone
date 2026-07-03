"""Live proof that the pricing MCP server works over the protocol.

Spawns mcp_server.py over stdio (exactly how Claude Desktop / an MCP client would),
lists its tools, and calls them — cable sizing, estimate pricing, margin. Run:

    python mcp_demo.py

This is the MCP client half of the "MCP Server" course concept: a real
client<->server round trip over Model Context Protocol, no LLM required.
"""
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _unwrap(result):
    """Get the tool's dict/list return from a CallToolResult (structured or JSON text)."""
    if getattr(result, "structuredContent", None):
        sc = result.structuredContent
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    for block in result.content:
        if getattr(block, "type", None) == "text":
            try:
                return json.loads(block.text)
            except json.JSONDecodeError:
                return block.text
    return None


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["mcp_server.py"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = (await session.list_tools()).tools
            print("MCP tools exposed:", [t.name for t in tools])

            cable = _unwrap(await session.call_tool("recommend_cable", {"load_category": "heavy_single_phase"}))
            print(f"\nrecommend_cable(oven) -> {cable['cross_section_mm2']} mm² | "
                  f"{cable['operation']} @ ${cable['price_per_ft']}/ft")

            est = _unwrap(await session.call_tool("price_estimate", {"work_items": [
                {"name": "Cable run in flexible conduit, 12 AWG (3×2.5mm²)", "unit": "ft", "qty": 120},
                {"name": "Cable run in flexible conduit, 10 AWG (3×4mm²)", "unit": "ft", "qty": 15},
                {"name": "Recessed light fixture installation", "unit": "ea", "qty": 18},
                {"name": "Flush-mount receptacle installation", "unit": "ea", "qty": 14},
                {"name": "Surface-mount panel installation, up to 36 modules", "unit": "ea", "qty": 1},
                {"name": "Mythical operation", "unit": "ea", "qty": 1},
            ]}))
            print(f"\nprice_estimate -> total ${est['total']} ({len(est['lines'])} lines)")
            for l in est["lines"]:
                flag = "" if l["in_price_list"] else "  ⚠ NOT IN PRICE LIST"
                print(f"   {l['qty']:>4} x {l['name'][:40]:<40} = ${l['sum']}{flag}")

            margin = _unwrap(await session.call_tool("compute_margin", {
                "project": {"ready": True, "work_items": []},
                "sandbox": {"work_revenue": est["total"], "mode": "hourly", "days": 2},
            }))
            max_days = margin["max_days_for_margin"]
            print(f"\ncompute_margin -> {margin['recommendation']} | margin {margin['margin_percent']}% | "
                  f"finish within {max_days} day{'s' if max_days != 1 else ''}")


if __name__ == "__main__":
    asyncio.run(main())
