"""Agent 3 — Profitability Advisor (deterministic).

Economics are pure arithmetic, so this agent does NOT call an LLM — the verdict is
exact and reproducible (no model variance), and the web UI's sandbox sliders can
recompute instantly. It prices the project's work against the price list (revenue),
subtracts the crew cost per the sandbox mode, and returns margin + GO/NO-GO.

Input data may carry a `sandbox` override (mode / installer_pay / revenue_share_pct
/ hourly) to recompute economics without re-running the LLM agents.
"""
from agents.base import BaseExecutor, make_card
from mcp_client import call_tool

NAME = "Profitability Advisor"
DESCRIPTION = (
    "Prices the work (revenue), subtracts the crew cost per the sandbox model "
    "(per-project / % of revenue / hourly), and returns margin % with GO/NO-GO."
)


def make_agent_card(url: str):
    return make_card(url, name=NAME, description=DESCRIPTION, skill_id="assess_profit")


class Executor(BaseExecutor):
    async def handle(self, data: dict, text: str) -> dict:
        sandbox = data.get("sandbox")
        project = {k: v for k, v in data.items() if k != "sandbox"}
        # Verdict comes from the MCP economics tool (the same server the proposal prices from).
        return await call_tool("compute_margin", {"project": project, "sandbox": sandbox})
