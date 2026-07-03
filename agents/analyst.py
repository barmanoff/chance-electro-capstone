"""Agent 1 — Project Analyst.

Reads any input (napkin photo / PDF text / voice transcript / text) and returns
one structured `project`. Work is expressed in Chance Electro's work nomenclature (so the
downstream pricing matches the price list); materials are listed as pass-through.
The primary demo input is a photographed hand-drawn plan, handled via Claude vision.
"""
import asyncio
import json

from agents.base import BaseExecutor, make_card
from guardrails import scan_injection
from llm import MOCK, complete_json
from mcp_client import call_tool
from schemas import MOCK_PROJECT, PROJECT_SCHEMA
from skills.registry import select_skill

NAME = "Project Analyst"
DESCRIPTION = (
    "Turns a napkin photo, PDF, voice transcript or text description of an "
    "electrical job into one structured project (rooms, points, work operations)."
)

SYSTEM = (
    "You are a senior electrical estimator at Chance Electro. "
    "Extract every room and its electrical points (sockets, switches, lights), "
    "the distribution panel, and an estimated cable run per room in LINEAR FEET (US units). "
    "Then express "
    "the WORK as operations drawn from Chance Electro's work nomenclature provided below — "
    "use the exact operation names and units (lengths are in feet, 'ft'), output work_items as {name, unit, qty}. "
    "CABLE SIZING (accuracy-critical): a cable run's price depends on its cross-section, so for "
    "EACH run classify what the circuit feeds into a load category (table provided) and choose the "
    "matching cable-run operation — e.g. an electric oven feed → 10 AWG (3×4mm²), lighting → 14 AWG (3×1.5mm²). "
    "Emit one work_item per distinct cable gauge; never default every run to one size. "
    "List physical MATERIALS separately as pass-through (client-supplied) items {name, qty, unit} — "
    "do not price them. "
    "For any field you cannot determine, add a clarifying QUESTION to `gaps` — each "
    "as {question, options}, where `question` is a short question IN ENGLISH and "
    "`options` is 2-4 short plausible answers IN ENGLISH the estimator can pick from. US units everywhere in questions and options: wire sizes as AWG (say 'a 12 AWG circuit', never bare mm²), lengths in feet; "
    "set `ready` true only when `gaps` is empty. "
    "Do NOT split one operation into duplicate lines — installing and connecting the "
    "same fixture is ONE work_item, not two. Write room names in ENGLISH. "
    "Never invent rooms, points, or operations not supported by the input."
)


def make_agent_card(url: str):
    return make_card(url, name=NAME, description=DESCRIPTION, skill_id="analyze_object")


class Executor(BaseExecutor):
    async def handle(self, data: dict, text: str) -> dict:
        image_b64 = data.get("image_base64")
        pdf_b64 = data.get("pdf_base64")
        previous = data.get("previous_project")
        answers = data.get("answers")
        # Screen every free-text field before it enters the LLM prompt.
        scan_injection(text, answers, data.get("description"))

        if image_b64:
            instr = "Analyze this hand-drawn electrical plan."
        elif pdf_b64:
            instr = "Analyze this electrical project document (PDF) — read the text, tables and any drawings."
        else:
            instr = "Analyze this electrical job."
        if previous and answers:
            instr += (
                "\n\nThis is a refinement round. Your previous draft project:\n"
                + json.dumps(previous, ensure_ascii=False)
                + "\n\nThe estimator's answers to the gaps:\n"
                + str(answers)
                + "\n\nProduce the UPDATED, complete project that incorporates these "
                "answers. Resolve every gap they answered. Set `ready` true only if "
                "no unresolved gaps remain."
            )
        if text:
            instr += f"\nEstimator note: {text}"
        if not image_b64 and not pdf_b64:
            instr += "\nObject description:\n" + (text or data.get("description", ""))
        # Read the nomenclature and load categories from the MCP pricing server (not a local
        # import) — the analyst gets the authoritative operation names/units the same way an
        # external MCP client would.
        operations = await call_tool("list_operations", {})
        categories = await call_tool("list_load_categories", {})
        nomen = "\n".join(f"{o['name']} | {o['unit']}" for o in operations)
        cats = "\n".join(
            f"{c['category']} | feeds: {c['feeds']} | {c['cross_section_mm2']} mm² "
            f"({c.get('awg', '—')}) | {c['operation']}" for c in categories)
        instr += "\n\nChance Electro work nomenclature (express work_items using these names/units):\n" + nomen
        instr += ("\n\nLoad categories for cable sizing (load-category | feeds | cross-section | cable operation) — "
                  "pick the matching cable operation per circuit by what it feeds:\n" + cats)

        # Agent Skill runtime: discover skills on disk, select one by trigger match, and load
        # its full body progressively (only now that it applies) into the prompt.
        skill = select_skill(instr)
        if skill:
            instr += "\n\nApply this estimating skill:\n" + skill.body()

        def _content(prompt: str):
            if image_b64:
                return [{"type": "image", "source": {"type": "base64",
                         "media_type": data.get("media_type", "image/jpeg"), "data": image_b64}},
                        {"type": "text", "text": prompt}]
            if pdf_b64:
                return [{"type": "document",
                         "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                        {"type": "text", "text": prompt}]
            return prompt

        # complete_json is sync (anthropic client) — run it off the event loop so the
        # async A2A server stays responsive.
        project = await asyncio.to_thread(complete_json, SYSTEM, _content(instr), PROJECT_SCHEMA, MOCK_PROJECT)

        # Execute the skill's QA check on the draft; one self-correction round if it flags
        # rule violations (un-sized cable, duplicate lines, missing wiring). This is what makes
        # the skill an executable component — it actively validates and drives a re-draft.
        if skill and not MOCK:
            issues = skill.run_check(project)
            if issues:
                fix = instr + ("\n\nYour draft violated the estimating skill's rules:\n- "
                               + "\n- ".join(issues) + "\nReturn the corrected project fixing these.")
                project = await asyncio.to_thread(complete_json, SYSTEM, _content(fix), PROJECT_SCHEMA, project)
        return project
