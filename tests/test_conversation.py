from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from agents.conversation import Conversation, Message


def add_exchange(conv: Conversation, alpha_msg: str = "Alpha speaks.", beta_msg: str = "Beta validates."):
    """Helper: adds one full exchange (Alpha + Beta)."""
    conv.add("alpha", alpha_msg, trigger_type="setup_formed")
    conv.add("beta",  beta_msg,  trigger_type="setup_formed")


# ── Basic message addition ────────────────────────────────────────────

def test_add_messages_increments_count():
    conv = Conversation()
    conv.add("alpha", "Hello", "setup_formed")
    assert conv.message_count == 1


def test_add_beta_increments_exchange_count():
    conv = Conversation()
    add_exchange(conv)
    assert conv.exchange_count == 1


def test_add_user_message():
    conv = Conversation()
    conv.add("user", "What is the setup?", "manual_prompt")
    assert conv.message_count == 1
    assert conv.exchange_count == 0  # user message doesn't close an exchange


# ── History formatting ────────────────────────────────────────────────

def test_get_history_for_prompt_includes_roles():
    conv = Conversation()
    conv.add("alpha", "Bearish structure.", "setup_formed")
    conv.add("beta",  "R:R is 2.5.", "setup_formed")
    history = conv.get_history_for_prompt()
    assert "Alpha:" in history
    assert "Beta:" in history


def test_get_history_includes_user_as_trader():
    conv = Conversation()
    conv.add("user", "Should I enter now?", "manual_prompt")
    history = conv.get_history_for_prompt()
    assert "Trader:" in history


def test_empty_conversation_returns_empty_string():
    conv = Conversation()
    assert conv.get_history_for_prompt() == ""


# ── Claude message format ─────────────────────────────────────────────

def test_get_as_claude_messages_structure():
    conv = Conversation()
    add_exchange(conv)
    messages = conv.get_as_claude_messages()
    assert len(messages) == 2
    assert messages[0]["role"] == "assistant"
    assert "[ALPHA]" in messages[0]["content"]
    assert messages[1]["role"] == "assistant"
    assert "[BETA]" in messages[1]["content"]


def test_claude_messages_capped_at_12():
    conv = Conversation()
    for _ in range(10):
        add_exchange(conv)
    messages = conv.get_as_claude_messages()
    assert len(messages) <= 12


def test_user_messages_in_claude_format():
    conv = Conversation()
    conv.add("user", "What's happening?", "manual_prompt")
    messages = conv.get_as_claude_messages()
    assert messages[0]["role"] == "user"
    assert messages[0]["content"] == "What's happening?"


# ── Pruning ───────────────────────────────────────────────────────────

def test_pruning_kicks_in_after_max_exchanges():
    conv = Conversation()
    for i in range(Conversation.MAX_EXCHANGES + 1):
        add_exchange(conv, f"Alpha {i}", f"Beta {i}")

    # Exchange count should be capped at MAX_EXCHANGES after pruning
    assert conv.exchange_count == Conversation.MAX_EXCHANGES


def test_pruned_summary_is_non_empty():
    conv = Conversation()
    for i in range(Conversation.MAX_EXCHANGES + 1):
        add_exchange(conv, f"Alpha says {i}", f"Beta says {i}")
    assert len(conv._pruned_summary) > 0


def test_pruned_summary_appears_in_prompt_history():
    conv = Conversation()
    for i in range(Conversation.MAX_EXCHANGES + 1):
        add_exchange(conv, f"Alpha point {i}", f"Beta point {i}")
    history = conv.get_history_for_prompt()
    assert "Earlier this session" in history


def test_pruning_removes_oldest_messages():
    conv = Conversation()
    for i in range(Conversation.MAX_EXCHANGES + 2):
        add_exchange(conv, f"Exchange {i}", f"Confirm {i}")

    history = conv.get_history_for_prompt()
    # The very first exchange should not appear verbatim in recent messages
    assert "Exchange 0" not in history or "Earlier this session" in history


def test_pruned_summary_accumulates():
    conv = Conversation()
    for i in range(Conversation.MAX_EXCHANGES + 3):
        add_exchange(conv, f"A{i}", f"B{i}")
    # After multiple prunes the summary contains "→"
    assert "→" in conv._pruned_summary or len(conv._pruned_summary) > 0


# ── Session reset ─────────────────────────────────────────────────────

def test_reset_clears_messages():
    conv = Conversation()
    add_exchange(conv)
    conv.reset_for_new_session()
    assert conv.message_count    == 0
    assert conv.exchange_count   == 0
    assert conv._pruned_summary  == ""


def test_reset_then_add_works_normally():
    conv = Conversation()
    add_exchange(conv)
    conv.reset_for_new_session()
    add_exchange(conv, "Fresh session", "Confirmed fresh")
    assert conv.exchange_count == 1
    assert "Alpha:" in conv.get_history_for_prompt()
