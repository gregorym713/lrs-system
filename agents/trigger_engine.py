from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional, Callable


class TriggerType(Enum):
    SESSION_OPEN      = "session_open"
    KILLZONE_WINDOW   = "killzone_window"
    SETUP_FORMED      = "setup_formed"
    OTE_ENTERED       = "ote_entered"
    STDEV_REACHED     = "stdev_reached"
    SETUP_INVALIDATED = "setup_invalidated"
    MANUAL_PROMPT     = "manual_prompt"
    NIGHTLY_SYNC      = "nightly_sync"


# Which triggers use Claude API vs local stub
CLAUDE_TRIGGERS = {
    TriggerType.SETUP_FORMED,
    TriggerType.OTE_ENTERED,
    TriggerType.STDEV_REACHED,
    TriggerType.SETUP_INVALIDATED,
    TriggerType.MANUAL_PROMPT,
    TriggerType.NIGHTLY_SYNC,
}

LOCAL_TRIGGERS = {
    TriggerType.SESSION_OPEN,
    TriggerType.KILLZONE_WINDOW,
}


@dataclass
class TriggerEvent:
    type:      TriggerType
    timestamp: datetime
    payload:   dict
    grade:     Optional[str]
    use_claude: bool


class TriggerEngine:
    """
    Monitors state snapshots for meaningful market events.
    Fires triggers only when conditions meaningfully change.
    Prevents duplicate triggers for the same event within a session.
    """

    def __init__(self):
        self._last_snapshot:  dict      = {}
        self._fired_triggers: set[str]  = set()
        self._session_date:   Optional[str] = None
        self._callbacks:      list[Callable] = []

    def register_callback(self, callback: Callable) -> None:
        self._callbacks.append(callback)

    def evaluate(self, snapshot: dict) -> list[TriggerEvent]:
        """
        Called on every candle close with the new state snapshot.
        Returns list of triggers that fired (usually empty or one).
        """
        triggers: list[TriggerEvent] = []
        ts = snapshot.get("timestamp", "")

        # Session reset at 6 PM EST (ACCUMULATION phase, new date)
        if self._is_new_session(snapshot):
            self._fired_triggers = set()
            self._session_date   = ts[:10]
            triggers.append(self._build_trigger(
                TriggerType.SESSION_OPEN, snapshot,
                {"message": "New session open. Brain memory loaded."}
            ))

        # Killzone window opened
        current_kz = snapshot.get("killzone_window")
        prev_kz    = self._last_snapshot.get("killzone_window")
        if current_kz and current_kz != prev_kz:
            key = f"killzone_{current_kz}"
            if key not in self._fired_triggers:
                self._fired_triggers.add(key)
                triggers.append(self._build_trigger(
                    TriggerType.KILLZONE_WINDOW, snapshot,
                    {
                        "window":        current_kz,
                        "8_candle":      snapshot.get("amd_8_candle", {}),
                        "session_phase": snapshot.get("phase", ""),
                    }
                ))

        # Setup formed (Grade A or B only)
        current_setup = snapshot.get("active_setup")
        prev_setup    = self._last_snapshot.get("active_setup")

        if (current_setup and
                not current_setup.get("invalidated") and
                current_setup.get("grade") in ("A", "B")):
            setup_id = current_setup.get("id", "")
            key = f"setup_{setup_id}"
            if key not in self._fired_triggers:
                self._fired_triggers.add(key)
                triggers.append(self._build_trigger(
                    TriggerType.SETUP_FORMED, snapshot,
                    {
                        "setup":          current_setup,
                        "current_price":  snapshot.get("price"),
                        "direction":      snapshot.get("direction"),
                        "session_phase":  snapshot.get("phase"),
                        "confluence":     snapshot.get("confluence", {}),
                        "ote":            snapshot.get("ote_levels", {}),
                        "stdev":          snapshot.get("stdev_levels", {}),
                        "risk":           snapshot.get("risk", {}),
                        "brain_context":  snapshot.get("confluence", {}).get("brain_win_rate"),
                        "liquidity":      snapshot.get("liquidity_levels", {}),
                    },
                    grade=current_setup.get("grade")
                ))

        # OTE zone entered
        current_in_ote = bool(snapshot.get("confluence", {}).get("ote"))
        prev_in_ote    = bool(self._last_snapshot.get("confluence", {}).get("ote"))
        if current_in_ote and not prev_in_ote and current_setup:
            setup_id = current_setup.get("id", "")
            key = f"ote_entered_{setup_id}"
            if key not in self._fired_triggers:
                self._fired_triggers.add(key)
                triggers.append(self._build_trigger(
                    TriggerType.OTE_ENTERED, snapshot,
                    {
                        "current_price": snapshot.get("price"),
                        "ote":           snapshot.get("ote_levels", {}),
                        "setup":         current_setup,
                        "risk":          snapshot.get("risk", {}),
                    }
                ))

        # STDEV -2.0 level reached
        current_price = snapshot.get("price", 0)
        stdev         = snapshot.get("stdev_levels", {})
        if stdev and current_setup:
            direction = snapshot.get("direction", "none")
            stdev_2   = stdev.get("minus_2", 0) or 0
            setup_id  = current_setup.get("id", "")
            key       = f"stdev_reached_{setup_id}"

            reached = (
                (direction == "bull" and current_price >= stdev_2 > 0) or
                (direction == "bear" and current_price <= stdev_2 > 0)
            )
            if reached and key not in self._fired_triggers:
                self._fired_triggers.add(key)
                triggers.append(self._build_trigger(
                    TriggerType.STDEV_REACHED, snapshot,
                    {
                        "current_price": current_price,
                        "stdev":         stdev,
                        "setup":         current_setup,
                        "minus_2_5":     stdev.get("minus_2_5"),
                        "minus_4":       stdev.get("minus_4"),
                    }
                ))

        # Setup invalidated
        if (current_setup and current_setup.get("invalidated") and
                prev_setup and not prev_setup.get("invalidated")):
            key = f"invalidated_{current_setup.get('id', '')}"
            if key not in self._fired_triggers:
                self._fired_triggers.add(key)
                triggers.append(self._build_trigger(
                    TriggerType.SETUP_INVALIDATED, snapshot,
                    {
                        "setup":         current_setup,
                        "reason":        current_setup.get("invalidation_reason", "unknown"),
                        "current_price": current_price,
                    }
                ))

        self._last_snapshot = snapshot

        for trigger in triggers:
            for cb in self._callbacks:
                cb(trigger)

        return triggers

    def fire_manual(self, user_message: str, snapshot: dict) -> TriggerEvent:
        """Called when user asks a direct question."""
        return self._build_trigger(
            TriggerType.MANUAL_PROMPT, snapshot,
            {
                "user_message":  user_message,
                "current_price": snapshot.get("price"),
                "active_setup":  snapshot.get("active_setup"),
                "session_phase": snapshot.get("phase"),
            }
        )

    def fire_nightly_sync(self, analysis: dict) -> TriggerEvent:
        """Called by the daily sync at 5 PM EST."""
        return self._build_trigger(
            TriggerType.NIGHTLY_SYNC, {},
            {
                "date":        datetime.now().strftime("%Y-%m-%d"),
                "analysis":    analysis.get("summary", ""),
                "patterns":    analysis.get("patterns", []),
                "decay_flags": analysis.get("decay_flags", []),
            }
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_trigger(
        self,
        trigger_type: TriggerType,
        snapshot: dict,
        payload: dict,
        grade: Optional[str] = None,
    ) -> TriggerEvent:
        return TriggerEvent(
            type       = trigger_type,
            timestamp  = datetime.now(),
            payload    = payload,
            grade      = grade,
            use_claude = (trigger_type in CLAUDE_TRIGGERS),
        )

    def _is_new_session(self, snapshot: dict) -> bool:
        """True when ACCUMULATION phase appears for the first time on a new calendar date."""
        phase = snapshot.get("phase", "")
        today = snapshot.get("timestamp", "")[:10]
        return (
            phase == "ACCUMULATION"
            and today != ""
            and self._session_date != today
        )
