from __future__ import annotations
from datetime import datetime
from pathlib import Path


def run_daily_sync() -> dict:
    """
    Master sync orchestrator. Called automatically at 5:00 PM EST by the scheduler.
    Also callable manually via POST /sync or python update_memory.py.

    Sequence:
      1. Analyze today's trades (pattern_analyst)
      2. Update brain.json (brain_updater)
      3. Write PERSISTENT_MEMORY.md (brain_updater)
      4. Append auto-constraints from worst trades (brain_updater)
      5. Log sync completion

    No human intervention required after server startup.
    """
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"[LRS SYNC] Daily self-audit starting — {datetime.now()}")
    print(f"{sep}\n")

    try:
        from automation.brain_updater import run_brain_update
        updated_brain = run_brain_update()

        decay_count = len(updated_brain["edge_decay_monitoring"]["flagged_patterns"])

        print(f"\n[LRS SYNC] ✓ Complete")
        print(f"[LRS SYNC] Session count:  {updated_brain['session_count']}")
        print(f"[LRS SYNC] Decay flags:    {decay_count}")
        print(f"[LRS SYNC] PERSISTENT_MEMORY.md ready for next session")
        print(f"[LRS SYNC] Next session opens 6:00 PM EST\n")

        return {"status": "success", "brain": updated_brain}

    except Exception as e:
        error_msg = str(e)
        print(f"[LRS SYNC] ✗ Error: {error_msg}")

        log_path = Path(__file__).parent.parent / "sync_errors.log"
        with open(log_path, "a") as f:
            f.write(f"{datetime.now().isoformat()} — SYNC ERROR: {error_msg}\n")

        return {"status": "error", "message": error_msg}
