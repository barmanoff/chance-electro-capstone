"""Work price list + economics sandbox, and the (deterministic) economics engine.

- price_list.json: Chance Electro work nomenclature, US-calibrated → USD. SELL side (proposal).
- sandbox.json: how the crew is paid. COST side. Two selectable models (mode):
    shares — BY PROJECT VALUE: R split into shares (crew% + foreman% + overhead% + sub$)
    hourly — BY HOURLY RATE: (installer_rate*N + foreman_rate*M) * hours/day * days,
             plus the reverse calc "max days on site to keep margin ≥ threshold"
- compute_economics() is pure Python (no LLM) so the verdict is exact and the
  sandbox sliders in the web UI recompute instantly. All amounts are whole USD (no cents).
"""
import json
import pathlib
import re

_DATA = pathlib.Path(__file__).parent / "data"

_price = json.loads((_DATA / "price_list.json").read_text())
CURRENCY = _price["currency"]
PRICE_LIST = _price["items"]  # [{category, name, unit, price}]

SANDBOX = json.loads((_DATA / "sandbox.json").read_text())

# NEC-aligned load -> cable cross-section -> price-list operation (estimate-accuracy reference).
_STANDARDS = json.loads((_DATA / "electrical_standards.json").read_text())
LOAD_CATEGORIES = _STANDARDS["categories"]

MIN_MARGIN = 60.0  # gross-margin threshold for the GO/NO-GO verdict (%)


# --- name matching -----------------------------------------------------------
def _norm(s: str) -> str:
    s = re.sub(r"^\s*\[[^\]]*\]\s*", "", s or "")  # drop a leading "[CATEGORY] " prefix the LLM may echo
    return re.sub(r"\s+", " ", s.lower()).strip()


_BY_NORM = {_norm(i["name"]): i["price"] for i in PRICE_LIST}


def price_for(name: str):
    """Unit price for a work operation by normalized name, or None if not in the list."""
    return _BY_NORM.get(_norm(name))


def price_works(work_items: list[dict]) -> float:
    """Proposal total = sum(qty x unit price) for operations found in the price list.
    Rounded to whole dollars — the app shows no cents anywhere."""
    total = 0.0
    for w in work_items or []:
        p = price_for(w.get("name", ""))
        if p is not None:
            total += round(p) * round(w.get("qty", 0))
    return round(total)


def price_estimate(work_items: list[dict]) -> dict:
    """Single source of truth for the commercial-proposal lines (used by both the MCP
    pricing server and the Document Factory). Each line: {name, unit, qty, price, sum,
    in_price_list}. Operations not in the price list come back price=null / sum=null /
    in_price_list=false — flagged, never guessed. All whole USD."""
    lines: list[dict] = []
    total = 0
    for w in work_items or []:
        name = w.get("name", "")
        qty = round(float(w.get("qty", 0) or 0))
        unit = w.get("unit", "")
        p = price_for(name)
        if p is None:
            lines.append({"name": name, "unit": unit, "qty": qty,
                          "price": None, "sum": None, "in_price_list": False})
        else:
            price = round(p)
            s = price * qty
            total += s
            lines.append({"name": name, "unit": unit, "qty": qty,
                          "price": price, "sum": s, "in_price_list": True})
    return {"currency": CURRENCY, "lines": lines, "total": total}


# --- prompt helpers (for the LLM agents) -------------------------------------
def price_list_for_prompt() -> str:
    return "\n".join(f"{i['name']} | {i['unit']} | {i['price']}" for i in PRICE_LIST)


def nomenclature_for_prompt() -> str:
    # Flat "name | unit" — no "[category]" prefix, so the LLM can't echo it into the
    # work_item name and break the exact-name price match (it classifies via load_categories).
    return "\n".join(f"{i['name']} | {i['unit']}" for i in PRICE_LIST)


def load_categories_for_prompt() -> str:
    """Load category -> cross-section -> cable operation, for the analyst to size each run."""
    return "\n".join(
        f"{c['category']} | feeds: {c['feeds']} | {c['cross_section_mm2']} mm² ({c.get('awg', '—')}) | {c['operation']}"
        for c in LOAD_CATEGORIES
    )


# --- economics engine (deterministic) ----------------------------------------
def compute_economics(project: dict, sandbox: dict | None = None) -> dict:
    """Two selectable cost models (a toggle, like "by amount / by percentage" in the client's ERP).
    Both take revenue R (the estimate total) and return margin + GO/NO-GO (margin >= threshold).
    All amounts are whole dollars (no cents). Deterministic, no LLM.

      mode="shares"  — BY PROJECT VALUE: R is split into shares (crew + foreman +
                       overhead + subcontractor); the remainder = gross margin.
      mode="hourly"  — BY HOURLY RATE: labor cost = (installers x rate/hr +
                       foremen x rate/hr) x hours/day x DAYS on site; + overhead +
                       subcontractor. Plus a reverse calc: how many days keep margin at target.
    """
    sb = {**SANDBOX, **(sandbox or {})}
    # R = work value (the estimate total). The UI sends a work_revenue override from the editable estimate.
    override = sb.get("work_revenue")
    revenue = round(float(override)) if override is not None else price_works(project.get("work_items", []))
    min_margin = float(sb.get("min_margin", MIN_MARGIN))
    mode = sb.get("mode", "shares")

    overhead_frac = float(sb.get("overhead_pct", 0.03))          # overhead, fraction of R
    sub_cost = round(float(sb.get("subcontractor_cost", 0)))     # subcontractors (absolute, $)
    overhead = round(revenue * overhead_frac)

    def pct(x: float) -> float:
        return round(x / revenue * 100, 1) if revenue else 0.0

    res = {
        "currency": CURRENCY, "work_revenue": revenue, "mode": mode,
        "overhead": overhead, "overhead_pct": pct(overhead),
        "subcontractor_cost": sub_cost, "subcontractor_pct": pct(sub_cost),
        "min_margin_percent": min_margin,
    }

    if mode == "hourly":
        # ── Model B: by installer and foreman hourly rate x time ──────────
        installers = max(0, int(sb.get("installers", 2) or 0))
        foremen = max(0, int(sb.get("foremen", 1) or 0))
        installer_rate = max(0.0, float(sb.get("installer_rate", 50)))   # $/hr (fully burdened cost to employer: wage + taxes + insurance; US national avg ~$47-50)
        foreman_rate = max(0.0, float(sb.get("foreman_rate", 65)))       # $/hr (US national avg ~$58-65)
        hours_per_day = max(0.0, float(sb.get("hours_per_day", 8)))
        days = max(0.0, float(sb.get("days", 3)))                        # days on site
        daily_crew_cost = round((installers * installer_rate + foremen * foreman_rate) * hours_per_day)
        installer_cost = round(installers * installer_rate * hours_per_day * days)
        foreman_cost = round(foremen * foreman_rate * hours_per_day * days)
        labor_cost = installer_cost + foreman_cost
        total_cost = labor_cost + overhead + sub_cost
        crew = installers
        per_installer = round(installer_cost / installers) if installers else 0
        # Reverse calc: max days on site to keep the margin at or above the target.
        labor_budget = revenue * (1 - min_margin / 100) - overhead - sub_cost
        max_days = int(labor_budget // daily_crew_cost) if (daily_crew_cost > 0 and labor_budget > 0) else 0
        res.update({
            "installers": installers, "foremen": foremen,
            "installer_rate": round(installer_rate), "foreman_rate": round(foreman_rate),
            "hours_per_day": hours_per_day, "days": days,
            "daily_crew_cost": daily_crew_cost, "labor_cost": labor_cost,
            "max_days_for_margin": max_days,
            "installer_cost": installer_cost, "installer_share_pct": pct(installer_cost),
            "foreman_cost": foreman_cost, "foreman_share_pct": pct(foreman_cost),
        })
    else:
        # ── Model A: by project value (shares) ───────────────────────────────
        installer_share = max(0.0, float(sb.get("installer_share", 0.40)))
        foreman_share = max(0.0, float(sb.get("foreman_share", 0.10)))
        installer_cost = round(revenue * installer_share)
        foreman_cost = round(revenue * foreman_share)
        total_cost = installer_cost + foreman_cost + overhead + sub_cost
        crew = max(1, int(sb.get("crew", 2) or 2))
        per_installer = round(installer_cost / crew) if crew else 0
        res.update({
            "installer_cost": installer_cost, "installer_share_pct": pct(installer_cost),
            "foreman_cost": foreman_cost, "foreman_share_pct": pct(foreman_cost),
        })

    gross_profit = revenue - total_cost
    margin = round(gross_profit / revenue * 100, 1) if revenue else 0.0
    not_ready = not project.get("ready", True)
    go = margin >= min_margin and revenue > 0

    res.update({
        "total_cost": total_cost, "gross_profit": gross_profit,
        "margin_percent": margin, "per_installer": per_installer, "crew": crew,
        "recommendation": "GO" if go else "NO-GO", "not_ready": not_ready,
    })

    if mode == "hourly":
        reason = (
            f"Model: by hourly rate. Labor {labor_cost} = installers {installer_cost} + "
            f"foreman {foreman_cost} ({installers}×{installer_rate:.0f} + {foremen}×{foreman_rate:.0f} $/hr "
            f"× {hours_per_day:.0f} hr × {days:.0f} days). + overhead {overhead} + subcontractor {sub_cost} = "
            f"cost {total_cost} of {revenue} {CURRENCY}. "
            f"Gross margin {margin}% ({'≥' if margin >= min_margin else '<'} {min_margin:.0f}%). "
        )
        if daily_crew_cost > 0:
            reason += (
                f"To keep margin ≥{min_margin:.0f}%, finish within ≤ {max_days} days "
                f"(planned {days:.0f} days)."
            )
    else:
        reason = (
            f"Model: by project value. Cost: crew {installer_cost} + foreman {foreman_cost} + "
            f"overhead {overhead} + subcontractor {sub_cost} = {total_cost} of revenue {revenue} {CURRENCY}. "
            f"Gross margin {margin}% ({'≥' if margin >= min_margin else '<'} {min_margin:.0f}% threshold)."
        )
    if not_ready:
        reason += " Project not ready (open questions) — estimate is preliminary."
    res["reason"] = reason
    return res
