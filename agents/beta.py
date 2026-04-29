from __future__ import annotations
from agents.base_agent    import BaseAgent
from agents.session_context import SessionContext
from agents.conversation    import Conversation


class Beta(BaseAgent):
    """Quantitative Validator — speaks second, validates narrative with hard numbers."""

    def __init__(self, session_context: SessionContext, conversation: Conversation):
        super().__init__(
            name               = "Beta",
            system_prompt_file = "beta_system.txt",
            session_context    = session_context,
            conversation       = conversation,
        )
