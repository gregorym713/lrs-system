from __future__ import annotations
import json
from pathlib import Path
from typing import Optional

try:
    import ollama as _ollama
    _OLLAMA_AVAILABLE = True
except ImportError:
    _OLLAMA_AVAILABLE = False

PROMPTS_DIR = Path(__file__).parent / "prompts"


class LocalModel:
    """
    Runs Alpha and Beta narration locally via Ollama.
    Zero API cost. Runs on your machine.

    Handles all low-priority, continuous narration triggers.
    Falls back silently if Ollama is not running or not installed.

    Recommended model: llama3 (good reasoning, fast on M-series Mac)
    Alternative: mistral (lighter, faster, slightly less coherent)
    """

    DEFAULT_MODEL = "llama3"
    MAX_TOKENS    = 200     # shorter than Claude — narration only, not deep analysis

    def __init__(self, model: str = DEFAULT_MODEL):
        self.model  = model
        self.active = False
        self._check_connection()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def narrate(
        self,
        agent_name:   str,
        trigger_type: str,
        payload:      dict,
        history:      str = "",
    ) -> str:
        """
        Generates narration for a single agent (Alpha or Beta).
        Returns empty string if Ollama is unavailable.
        """
        if not self.active:
            return ""

        try:
            system_prompt = self._load_system(agent_name)
            user_message  = self._build_message(trigger_type, payload, history)

            response = _ollama.chat(
                model   = self.model,
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_message},
                ],
                options = {
                    "num_predict": self.MAX_TOKENS,
                    "temperature": 0.7,
                    "top_p":       0.9,
                },
            )
            return response["message"]["content"].strip()

        except Exception as e:
            print(f"[LOCAL MODEL] narrate error: {e}")
            return ""

    def narrate_exchange(
        self,
        trigger_type: str,
        payload:      dict,
        history:      str = "",
    ) -> dict:
        """
        Runs both Alpha and Beta locally.
        Alpha speaks first; Beta receives Alpha's output as additional context.
        Returns dict with both responses, or empty dict if unavailable.
        """
        if not self.active:
            return {}

        alpha_response = self.narrate("alpha", trigger_type, payload, history)
        if not alpha_response:
            return {}

        beta_payload   = {**payload, "alpha_said": alpha_response}
        beta_response  = self.narrate("beta", trigger_type, beta_payload, history)

        return {
            "trigger":     trigger_type,
            "alpha":       alpha_response,
            "beta":        beta_response,
            "used_claude": False,
            "model":       self.model,
        }

    def is_available(self) -> bool:
        """Returns True if Ollama is reachable. Retries connection once if stale."""
        if not self.active:
            self._check_connection()
        return self.active

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_connection(self) -> None:
        """Silently probe Ollama. Sets self.active without raising."""
        if not _OLLAMA_AVAILABLE:
            self.active = False
            print("[LOCAL MODEL] ollama package not installed. Local narration disabled.")
            return
        try:
            _ollama.list()
            self.active = True
            print(f"[LOCAL MODEL] Ollama connected. Model: {self.model}")
        except Exception:
            self.active = False
            print("[LOCAL MODEL] Ollama not running. Local narration disabled.")
            print("[LOCAL MODEL] Start with: ollama serve")

    def _load_system(self, agent_name: str) -> str:
        path = PROMPTS_DIR / f"local_{agent_name}.txt"
        if path.exists():
            return path.read_text()
        return f"You are {agent_name}, an LRS trading analyst. Be brief — one sentence."

    def _build_message(
        self,
        trigger_type: str,
        payload:      dict,
        history:      str,
    ) -> str:
        """Loads narration template and substitutes payload values."""
        template_path = PROMPTS_DIR / "narration" / f"{trigger_type}.txt"

        template = (
            template_path.read_text()
            if template_path.exists()
            else "Current market state: {payload_summary}"
        )

        payload_summary = self._compact_payload(payload)

        # Trim history to last 6 lines so local model stays light
        recent_history = ""
        if history:
            lines          = history.strip().split("\n")
            recent_history = "\n".join(lines[-6:]) if len(lines) > 6 else history

        safe: dict[str, str] = {
            "payload_summary": payload_summary,
            "history":         recent_history,
        }
        for k, v in payload.items():
            if isinstance(v, (str, int, float, bool)):
                safe[k] = str(v)
            elif v is None:
                safe[k] = "N/A"
            else:
                try:
                    safe[k] = json.dumps(v, default=str)
                except Exception:
                    safe[k] = str(v)

        try:
            return template.format_map(_SafeDict(safe))
        except Exception:
            return f"Trigger: {trigger_type}\nState: {payload_summary}"

    def _compact_payload(self, payload: dict) -> str:
        """Strips payload to key scalars so local model context stays small."""
        key_fields = [
            "current_price", "session_phase", "killzone_window",
            "swept_level", "direction", "grade", "score",
            "phase", "window", "message", "alpha_said",
        ]
        compact: dict = {k: payload[k] for k in key_fields if k in payload}

        # Liquidity summary
        liq = payload.get("liquidity_levels", {})
        if liq:
            compact["swept_levels"]  = [k for k, v in liq.items()
                                         if isinstance(v, dict) and v.get("status") == "swept"]
            compact["active_levels"] = [k for k, v in liq.items()
                                         if isinstance(v, dict) and v.get("status") == "active"]

        # FVG summary
        fvgs = payload.get("active_fvgs", {})
        if fvgs:
            compact["fvg_15m_count"] = len(fvgs.get("15m", []))
            compact["fvg_4h_count"]  = len(fvgs.get("4H",  []))

        try:
            return json.dumps(compact, indent=2)
        except Exception:
            return str(compact)


class _SafeDict(dict):
    """Returns the original placeholder for any missing key."""
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"
