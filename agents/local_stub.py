from __future__ import annotations


class LocalModelStub:
    """
    Placeholder for the local Ollama model (Phase 4).
    Currently silent for all non-Claude triggers.
    Phase 4 will replace respond() with real local inference.
    """

    def __init__(self):
        self.active = False
        self.model  = ""

    def respond(self, trigger_type: str, payload: dict) -> str:
        if not self.active:
            return ""

        # Phase 4 implementation:
        # import ollama
        # response = ollama.chat(model=self.model, messages=[...])
        # return response["message"]["content"]
        return ""

    def activate(self, model: str = "llama3") -> None:
        """Called in Phase 4 to activate local inference."""
        self.active = True
        self.model  = model
        print(f"[LOCAL MODEL] Activated: {model}")
