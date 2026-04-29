from __future__ import annotations
import os
from pathlib import Path

import anthropic

from agents.session_context import SessionContext
from agents.conversation    import Conversation

client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

MAX_TOKENS = 350

PROMPTS_DIR = Path(__file__).parent / "prompts"


class BaseAgent:
    """
    Shared base for Alpha and Beta.
    Loads its system prompt once; session context is injected at call time
    from the cached SessionContext (never re-read from disk per trigger).
    """

    def __init__(
        self,
        name:               str,
        system_prompt_file: str,
        session_context:    SessionContext,
        conversation:       Conversation,
    ):
        self.name            = name
        self._system_prompt  = self._load_prompt(system_prompt_file)
        self._session_ctx    = session_context
        self._conversation   = conversation

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def respond(
        self,
        trigger_type:         str,
        payload:              dict,
        other_agent_response: str = "",
    ) -> str:
        """
        Generates a response to a trigger event.

        trigger_type           trigger name (matches filename in prompts/triggers/)
        payload                state delta for this event
        other_agent_response   if Alpha already spoke, Beta receives it as context
        """
        user_message = self._build_trigger_message(trigger_type, payload, other_agent_response)

        # Build full message list: conversation history + this trigger
        messages = self._conversation.get_as_claude_messages()
        messages.append({"role": "user", "content": user_message})

        # System prompt = identity + session memory (memory is cached, sent once)
        full_system = f"{self._system_prompt}\n\n---\n\n{self._session_ctx.get()}"

        response = client.messages.create(
            model      = "claude-sonnet-4-6",
            max_tokens = MAX_TOKENS,
            system     = full_system,
            messages   = messages,
        )

        content = response.content[0].text
        self._conversation.add(
            role         = self.name.lower(),
            content      = content,
            trigger_type = trigger_type,
        )
        return content

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_trigger_message(
        self,
        trigger_type:   str,
        payload:        dict,
        other_response: str,
    ) -> str:
        """Loads the trigger template and substitutes payload values."""
        template_path = PROMPTS_DIR / "triggers" / f"{trigger_type}.txt"

        if template_path.exists():
            template = template_path.read_text()
        else:
            template = "Analyze the current market state:\n{payload}"

        # Build a flat substitution dict of simple scalar values
        safe = {
            "payload":      self._safe_str(payload),
            "other_agent":  other_response,
        }
        for k, v in payload.items():
            if isinstance(v, (str, int, float, bool)):
                safe[k] = str(v)
            elif v is None:
                safe[k] = "N/A"
            else:
                safe[k] = self._safe_str(v)

        # Replace placeholders; leave any unmatched ones intact
        try:
            return template.format_map(_SafeDict(safe))
        except Exception:
            return f"Trigger: {trigger_type}\nPayload: {self._safe_str(payload)}"

    def _load_prompt(self, filename: str) -> str:
        path = PROMPTS_DIR / filename
        if path.exists():
            return path.read_text()
        return f"You are {self.name}, an LRS trading analyst."

    @staticmethod
    def _safe_str(obj) -> str:
        """Compact but readable serialisation of any payload value."""
        import json
        try:
            return json.dumps(obj, indent=2, default=str)
        except Exception:
            return str(obj)


class _SafeDict(dict):
    """Returns the original placeholder string for any missing key."""
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"
