from __future__ import annotations
from agents.alpha          import Alpha
from agents.beta           import Beta
from agents.trigger_engine import TriggerEngine, TriggerType, TriggerEvent
from agents.session_context import SessionContext
from agents.conversation   import Conversation
from agents.local_model    import LocalModel
from agents.narrator       import Narrator


class AgentOrchestrator:
    """
    Main orchestrator. Connects the structural engine to Alpha, Beta,
    and the Narrator (local Ollama model).

    Called from main.py on every candle close via process_snapshot().

    Priority:
    1. Claude triggers (Grade A/B setup, OTE, STDEV, invalidation, manual)
       — narrator yields while Claude speaks
    2. Local narration (phase transitions, sweeps, approaching levels)
       — only fires when Claude didn't and silence window allows
    """

    def __init__(self):
        self.session_ctx  = SessionContext()
        self.conversation = Conversation()
        self.trigger_eng  = TriggerEngine()
        self.alpha        = Alpha(self.session_ctx, self.conversation)
        self.beta         = Beta(self.session_ctx, self.conversation)

        # Phase 4 — local model layer
        self.local_model  = LocalModel()
        self.narrator     = Narrator(self.local_model, self.conversation)

        self._output_buffer: list[dict] = []

    # ------------------------------------------------------------------
    # Primary entry points
    # ------------------------------------------------------------------

    def process_snapshot(self, snapshot: dict) -> list[dict]:
        """
        Called on every candle close with the full state snapshot.
        Returns list of agent outputs (empty list if nothing fired).
        """
        outputs: list[dict] = []

        # 1. Evaluate for Claude triggers (high-priority)
        triggers = self.trigger_eng.evaluate(snapshot)

        for trigger in triggers:
            if trigger.use_claude:
                # Narrator steps back — Claude has the floor
                self.narrator.set_claude_active(True)

                # Track Grade A lifecycle so narrator stays silent throughout
                if trigger.type == TriggerType.SETUP_FORMED and trigger.grade == "A":
                    self.narrator.set_grade_a_active(True)
                if trigger.type == TriggerType.SETUP_INVALIDATED:
                    self.narrator.set_grade_a_active(False)

                output = self._run_claude_exchange(trigger)
                self.narrator.set_claude_active(False)

            else:
                # Low-priority triggers go to local model
                output = self._run_local_trigger(trigger)

            if output:
                outputs.append(output)

        # 2. Narrator gets the floor only when Claude didn't fire
        if not outputs:
            narration = self.narrator.evaluate(snapshot)
            if narration:
                outputs.append(narration)

        self._output_buffer.extend(outputs)
        return outputs

    def process_manual_prompt(self, user_message: str, snapshot: dict) -> dict:
        """
        Called when the trader asks a direct question.
        Always uses Claude regardless of trigger type.
        """
        trigger = self.trigger_eng.fire_manual(user_message, snapshot)
        self.conversation.add("user", user_message, "manual_prompt")
        self.narrator.set_claude_active(True)
        output = self._run_claude_exchange(trigger)
        self.narrator.set_claude_active(False)
        return output

    def process_nightly_sync(self, analysis: dict) -> dict:
        """Called by the 5 PM EST daily sync."""
        trigger = self.trigger_eng.fire_nightly_sync(analysis)
        return self._run_claude_exchange(trigger)

    # ------------------------------------------------------------------
    # State accessors
    # ------------------------------------------------------------------

    def get_recent_output(self, n: int = 10) -> list[dict]:
        return self._output_buffer[-n:]

    def reset_session(self) -> None:
        """Called at 6 PM EST when a new session opens."""
        self.conversation.reset_for_new_session()
        self.session_ctx.build(force=True)
        self.narrator.reset_session()
        self._output_buffer = []
        print("[AGENTS] Session reset. Memory reloaded.")

    # ------------------------------------------------------------------
    # Internal exchange runners
    # ------------------------------------------------------------------

    def _run_claude_exchange(self, trigger: TriggerEvent) -> dict:
        """Runs Alpha then Beta with the Claude API."""
        try:
            alpha_response = self.alpha.respond(
                trigger_type = trigger.type.value,
                payload      = trigger.payload,
            )
            beta_response = self.beta.respond(
                trigger_type         = trigger.type.value,
                payload              = trigger.payload,
                other_agent_response = f"Alpha: {alpha_response}",
            )
            return {
                "trigger":     trigger.type.value,
                "timestamp":   trigger.timestamp.isoformat(),
                "grade":       trigger.grade,
                "alpha":       alpha_response,
                "beta":        beta_response,
                "used_claude": True,
            }
        except Exception as e:
            print(f"[AGENT ERROR] {e}")
            return {
                "trigger":     trigger.type.value,
                "error":       str(e),
                "used_claude": True,
            }

    def _run_local_trigger(self, trigger: TriggerEvent) -> dict:
        """
        Runs local Ollama model for low-priority triggers.
        Falls back silently if Ollama not available.
        """
        output = self.local_model.narrate_exchange(
            trigger_type = trigger.type.value,
            payload      = trigger.payload,
            history      = self.conversation.get_history_for_prompt(),
        )
        if output:
            if output.get("alpha"):
                self.conversation.add("alpha", output["alpha"], trigger.type.value)
            if output.get("beta"):
                self.conversation.add("beta", output["beta"], trigger.type.value)
        return output
