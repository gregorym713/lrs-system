from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from unittest.mock import patch, MagicMock

from agents.local_model import LocalModel


# ── Connection behaviour ──────────────────────────────────────────────

def test_offline_when_ollama_not_running():
    """LocalModel must not crash when Ollama is unreachable."""
    with patch("agents.local_model._OLLAMA_AVAILABLE", True), \
         patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.list.side_effect = Exception("connection refused")
        lm = LocalModel()
        assert lm.active is False


def test_active_when_ollama_running():
    with patch("agents.local_model._OLLAMA_AVAILABLE", True), \
         patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.list.return_value = []
        lm = LocalModel()
        assert lm.active is True


def test_active_false_when_ollama_not_installed():
    with patch("agents.local_model._OLLAMA_AVAILABLE", False):
        lm = LocalModel()
        assert lm.active is False


# ── narrate() ─────────────────────────────────────────────────────────

def make_active_model() -> LocalModel:
    """Returns a LocalModel with Ollama mocked as available."""
    with patch("agents.local_model._OLLAMA_AVAILABLE", True), \
         patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.list.return_value = []
        lm = LocalModel()
    lm.active = True
    return lm


def test_narrate_returns_empty_when_inactive():
    lm = LocalModel.__new__(LocalModel)
    lm.model  = "llama3"
    lm.active = False
    result = lm.narrate("alpha", "accumulation", {})
    assert result == ""


def test_narrate_returns_string_when_active():
    lm = make_active_model()
    with patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.chat.return_value = {
            "message": {"content": "London is setting up."}
        }
        result = lm.narrate("alpha", "accumulation", {"phase": "ACCUMULATION"})
    assert result == "London is setting up."


def test_narrate_returns_empty_on_exception():
    lm = make_active_model()
    with patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.chat.side_effect = Exception("model not found")
        result = lm.narrate("alpha", "accumulation", {})
    assert result == ""


# ── narrate_exchange() ────────────────────────────────────────────────

def test_narrate_exchange_returns_empty_when_inactive():
    lm = make_active_model()
    lm.active = False
    result = lm.narrate_exchange("accumulation", {})
    assert result == {}


def test_narrate_exchange_both_agents():
    lm = make_active_model()
    with patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.chat.side_effect = [
            {"message": {"content": "Alpha sees bearish structure."}},
            {"message": {"content": "PDH at 21100."}},
        ]
        result = lm.narrate_exchange("accumulation", {"phase": "ACCUMULATION"})

    assert result["alpha"] == "Alpha sees bearish structure."
    assert result["beta"]  == "PDH at 21100."
    assert result["used_claude"] is False
    assert "trigger" in result


def test_narrate_exchange_empty_if_alpha_fails():
    lm = make_active_model()
    with patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.chat.side_effect = Exception("timeout")
        result = lm.narrate_exchange("accumulation", {})
    assert result == {}


def test_narrate_exchange_alpha_said_in_beta_payload():
    """Beta must receive alpha_said in its payload."""
    lm = make_active_model()
    received_payloads = []

    def fake_narrate(agent_name, trigger_type, payload, history=""):
        received_payloads.append((agent_name, payload))
        return f"{agent_name} response"

    lm.narrate = fake_narrate
    lm.narrate_exchange("accumulation", {"phase": "MANIPULATION"})

    beta_call = next(p for name, p in received_payloads if name == "beta")
    assert "alpha_said" in beta_call


# ── _compact_payload() ────────────────────────────────────────────────

def test_compact_payload_extracts_key_fields():
    lm = make_active_model()
    payload = {
        "current_price": 21000.0,
        "session_phase": "DISTRIBUTION",
        "irrelevant_deep_key": {"nested": "data"},
    }
    result = lm._compact_payload(payload)
    assert "21000.0" in result or "21000" in result
    assert "DISTRIBUTION" in result


def test_compact_payload_includes_liq_summary():
    lm = make_active_model()
    payload = {
        "liquidity_levels": {
            "PDH": {"status": "swept",  "price": 21100},
            "PDL": {"status": "active", "price": 20900},
        }
    }
    result = lm._compact_payload(payload)
    assert "PDH" in result
    assert "PDL" in result


def test_compact_payload_handles_empty():
    lm = make_active_model()
    result = lm._compact_payload({})
    assert isinstance(result, str)


# ── Template loading ──────────────────────────────────────────────────

def test_build_message_falls_back_when_no_template():
    lm = make_active_model()
    msg = lm._build_message("nonexistent_trigger", {"phase": "TEST"}, "")
    assert isinstance(msg, str)
    assert len(msg) > 0


def test_build_message_uses_template_when_exists():
    lm = make_active_model()
    msg = lm._build_message("accumulation", {"phase": "ACCUMULATION"}, "")
    assert "ACCUMULATION" in msg


# ── is_available() ────────────────────────────────────────────────────

def test_is_available_retries_connection():
    lm = make_active_model()
    lm.active = False
    with patch("agents.local_model._OLLAMA_AVAILABLE", True), \
         patch("agents.local_model._ollama") as mock_ollama:
        mock_ollama.list.return_value = []
        result = lm.is_available()
    assert result is True
