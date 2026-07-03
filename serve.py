"""Run one capstone agent as an A2A HTTP server.

Usage:
    python serve.py analyst 8001
    python serve.py document_factory 8002
    python serve.py profitability 8003
"""
import sys

import uvicorn
from a2a.server.apps import A2AStarletteApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from starlette.responses import JSONResponse
from starlette.routing import Route

from agents import analyst, document_factory, profitability
from guardrails import audit_snapshot, budget

REGISTRY = {
    "analyst": analyst,
    "document_factory": document_factory,
    "profitability": profitability,
}


def build_app(name: str, port: int):
    module = REGISTRY[name]
    url = f"http://localhost:{port}/"
    card = module.make_agent_card(url)
    handler = DefaultRequestHandler(
        agent_executor=module.Executor(),
        task_store=InMemoryTaskStore(),
    )
    app = A2AStarletteApplication(agent_card=card, http_handler=handler).build()

    # AgentOps observability: budget and audit trail are per-process, so each agent
    # reports its own (the web app aggregates them at GET /ops).
    async def ops(request):
        return JSONResponse({"agent": name, "budget": budget.snapshot(),
                             "guardrail_events": audit_snapshot()})

    app.routes.append(Route("/ops", ops))
    return app


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] not in REGISTRY:
        sys.exit(f"usage: python serve.py <{'|'.join(REGISTRY)}> <port>")
    name, port = sys.argv[1], int(sys.argv[2])
    uvicorn.run(build_app(name, port), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
