"""Shared A2A data contracts for the Chance Electro AI Project Advisor capstone.

Pricing model:
- Work is priced from Chance Electro's real work nomenclature, transformed to USD (price_list.json).
  That is the SELL side — the commercial proposal the client pays.
- Materials are pass-through (client-supplied) — listed, not priced into the margin.
- The COST side is selectable (sandbox.json / sandbox override, mode "shares" or "hourly") —
  see catalog.compute_economics for the two models and the GO/NO-GO margin threshold.

JSON Schemas double as the LLM output contract; MOCK_* let the whole A2A pipeline
run without Claude (CAPSTONE_MOCK=1) for deterministic verification.
"""

# --- Agent 1: Project Analyst output -----------------------------------------
PROJECT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rooms", "panel", "materials", "work_items", "gaps", "ready"],
    "properties": {
        "rooms": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "sockets", "switches", "lights", "cable_run_ft"],
                "properties": {
                    "name": {"type": "string"},
                    "sockets": {"type": "integer"},
                    "switches": {"type": "integer"},
                    "lights": {"type": "integer"},
                    "cable_run_ft": {"type": "number", "description": "Estimated cable run in linear feet"},
                },
            },
        },
        "panel": {"type": "string", "description": "Distribution panel description"},
        "materials": {
            "type": "array",
            "description": "Pass-through materials (client-supplied) — listed for procurement, not priced",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "qty", "unit"],
                "properties": {
                    "name": {"type": "string"},
                    "qty": {"type": "number"},
                    "unit": {"type": "string"},
                },
            },
        },
        "work_items": {
            "type": "array",
            "description": "Work operations in Chance Electro nomenclature (use provided operation names/units)",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "unit", "qty"],
                "properties": {
                    "name": {"type": "string"},
                    "unit": {"type": "string"},
                    "qty": {"type": "number"},
                },
            },
        },
        "gaps": {
            "type": "array",
            "description": "Clarifying questions IN ENGLISH for missing info — each with 2-4 short answer options the estimator can pick; empty when complete",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["question", "options"],
                "properties": {
                    "question": {"type": "string", "description": "Question in English"},
                    "options": {"type": "array", "items": {"type": "string"}, "description": "2-4 short answer options in English"},
                },
            },
        },
        "ready": {"type": "boolean", "description": "True when no unresolved gaps remain"},
    },
}

# --- Agent 2: Document Factory output ----------------------------------------
DOCUMENTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["commercial_proposal", "invoice", "shop_order"],
    "properties": {
        "commercial_proposal": {
            "type": "object",
            "additionalProperties": False,
            "required": ["currency", "lines", "total"],
            "properties": {
                "currency": {"type": "string"},
                "lines": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name", "unit", "qty", "price", "sum"],
                        "properties": {
                            "name": {"type": "string"},
                            "unit": {"type": "string"},
                            "qty": {"type": "number"},
                            "price": {"type": "number"},
                            "sum": {"type": "number"},
                        },
                    },
                },
                "total": {"type": "number"},
            },
        },
        "invoice": {
            "type": "object",
            "additionalProperties": False,
            "required": ["requisites", "currency", "total"],
            "properties": {
                "requisites": {"type": "string"},
                "currency": {"type": "string"},
                "total": {"type": "number"},
            },
        },
        "shop_order": {
            "type": "array",
            "description": "Pass-through materials for procurement (no prices)",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "qty", "unit"],
                "properties": {
                    "name": {"type": "string"},
                    "qty": {"type": "number"},
                    "unit": {"type": "string"},
                },
            },
        },
    },
}

# --- Agent 3: Profitability Advisor output (computed deterministically) -------
# NOTE: this is documentation only — profitability.py returns compute_economics()
# verbatim (no runtime schema validation). Two cost models share this shape:
#   mode="shares" adds installer_share_pct/foreman_share_pct;
#   mode="hourly" adds installers/foremen/rates/hours_per_day/days/daily_crew_cost/
#   labor_cost/max_days_for_margin.
PROFITABILITY_SCHEMA = {
    "type": "object",
    "required": ["currency", "work_revenue", "mode", "total_cost", "gross_profit",
                 "margin_percent", "min_margin_percent", "recommendation", "reason"],
    "properties": {
        "currency": {"type": "string"},
        "work_revenue": {"type": "number", "description": "Proposal total (whole USD)"},
        "mode": {"type": "string", "enum": ["shares", "hourly"]},
        "installer_cost": {"type": "number"},
        "foreman_cost": {"type": "number"},
        "overhead": {"type": "number"},
        "subcontractor_cost": {"type": "number"},
        "total_cost": {"type": "number", "description": "labor + overhead + subcontractor"},
        "gross_profit": {"type": "number", "description": "work_revenue - total_cost"},
        "margin_percent": {"type": "number"},
        "min_margin_percent": {"type": "number", "description": "GO threshold (%)"},
        "labor_cost": {"type": "number", "description": "hourly mode: crew cost over the days on site"},
        "daily_crew_cost": {"type": "number", "description": "hourly mode: crew cost per day"},
        "days": {"type": "number", "description": "hourly mode: planned days on site"},
        "max_days_for_margin": {"type": "number", "description": "hourly mode: max days to keep margin ≥ threshold"},
        "recommendation": {"type": "string", "enum": ["GO", "NO-GO"]},
        "reason": {"type": "string"},
    },
}

# --- Deterministic mocks (CAPSTONE_MOCK=1) -----------------------------------
MOCK_PROJECT = {
    "rooms": [
        {"name": "Living room", "sockets": 6, "switches": 2, "lights": 3, "cable_run_ft": 148},
        {"name": "Bedroom", "sockets": 4, "switches": 1, "lights": 1, "cable_run_ft": 98},
    ],
    "panel": "Surface panel up to 36 modules, 1 RCD + 6 breakers",
    "materials": [
        {"name": "Cable VVGng 3x2.5", "qty": 246, "unit": "ft"},
        {"name": "Socket 16A", "qty": 10, "unit": "ea"},
    ],
    "work_items": [
        {"name": "Cable run in flexible conduit, 12 AWG (3×2.5mm²)", "unit": "ft", "qty": 246},
        {"name": "Surface-mount light fixture installation", "unit": "ea", "qty": 4},
        {"name": "Surface-mount panel installation, up to 36 modules", "unit": "ea", "qty": 1},
    ],
    "gaps": [],
    "ready": True,
}

# Document Factory is deterministic (prices from catalog.price_estimate), and Profitability
# computes its own mock from the sandbox — so neither needs a static mock here.
