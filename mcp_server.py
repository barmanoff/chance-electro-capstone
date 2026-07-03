"""Chance Electro Pricing — a Model Context Protocol (MCP) server.

Exposes the electrical work price list and the deterministic economics engine as
callable MCP tools, so any MCP client — the capstone's Document Factory agent,
Claude Desktop, Cursor, an IDE — gets EXACT prices by CALLING a tool instead of
reasoning over a price list pasted into a prompt.

Why this matters for the product (not just the course concept):
  * No hallucinated prices — the tool returns the authoritative number or flags
    "not in price list", it never guesses.
  * One source of truth — the client proposal and the profitability engine
    price from the SAME tool, so documents and margin can never drift apart.
  * Reusable — the same server plugs into Claude Desktop or a production client,
    not just this capstone.

Run for an MCP client over stdio (e.g. Claude Desktop):
    python mcp_server.py
Run over HTTP (streamable-http) for the in-app agent client:
    python mcp_server.py --http 8004
"""
from __future__ import annotations

import json
import pathlib
import sys

from mcp.server.fastmcp import FastMCP

from catalog import CURRENCY, PRICE_LIST, _norm, compute_economics, price_for
from catalog import price_estimate as _price_estimate

mcp = FastMCP("chance-electro-pricing")

# name (normalized) -> price-list item, for exact unit/category lookup.
_BY_NAME = {_norm(i["name"]): i for i in PRICE_LIST}

# NEC-aligned load -> cable cross-section -> price-list operation (accuracy foundation).
_STANDARDS = json.loads((pathlib.Path(__file__).parent / "data" / "electrical_standards.json").read_text())
_CAT = {c["category"]: c for c in _STANDARDS["categories"]}


@mcp.tool()
def list_operations() -> list[dict]:
    """List every priceable electrical work operation (the nomenclature): category, name, unit.
    Call this first to see which operations exist before pricing an estimate."""
    return [{"category": i["category"], "name": i["name"], "unit": i["unit"]} for i in PRICE_LIST]


@mcp.tool()
def price_operation(name: str) -> dict:
    """Exact unit price (whole USD) for ONE work operation, matched by name (case/space-insensitive).
    Returns found=false if the operation is not in the price list — never guess a price."""
    item = _BY_NAME.get(_norm(name))
    if item is None:
        return {"name": name, "found": False, "currency": CURRENCY}
    return {"name": item["name"], "unit": item["unit"], "price": round(item["price"]),
            "found": True, "currency": CURRENCY}


@mcp.tool()
def price_estimate(work_items: list[dict]) -> dict:
    """Price a list of work_items (each {name, unit, qty}) into commercial-proposal lines.

    Returns {currency, lines:[{name, unit, qty, price, sum, in_price_list}], total} — all whole USD.
    Items not in the price list come back with price=null and in_price_list=false (flagged, not guessed).
    This is the single source of truth for BOTH the client proposal and the margin engine."""
    return _price_estimate(work_items)


@mcp.tool()
def list_load_categories() -> list[dict]:
    """List the NEC-aligned electrical load categories used to pick the right cable by what a
    circuit FEEDS. For each: category id, what it feeds, examples, and the resulting cable
    cross-section. Classify each room/circuit into one of these, then call recommend_cable."""
    return [{"category": c["category"], "feeds": c["feeds"], "examples": c.get("examples", []),
             "cross_section_mm2": c["cross_section_mm2"], "awg": c.get("awg", "—"),
             "operation": c["operation"]} for c in _STANDARDS["categories"]]


@mcp.tool()
def recommend_cable(load_category: str, surface: bool = False) -> dict:
    """Given a load category (from list_load_categories — e.g. 'lighting', 'kitchen_appliances',
    'heavy_single_phase', 'three_phase_power'), return the NEC-aligned cable spec AND the exact
    price-list cable-laying operation + its unit price. `surface=True` picks open surface laying
    (surface-mounted, cheaper) instead of the default concealed (in conduit).

    This is what makes the estimate accurate: a kitchen oven circuit gets 3x4 ($10/ft), not a
    default 12 AWG / 3×2.5mm² ($9/ft) — the right cable and the right labor price. Returns everything the
    estimator needs to add a correct cable-run work_item."""
    c = _CAT.get(load_category)
    if c is None:
        return {"found": False, "load_category": load_category,
                "hint": "call list_load_categories for valid ids", "currency": CURRENCY}
    operation = c["operation_surface"] if surface else c["operation"]
    price = price_for(operation)
    return {
        "found": True, "load_category": c["category"], "feeds": c["feeds"],
        "cross_section_mm2": c["cross_section_mm2"], "awg": c.get("awg", "—"),
        "breaker_a": c.get("breaker_a"), "rationale": c["rationale"],
        "operation": operation, "unit": "ft",
        "price_per_ft": round(price) if price is not None else None,
        "currency": CURRENCY,
    }


@mcp.tool()
def compute_margin(project: dict, sandbox: dict | None = None) -> dict:
    """Deterministic profitability: revenue (from the estimate) minus crew cost per the chosen
    model (shares = % of project, or hourly = rates x days on site) -> gross margin % + GO/NO-GO.
    Pure arithmetic, no LLM, so the verdict is exact and reproducible."""
    return compute_economics(project or {}, sandbox)


if __name__ == "__main__":
    if "--http" in sys.argv:
        port = next((int(a) for a in sys.argv if a.isdigit()), 8004)
        mcp.settings.host = "127.0.0.1"
        mcp.settings.port = port
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
