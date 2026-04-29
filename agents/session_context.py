from __future__ import annotations
import json
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent  # lrs-system/


class SessionContext:
    """
    Builds agent context once per session (6 PM EST open).
    Injects PERSISTENT_MEMORY.md + LRS_SYSTEM_CONSTRAINTS.md as the
    foundation of every agent's system prompt.

    After initial build, only state deltas are sent with triggers.
    Full context is NOT re-sent on every API call — it lives in system prompt.
    """

    def __init__(self):
        self._context:      str           = ""
        self._built_at:     datetime | None = None
        self._session_date: str | None    = None

    def build(self, force: bool = False) -> str:
        """
        Builds session context from memory files.
        Only rebuilds at session open or if forced.
        """
        today = datetime.now().strftime("%Y-%m-%d")

        if self._session_date == today and not force:
            return self._context

        memory      = self._read_file("PERSISTENT_MEMORY.md")
        constraints = self._read_file("LRS_SYSTEM_CONSTRAINTS.md")
        brain       = self._read_brain_summary()

        self._context = f"""{memory}

---

{constraints}

---

{brain}

---

You have read your complete memory from all previous sessions.
You carry it. You do not reference it aloud — it is already
part of how you think. Now analyze what is in front of you.
"""
        self._built_at    = datetime.now()
        self._session_date = today
        return self._context

    def get(self) -> str:
        """Returns cached context. Builds if not yet built."""
        if not self._context:
            return self.build()
        return self._context

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _read_file(self, filename: str) -> str:
        path = BASE_DIR / filename
        if path.exists():
            return path.read_text()
        return f"[{filename} not yet generated — first session]"

    def _read_brain_summary(self) -> str:
        """Extracts the most relevant brain stats as a compact summary."""
        brain_path = BASE_DIR / "brain.json"
        if not brain_path.exists():
            return "## Brain Status\nFirst session — no historical data yet."

        try:
            with open(brain_path, "r") as f:
                brain = json.load(f)
        except json.JSONDecodeError:
            return "## Brain Status\nBrain file could not be parsed."

        strongest   = brain.get("pattern_memory", {}).get("strongest_confluences", [])
        decay_flags = brain.get("edge_decay_monitoring", {}).get("flagged_patterns", [])

        top_patterns = "\n".join([
            f"  - {p['pattern']}: {p['win_rate']:.1%} ({p['trades']} trades)"
            for p in strongest[:3]
        ]) or "  - No patterns with sufficient data yet"

        quarantined = "\n".join([
            f"  - QUARANTINED: {d['pattern']}"
            for d in decay_flags
        ]) or "  - None"

        return (
            f"## Live Brain Summary (Session {brain.get('session_count', 0)})\n"
            f"Top performing patterns:\n{top_patterns}\n\n"
            f"Quarantined patterns (Grade C only):\n{quarantined}"
        )
