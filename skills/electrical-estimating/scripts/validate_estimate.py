"""Executable QA for the electrical-estimating skill.

The analyst INVOKES this after drafting a project — it checks the draft against the
skill's own Rules (one line per gauge, no duplicates, every cable run sized). Deterministic,
no LLM. This is the skill's runtime check, the reason the skill is an executable component
and not just prompt text: a violation drives a self-correction round in the analyst.
"""
import re

# A gauge tag like 3×2.5 / 5×4 (accepts × or latin x; comma or point decimal).
_GAUGE = re.compile(r"\d+\s*[x×]\s*\d")


def check(project: dict) -> list[str]:
    """Return a list of rule violations for a drafted project (empty list = clean)."""
    issues: list[str] = []
    work = project.get("work_items", []) or []
    names = [str(w.get("name", "")) for w in work]
    cables = [n for n in names if "cable" in n.lower()]

    # Rule: every cable run names a specific gauge (never a default/un-sized run).
    for n in cables:
        if not _GAUGE.search(n):
            issues.append(f"cable run without a gauge: {n!r} — classify the load and size it")

    # Rule: one line per gauge — no duplicate operations.
    seen: set[str] = set()
    for n in names:
        key = re.sub(r"\s+", " ", n).strip().lower()
        if key and key in seen:
            issues.append(f"duplicate operation: {n!r} — merge into one line")
        seen.add(key)

    # Rooms present but no wiring drawn → load classification was skipped.
    if project.get("rooms") and not cables:
        issues.append("rooms present but no cable runs — wiring not estimated")

    return issues
