"""Agent 2 — Document Factory (deterministic).

Turns one structured project into the client documents: a commercial proposal
(work priced in USD), an invoice, and a shop order (pass-through materials).

Pricing is DETERMINISTIC — it comes straight from the shared price engine
(catalog.price_estimate, the same one the MCP pricing server exposes), so:
  * prices are exact and reproducible — the LLM never invents a number;
  * the proposal total and the profitability engine can never drift apart;
  * the agent runs with or without an API key (nothing to spend, nothing to mock).
Operations not in the price list are flagged, not guessed.
"""
from agents.base import BaseExecutor, make_card
from mcp_client import call_tool

NAME = "Document Factory"
DESCRIPTION = (
    "Generates the commercial proposal (work priced in USD from the price engine), "
    "invoice and shop order (pass-through materials) from one structured project."
)

# Chance Electro requisites carried on the invoice (US placeholder — see web COMPANY block).
REQUISITES = "Chance Electro LLC · Austin, TX · Lic. TECL 38217 · EIN 88-2043715"


def make_agent_card(url: str):
    return make_card(url, name=NAME, description=DESCRIPTION, skill_id="make_documents")


class Executor(BaseExecutor):
    async def handle(self, data: dict, text: str) -> dict:
        project = {k: v for k, v in data.items() if k != "sandbox"}
        # Price the proposal by CALLING the MCP pricing tool (not a local import).
        est = await call_tool("price_estimate", {"work_items": project.get("work_items", [])})

        lines = []
        for line in est["lines"]:
            if line["in_price_list"]:
                lines.append({"name": line["name"], "unit": line["unit"],
                              "qty": line["qty"], "price": line["price"], "sum": line["sum"]})
            else:  # flagged, not guessed — surfaces a naming mismatch or a missing rate
                lines.append({"name": line["name"] + " — NOT IN PRICE LIST (price pending)",
                              "unit": line["unit"], "qty": line["qty"], "price": 0, "sum": 0})

        materials = project.get("materials", []) or []
        return {
            "commercial_proposal": {"currency": est["currency"], "lines": lines, "total": est["total"]},
            "invoice": {"requisites": REQUISITES, "currency": est["currency"], "total": est["total"]},
            "shop_order": [{"name": m.get("name", ""), "qty": m.get("qty", 0), "unit": m.get("unit", "")}
                           for m in materials],
        }
