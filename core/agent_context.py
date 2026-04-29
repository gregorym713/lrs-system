from __future__ import annotations
from pathlib import Path

MEMORY_PATH      = Path(__file__).parent.parent / "PERSISTENT_MEMORY.md"
CONSTRAINTS_PATH = Path(__file__).parent.parent / "LRS_SYSTEM_CONSTRAINTS.md"


def build_agent_context() -> str:
    """
    Returns the full agent context string for injection at the top of system prompts.
    Called at session open (6:00 PM EST) so agents start with fresh memory.

    Reads:
      - PERSISTENT_MEMORY.md  (auto-generated nightly by brain_updater)
      - LRS_SYSTEM_CONSTRAINTS.md  (seed + auto-appended constraint rules)
    """
    memory      = MEMORY_PATH.read_text()      if MEMORY_PATH.exists()      else _no_memory_stub()
    constraints = CONSTRAINTS_PATH.read_text() if CONSTRAINTS_PATH.exists() else _no_constraints_stub()

    return (
        f"{memory}\n\n"
        f"---\n\n"
        f"{constraints}\n\n"
        f"---\n\n"
        "The above is your complete memory from all previous sessions.\n"
        "You have read it. You carry it. You do not need to reference it aloud —\n"
        "it is already part of how you think and what you see on the chart.\n"
        "Now begin the session.\n"
    )


def _no_memory_stub() -> str:
    return (
        "# LRS PERSISTENT MEMORY\n"
        "# No prior sessions recorded yet.\n"
        "# This is the first session. No pattern history available.\n"
        "# Trade conservatively. Grade A setups only until 10+ trades are logged.\n"
    )


def _no_constraints_stub() -> str:
    return (
        "# LRS SYSTEM CONSTRAINTS\n"
        "# Constraints file not found. Applying default safety rules:\n"
        "# - Grade C = no trade\n"
        "# - Minimum 2:1 R:R\n"
        "# - Candle close entries only\n"
        "# - Max 5 contracts\n"
    )
