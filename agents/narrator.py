from __future__ import annotations
from datetime import datetime
from zoneinfo import ZoneInfo

from agents.local_model import LocalModel
from agents.conversation import Conversation

EST = ZoneInfo("America/New_York")

# Minimum minutes between any two local narrations
_SILENCE_MINUTES    = 5
# Minutes of silence required before an idle "no_setup" update fires
_IDLE_SILENCE_MINS  = 30
# Ticks within a level = "approaching"
_APPROACH_TICKS     = 5
_TICK_SIZE          = 0.25


class Narrator:
    """
    Manages continuous narration via the local Ollama model.

    Rules:
    - Narrates AMD phase transitions
    - Narrates killzone window openings (only when local triggers fire, not Claude)
    - Narrates first sweep of each liquidity level
    - Narrates when price is within 5 ticks of an active level
    - Minimum 5-minute silence between any two narrations
    - Goes completely silent when Claude has the floor (_claude_active)
    - Goes completely silent during a Grade A setup lifecycle (_active_grade_a)
    - Periodic "nothing forming" update at most once per 30 min during DISTRIBUTION
    """

    def __init__(self, local_model: LocalModel, conversation: Conversation):
        self._model        = local_model
        self._conversation = conversation

        self._last_narration:        datetime | None = None
        self._last_phase:            str | None      = None
        self._last_window:           str | None      = None
        self._approaching:           set[str]        = set()
        self._swept_narrated:        set[str]        = set()
        self._claude_active:         bool            = False
        self._active_grade_a:        bool            = False

    # ------------------------------------------------------------------
    # Control flags (set by AgentOrchestrator)
    # ------------------------------------------------------------------

    def set_claude_active(self, active: bool) -> None:
        """Called when Claude starts/finishes responding — narrator yields."""
        self._claude_active = active

    def set_grade_a_active(self, active: bool) -> None:
        """Called when a Grade A setup forms or is invalidated."""
        self._active_grade_a = active

    # ------------------------------------------------------------------
    # Primary evaluation
    # ------------------------------------------------------------------

    def evaluate(self, snapshot: dict) -> dict:
        """
        Called on every candle close.
        Decides whether the local model should narrate.
        Returns narration output dict or empty dict.
        """
        if self._claude_active or self._active_grade_a:
            return {}

        if not self._model.is_available():
            return {}

        if not self._can_narrate():
            return {}

        history = self._conversation.get_history_for_prompt()

        # Priority order — return after first successful narration

        out = self._check_phase_transition(snapshot, history)
        if out:
            return out

        out = self._check_killzone(snapshot, history)
        if out:
            return out

        out = self._check_new_sweep(snapshot, history)
        if out:
            return out

        out = self._check_approaching_level(snapshot, history)
        if out:
            return out

        out = self._check_idle(snapshot, history)
        if out:
            return out

        return {}

    # ------------------------------------------------------------------
    # Narration checks
    # ------------------------------------------------------------------

    def _check_phase_transition(self, snapshot: dict, history: str) -> dict:
        phase = snapshot.get("phase") or snapshot.get("session_phase")
        if phase == self._last_phase:
            return {}

        self._last_phase = phase
        template_map = {
            "ACCUMULATION": "accumulation",
            "MANIPULATION": "manipulation",
            "DISTRIBUTION": "distribution_open",
        }
        template = template_map.get(phase or "")
        if not template:
            return {}

        return self._narrate_and_record(template, snapshot, history)

    def _check_killzone(self, snapshot: dict, history: str) -> dict:
        window = snapshot.get("killzone_window")
        if not window or window == self._last_window:
            return {}

        self._last_window = window
        payload = {
            **snapshot,
            "window":   window,
            "8_candle": snapshot.get("amd_8_candle", {}),
        }
        return self._narrate_and_record("killzone_alert", payload, history)

    def _check_new_sweep(self, snapshot: dict, history: str) -> dict:
        liquidity = snapshot.get("liquidity_levels", {})
        for level, data in liquidity.items():
            if not isinstance(data, dict):
                continue
            if data.get("status") == "swept" and level not in self._swept_narrated:
                self._swept_narrated.add(level)
                payload = {
                    "swept_level":   level,
                    "swept_price":   data.get("price"),
                    "current_price": snapshot.get("price"),
                    "session_phase": snapshot.get("phase") or snapshot.get("session_phase"),
                    "active_fvgs":   {
                        "15m": snapshot.get("fvgs_15m", []),
                        "4H":  snapshot.get("fvgs_4h",  []),
                    },
                }
                return self._narrate_and_record("level_swept", payload, history)
        return {}

    def _check_approaching_level(self, snapshot: dict, history: str) -> dict:
        price     = snapshot.get("price", 0)
        liquidity = snapshot.get("liquidity_levels", {})
        threshold = _APPROACH_TICKS * _TICK_SIZE

        for level, data in liquidity.items():
            if not isinstance(data, dict):
                continue
            if data.get("status") != "active":
                continue

            level_price = data.get("price", 0) or 0
            distance    = abs(price - level_price)
            key         = f"approaching_{level}"

            if distance <= threshold and key not in self._approaching:
                self._approaching.add(key)
                payload = {
                    "level_name":    level,
                    "level_price":   level_price,
                    "current_price": price,
                    "distance_ticks": round(distance / _TICK_SIZE, 1),
                    "session_phase": snapshot.get("phase") or snapshot.get("session_phase"),
                    "active_fvgs":   {
                        "15m": snapshot.get("fvgs_15m", []),
                        "4H":  snapshot.get("fvgs_4h",  []),
                    },
                    "8_candle": snapshot.get("amd_8_candle", {}),
                }
                return self._narrate_and_record("approaching_level", payload, history)

            elif distance > threshold * 3:
                self._approaching.discard(key)

        return {}

    def _check_idle(self, snapshot: dict, history: str) -> dict:
        """Fires at most once per 30 min during DISTRIBUTION with no active setup."""
        phase = snapshot.get("phase") or snapshot.get("session_phase")
        if phase != "DISTRIBUTION":
            return {}

        setup = snapshot.get("active_setup")
        if setup and not setup.get("invalidated"):
            return {}

        if self._last_narration is not None:
            elapsed = (datetime.now(EST) - self._last_narration).total_seconds() / 60
            if elapsed < _IDLE_SILENCE_MINS:
                return {}

        payload = {
            "current_price":   snapshot.get("price"),
            "session_phase":   phase,
            "liquidity_levels": snapshot.get("liquidity_levels", {}),
            "active_fvgs": {
                "15m": snapshot.get("fvgs_15m", []),
                "4H":  snapshot.get("fvgs_4h",  []),
            },
            "8_candle": snapshot.get("amd_8_candle", {}),
        }
        return self._narrate_and_record("no_setup", payload, history)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _can_narrate(self) -> bool:
        if self._last_narration is None:
            return True
        elapsed = (datetime.now(EST) - self._last_narration).total_seconds() / 60
        return elapsed >= _SILENCE_MINUTES

    def _narrate_and_record(
        self,
        trigger_type: str,
        payload:      dict,
        history:      str,
    ) -> dict:
        out = self._model.narrate_exchange(trigger_type, payload, history)
        if not out:
            return {}

        self._last_narration = datetime.now(EST)

        if out.get("alpha"):
            self._conversation.add("alpha", out["alpha"], trigger_type)
        if out.get("beta"):
            self._conversation.add("beta", out["beta"], trigger_type)

        return out

    def reset_session(self) -> None:
        self._last_narration   = None
        self._last_phase       = None
        self._last_window      = None
        self._approaching      = set()
        self._swept_narrated   = set()
        self._claude_active    = False
        self._active_grade_a   = False
