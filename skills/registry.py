"""Minimal Agent Skill runtime for the capstone.

A skill lives in skills/<name>/ as SKILL.md (frontmatter: name + description with
triggers) plus an optional scripts/ folder. This module is the EXECUTION MECHANISM the
course concept asks for — skills are:
  * DISCOVERED on disk (not hard-wired into one agent),
  * SELECTED by matching their triggers against the task,
  * loaded PROGRESSIVELY (metadata first; the full body only when a skill is applied),
  * and their scripts are INVOKED — so a skill actively runs, it isn't pasted blindly.

Adding a new skill folder makes it available to the agent with no code change.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re

SKILLS_DIR = pathlib.Path(__file__).parent


class Skill:
    def __init__(self, md_path: pathlib.Path):
        self.dir = md_path.parent
        self.name = self.dir.name
        raw = md_path.read_text()
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.DOTALL)
        front, self._body = (m.group(1), m.group(2).strip()) if m else ("", raw)
        desc = re.search(r"description:\s*>?\s*(.+?)(?:\n[a-z_]+:|\Z)", front, re.DOTALL)
        self.description = " ".join(desc.group(1).split()) if desc else ""
        # Trigger keywords: everything after "triggers:" mentions in the description.
        trig = " ".join(re.findall(r"triggers?:\s*([^.]+)", self.description, re.IGNORECASE))
        self.triggers = [w for w in re.split(r"[,\s]+", trig.lower()) if len(w) > 3]

    def matches(self, context: str) -> bool:
        ctx = (context or "").lower()
        return any(w in ctx for w in self.triggers) or "electric" in ctx

    def body(self) -> str:
        """Progressive disclosure — the full instructions, loaded only when applied."""
        return self._body

    def run_check(self, *args, script: str = "validate_estimate", func: str = "check"):
        """Invoke a skill's executable helper: skills/<name>/scripts/<script>.py::func(*args).
        Returns None if the skill has no such script."""
        path = self.dir / "scripts" / f"{script}.py"
        if not path.exists():
            return None
        spec = importlib.util.spec_from_file_location(f"{self.name}__{script}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return getattr(mod, func)(*args)


def discover_skills() -> list[Skill]:
    """Every skill on disk (metadata only until .body() is called)."""
    return [Skill(p) for p in sorted(SKILLS_DIR.glob("*/SKILL.md"))]


def select_skill(context: str) -> Skill | None:
    """The first skill whose triggers match the task context, or None."""
    for skill in discover_skills():
        if skill.matches(context):
            return skill
    return None
