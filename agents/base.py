"""Shared A2A executor base for the three capstone agents.

Each agent reads the inbound message (a data part carrying the upstream result,
plus optional free text), runs its `handle()`, and returns one data part.
"""
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    DataPart,
    Part,
)
from a2a.utils import get_data_parts, get_message_text, new_agent_parts_message

from guardrails import guard_input


def make_card(url: str, *, name: str, description: str, skill_id: str) -> AgentCard:
    return AgentCard(
        name=name,
        description=description,
        url=url,
        version="0.1.0",
        capabilities=AgentCapabilities(),
        default_input_modes=["text", "data"],
        default_output_modes=["data"],
        skills=[
            AgentSkill(
                id=skill_id,
                name=name,
                description=description,
                tags=["electrical", "estimating", "chance-electro"],
            )
        ],
    )


class BaseExecutor(AgentExecutor):
    """Subclasses implement `async handle(data, text) -> dict` (async so agents can
    await MCP tool calls to the pricing server)."""

    async def handle(self, data: dict, text: str) -> dict:  # pragma: no cover - abstract
        raise NotImplementedError

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        parts = context.message.parts if context.message else []
        data_parts = get_data_parts(parts)
        data = data_parts[0] if data_parts else {}
        text = get_message_text(context.message) if context.message else ""
        guard_input(data, text)  # reject oversized payloads at the A2A border
        result = await self.handle(data, text)
        await event_queue.enqueue_event(
            new_agent_parts_message([Part(root=DataPart(data=result))])
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("cancel is not supported in the capstone skeleton")
