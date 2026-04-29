from __future__ import annotations
from agents.base_agent    import BaseAgent
from agents.session_context import SessionContext
from agents.conversation    import Conversation


class Alpha(BaseAgent):
    """Lead Strategist — speaks first on every trigger, focuses on narrative."""

    def __init__(self, session_context: SessionContext, conversation: Conversation):
        super().__init__(
            name               = "Alpha",
            system_prompt_file = "alpha_system.txt",
            session_context    = session_context,
            conversation       = conversation,
        )
