#!/usr/bin/env python3
"""
LRS Memory Update — Manual CLI trigger.
Usage: python update_memory.py

Normally runs automatically at 5:00 PM EST via the APScheduler.
Use this for manual sync, debugging, or seeding the brain on first run.
"""
from __future__ import annotations
import sys
from pathlib import Path

# Allow running from repo root
sys.path.insert(0, str(Path(__file__).parent))

from automation.daily_sync import run_daily_sync

if __name__ == "__main__":
    print("LRS Manual Sync triggered...")
    result = run_daily_sync()

    if result["status"] == "success":
        brain = result["brain"]
        print(f"\n✓ Memory updated successfully")
        print(f"  Session count:  {brain['session_count']}")
        print(f"  Decay flags:    {len(brain['edge_decay_monitoring']['flagged_patterns'])}")
        print(f"  PERSISTENT_MEMORY.md written")
        sys.exit(0)
    else:
        print(f"\n✗ Sync failed: {result['message']}")
        sys.exit(1)
