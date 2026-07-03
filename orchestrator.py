"""Capstone orchestrator — drives the 3-agent A2A pipeline.

Flow (mirrors features/00_end_to_end.feature):
    napkin/text -> Project Analyst        (A2A)
                -> Document Factory  \\    (A2A, in parallel)
                -> Profitability Advisor /

Usage:
    python orchestrator.py --napkin path/to/plan.jpg
    python orchestrator.py --text "2-room apartment, 6 sockets in the living room ..."
"""
import argparse
import asyncio
import base64
import json
import pathlib
import sys
import uuid

import httpx
from a2a.client import A2ACardResolver, A2AClient
from a2a.types import DataPart, Message, MessageSendParams, Part, Role, SendMessageRequest, TextPart
from a2a.utils import get_data_parts

PORTS = {"analyst": 8001, "document_factory": 8002, "profitability": 8003}


async def connect(http: httpx.AsyncClient, port: int) -> A2AClient:
    card = await A2ACardResolver(http, f"http://localhost:{port}").get_agent_card()
    return A2AClient(http, agent_card=card)


async def call(client: A2AClient, parts: list[Part]) -> dict:
    request = SendMessageRequest(
        id=str(uuid.uuid4()),
        params=MessageSendParams(
            message=Message(message_id=str(uuid.uuid4()), role=Role.user, parts=parts)
        ),
    )
    response = await client.send_message(request)
    root = response.root
    if not hasattr(root, "result"):  # JSONRPCErrorResponse
        raise RuntimeError(f"agent error: {root.error.message}")
    return get_data_parts(root.result.parts)[0]


def _print(title: str, payload: dict) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def gather_answers(gaps: list[str], answers_file: str | None) -> str | None:
    """Collect the estimator's answers to the analyst's gaps as one text blob.

    From --answers <file> (non-interactive) or stdin prompts (interactive tty).
    Returns None when answers cannot be collected (so the loop stops gracefully).
    """
    if answers_file:
        return pathlib.Path(answers_file).read_text().strip() or None
    if not sys.stdin.isatty():
        return None
    print("\nThe analyst needs a few details (press Enter to skip a question):")
    lines = []
    for i, gap in enumerate(gaps, 1):
        answer = input(f"  {i}. {gap}\n     > ").strip()
        if answer:
            lines.append(f"- {gap}: {answer}")
    return "\n".join(lines) if lines else None


def _parts_from(base_data: dict, text_note: str | None) -> list[Part]:
    parts: list[Part] = []
    if base_data:
        parts.append(Part(root=DataPart(data=base_data)))
    if text_note:
        parts.append(Part(root=TextPart(text=text_note)))
    if not parts:
        parts.append(Part(root=TextPart(text="2-room apartment, standard electrical fit-out.")))
    return parts


async def analyze_with_quiz(analyst, base_data, text_note, answers_file, max_rounds):
    """Analyst + gap-filling quiz loop until the project is ready (or rounds run out)."""
    project = await call(analyst, _parts_from(base_data, text_note))
    rounds = 0
    while not project.get("ready") and project.get("gaps") and rounds < max_rounds:
        print("\n--- Analyst returned gaps; running the quiz ---")
        answers = gather_answers(project["gaps"], answers_file)
        if not answers:
            print("(no answers provided — keeping the draft as-is)")
            break
        refine = {**base_data, "previous_project": project, "answers": answers}
        project = await call(analyst, _parts_from(refine, text_note))
        rounds += 1
    return project


async def run(napkin, text, answers_file, max_rounds, sandbox_override) -> None:
    async with httpx.AsyncClient(timeout=180) as http:
        analyst = await connect(http, PORTS["analyst"])
        document_factory = await connect(http, PORTS["document_factory"])
        profitability = await connect(http, PORTS["profitability"])

        # 1. Project Analyst (+ gap-filling quiz) — napkin photo (primary) or text.
        base_data: dict = {}
        if napkin:
            with open(napkin, "rb") as fh:
                base_data["image_base64"] = base64.standard_b64encode(fh.read()).decode()
            base_data["media_type"] = "image/png" if napkin.lower().endswith(".png") else "image/jpeg"

        project = await analyze_with_quiz(analyst, base_data, text, answers_file, max_rounds)
        _print("PROJECT (Analyst)", project)

        # 2. Document Factory + Profitability Advisor — in parallel over A2A.
        prof_data = dict(project)
        if sandbox_override:
            prof_data["sandbox"] = sandbox_override
        documents, profit = await asyncio.gather(
            call(document_factory, [Part(root=DataPart(data=project))]),
            call(profitability, [Part(root=DataPart(data=prof_data))]),
        )
        _print("DOCUMENTS (Document Factory)", documents)
        _print("PROFITABILITY (Advisor)", profit)

        cur = profit.get("currency", "")
        print(
            f"\n>>> Verdict: {profit.get('recommendation', '?')} | "
            f"revenue {profit.get('work_revenue', '?')} {cur} - "
            f"total cost {profit.get('total_cost', '?')} {cur} "
            f"(mode {profit.get('mode', '?')}) = "
            f"gross profit {profit.get('gross_profit', '?')} {cur} (margin {profit.get('margin_percent', '?')}%)"
        )
        print(f"    {profit.get('reason', '')}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--napkin", help="path to a hand-drawn plan photo (jpg/png)")
    ap.add_argument("--text", help="text description of the object")
    ap.add_argument("--answers", help="text file with answers to the analyst's gaps (non-interactive)")
    ap.add_argument("--max-rounds", type=int, default=2, help="max gap-filling quiz rounds")
    ap.add_argument("--mode", choices=["shares", "hourly"], help="sandbox cost model override")
    ap.add_argument("--installer-share", type=float, help="mode=shares: crew share of revenue, 0..1")
    ap.add_argument("--days", type=float, help="mode=hourly: days on site")
    args = ap.parse_args()

    sandbox_override = {}
    if args.mode:
        sandbox_override["mode"] = args.mode
    if args.installer_share is not None:
        sandbox_override.setdefault("mode", "shares")
        sandbox_override["installer_share"] = args.installer_share
    if args.days is not None:
        sandbox_override.setdefault("mode", "hourly")
        sandbox_override["days"] = args.days

    asyncio.run(run(args.napkin, args.text, args.answers, args.max_rounds, sandbox_override or None))


if __name__ == "__main__":
    main()
