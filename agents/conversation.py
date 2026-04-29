from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Message:
    role:         str       # "alpha" | "beta" | "user" | "system"
    content:      str
    trigger_type: str
    timestamp:    datetime = field(default_factory=datetime.now)


class Conversation:
    """
    Manages the Alpha/Beta dialogue history.
    Prunes to last MAX_EXCHANGES trigger cycles to control token usage.
    Summarizes pruned history rather than dropping it.

    One exchange = one trigger cycle (Alpha response + Beta response).
    """

    MAX_EXCHANGES = 6

    def __init__(self):
        self._messages:       list[Message] = []
        self._pruned_summary: str           = ""
        self._exchange_count: int           = 0

    def add(self, role: str, content: str, trigger_type: str = "") -> None:
        msg = Message(role=role, content=content, trigger_type=trigger_type)
        self._messages.append(msg)

        # Beta's response closes each exchange
        if role == "beta":
            self._exchange_count += 1
            self._maybe_prune()

    def get_history_for_prompt(self) -> str:
        """
        Returns conversation history formatted for injection into prompts.
        Includes pruned summary + recent exchanges.
        """
        history = ""

        if self._pruned_summary:
            history += f"[Earlier this session: {self._pruned_summary}]\n\n"

        role_labels = {"alpha": "Alpha", "beta": "Beta", "user": "Trader"}
        for msg in self._messages:
            prefix = role_labels.get(msg.role, msg.role)
            history += f"{prefix}: {msg.content}\n\n"

        return history.strip()

    def get_as_claude_messages(self) -> list[dict]:
        """
        Returns history formatted as Claude API message objects.
        Used for conversation continuity in API calls.
        Capped at the last 12 messages to bound token usage.
        """
        messages = []
        for msg in self._messages[-12:]:
            if msg.role in ("alpha", "beta"):
                messages.append({
                    "role":    "assistant",
                    "content": f"[{msg.role.upper()}]: {msg.content}",
                })
            elif msg.role == "user":
                messages.append({
                    "role":    "user",
                    "content": msg.content,
                })
        return messages

    def reset_for_new_session(self) -> None:
        self._messages       = []
        self._pruned_summary = ""
        self._exchange_count = 0

    @property
    def exchange_count(self) -> int:
        return self._exchange_count

    @property
    def message_count(self) -> int:
        return len(self._messages)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _maybe_prune(self) -> None:
        """Remove the oldest exchange when over the limit."""
        if self._exchange_count <= self.MAX_EXCHANGES:
            return

        # Summarise the two oldest messages before removing them
        oldest = self._messages[:2]
        parts  = []
        for msg in oldest:
            snippet = msg.content[:100] + "…" if len(msg.content) > 100 else msg.content
            parts.append(f"{msg.role}: {snippet}")

        new_summary = " | ".join(parts)
        self._pruned_summary = (
            (self._pruned_summary + " → " + new_summary)
            if self._pruned_summary
            else new_summary
        )

        self._messages       = self._messages[2:]
        self._exchange_count = self.MAX_EXCHANGES
