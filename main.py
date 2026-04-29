from __future__ import annotations
"""
LRS System — FastAPI Data Server
Receives TradingView webhook candles and exposes computed market state.
"""

import json
import os
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, field_validator

load_dotenv()

from data.candle_store  import CandleStore
from data.state_manager import StateManager
from core.state_snapshot import StateSnapshot
from agents import AgentOrchestrator
from tools.trade_closer  import close_trade, get_open_trades, get_trade_history
from tools.vault_importer import import_to_vault
from tools.vault_stats   import calculate_live_stats, get_overall_stats, print_report

app = FastAPI(title="LRS Data Server", version="1.0.0")

# ── API key security ──────────────────────────────────────────────────
# /health and /candle are intentionally unprotected (TradingView webhook).
# All other endpoints require X-API-Key header matching LRS_API_KEY in .env.

_API_KEY      = os.getenv("LRS_API_KEY", "")
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(x_api_key: str | None = Depends(_api_key_header)) -> None:
    if not _API_KEY:
        return  # Key not configured — open access (dev mode)
    if x_api_key != _API_KEY:
        raise HTTPException(status_code=403, detail="Invalid or missing API key")

store      = CandleStore()
state      = StateManager()
snapshot   = StateSnapshot()
orchestrator = AgentOrchestrator()


@app.on_event("startup")
async def startup_event():
    from automation.scheduler import start_scheduler
    start_scheduler()
    print("[MAIN] Autonomous learning loop started. Self-evolution active.")


# ------------------------------------------------------------------
# Webhook payload model
# ------------------------------------------------------------------

class CandlePayload(BaseModel):
    symbol:    str
    timeframe: str
    open:      float
    high:      float
    low:       float
    close:     float
    volume:    float
    timestamp: int   # Unix ms

    @field_validator("timeframe")
    @classmethod
    def normalize_timeframe(cls, v: str) -> str:
        return v.strip()


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------

@app.get("/health")
def health():
    return {
        "status":      "ok",
        "server_time": datetime.utcnow().isoformat() + "Z",
        "candle_counts": store.all_counts(),
    }


@app.post("/candle")
def receive_candle(payload: CandlePayload):
    """
    Receives a closed candle from TradingView webhook.
    Updates all live state: liquidity levels, FVGs, setup invalidation checks.
    """
    candle = {
        "open":      payload.open,
        "high":      payload.high,
        "low":       payload.low,
        "close":     payload.close,
        "volume":    payload.volume,
        "timestamp": payload.timestamp,
    }

    label   = store.push(candle, payload.timeframe)
    changes = state.on_candle(candle, payload.timeframe)

    # Phase 2: structural analysis on every 15m / 4H candle close
    snap = None
    tf_norm = payload.timeframe.strip().lower()
    if tf_norm in ("15", "15m"):
        snap = snapshot.build(candle, timeframe="15m", price=payload.close)
    elif tf_norm in ("240", "4h"):
        snap = snapshot.build(candle, timeframe="4h", price=payload.close)

    # Phase 3: trigger-based agent evaluation (only fires on meaningful events)
    agent_outputs: list[dict] = []
    if snap is not None:
        agent_outputs = orchestrator.process_snapshot(snap)

    return {
        "success":       True,
        "symbol":        payload.symbol,
        "timeframe":     label,
        "changes":       changes,
        "phase":         state.session.get_phase().value,
        "snapshot":      snap,
        "agent_outputs": agent_outputs,
    }


@app.get("/state", dependencies=[Depends(verify_api_key)])
def get_state():
    """Returns the Phase 1 market state (liquidity, FVGs, setups, brain)."""
    return state.snapshot()


@app.get("/snapshot", dependencies=[Depends(verify_api_key)])
def get_snapshot(price: float = 0.0):
    """
    Returns the full Phase 2 structural snapshot:
    AMD phase, swings, displacement, confluence score, risk levels.
    Pass ?price=21000 for real-time OTE/STDEV calculations.
    """
    from core.agent_context import build_agent_context
    if not snapshot._candles["15m"]:
        return {"error": "No 15m candles received yet. Send candles via POST /candle first."}
    last_candle = snapshot._candles["15m"][-1]
    return snapshot.build(
        last_candle,
        timeframe="15m",
        price=price or last_candle["close"],
    )


@app.get("/agents/status", dependencies=[Depends(verify_api_key)])
def agent_status():
    """
    Returns status of both agent layers.
    Use this to confirm Ollama is running before a session.
    """
    return {
        "claude_api":             "active",
        "local_model":            "active" if orchestrator.local_model.is_available() else "offline",
        "local_model_name":       orchestrator.local_model.model,
        "narrator_active":        True,
        "session_context_built":  bool(orchestrator.session_ctx.get()),
        "conversation_exchanges": orchestrator.conversation.exchange_count,
    }


@app.get("/agents/feed", dependencies=[Depends(verify_api_key)])
def get_agent_feed():
    """Returns recent agent dialogue for display."""
    return {
        "outputs":      orchestrator.get_recent_output(20),
        "conversation": orchestrator.conversation.get_history_for_prompt(),
    }


class AskPayload(BaseModel):
    message: str


@app.post("/agents/ask", dependencies=[Depends(verify_api_key)])
def ask_agents(payload: AskPayload):
    """Trader asks Alpha and Beta a direct question."""
    if not snapshot._candles["15m"]:
        raise HTTPException(400, "No candle data yet. Send candles via POST /candle first.")
    last_candle = snapshot._candles["15m"][-1]
    current_snap = snapshot.build(last_candle, timeframe="15m", price=last_candle["close"])
    return orchestrator.process_manual_prompt(payload.message, current_snap)


@app.post("/agents/reset", dependencies=[Depends(verify_api_key)])
def reset_agents():
    """Reset agent session — called automatically at 6 PM EST or manually."""
    orchestrator.reset_session()
    return {"status": "session reset"}


@app.get("/fvgs", dependencies=[Depends(verify_api_key)])
def get_fvgs(timeframe: str | None = None):
    """
    Returns active FVGs.
    Optional ?timeframe=15m|4H|1W query param to filter.
    """
    valid_tfs = {"15m", "4H", "1W"}
    if timeframe and timeframe not in valid_tfs:
        raise HTTPException(400, f"timeframe must be one of {valid_tfs}")

    fvgs = state.fvg.get_active(timeframe)  # type: ignore[arg-type]
    return {
        "count": len(fvgs),
        "fvgs":  fvgs,
    }


@app.get("/setup", dependencies=[Depends(verify_api_key)])
def get_setup():
    """Returns active setup objects if any are forming."""
    setups = [
        {
            "id":        s.id,
            "grade":     s.grade,
            "score":     s.score,
            "direction": s.direction,
            "stop_loss": s.stop_loss,
            "target":    s.primary_target,
            "swept":     s.swept_level,
            "created_at": s.created_at,
        }
        for s in state.active_setups
    ]
    return {
        "count":  len(setups),
        "setups": setups,
    }


@app.get("/brain", dependencies=[Depends(verify_api_key)])
def get_brain():
    """Returns current brain state — what agents will read next session."""
    brain_path = Path("brain.json")
    if brain_path.exists():
        with open(brain_path) as f:
            return json.load(f)
    return state.get_brain()


@app.post("/brain/save", dependencies=[Depends(verify_api_key)])
def save_brain():
    state.save_brain()
    return {"success": True}


# ------------------------------------------------------------------
# Phase 5 — Trade lifecycle & vault
# ------------------------------------------------------------------

class CloseTradePayload(BaseModel):
    trade_id:    str
    exit_price:  float
    exit_reason: str


@app.post("/trades/close", dependencies=[Depends(verify_api_key)])
def close_trade_endpoint(payload: CloseTradePayload):
    """Close an open trade and write result to trades.json."""
    try:
        trade = close_trade(payload.trade_id, payload.exit_price, payload.exit_reason)
        return {"success": True, "trade": trade}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/trades/open", dependencies=[Depends(verify_api_key)])
def list_open_trades():
    """Returns all trades currently open (no exit price set)."""
    return {"trades": get_open_trades()}


@app.get("/trades/history", dependencies=[Depends(verify_api_key)])
def list_trade_history(limit: int = 50):
    """Returns the most recent N closed trades, newest first."""
    return {"trades": get_trade_history(limit=limit)}


@app.post("/vault/import", dependencies=[Depends(verify_api_key)])
def vault_import():
    """
    Converts trades.json → vault.csv.
    Safe to call multiple times — overwrites vault.csv from the canonical source.
    """
    return import_to_vault()


@app.get("/vault/stats", dependencies=[Depends(verify_api_key)])
def vault_stats(window: int = 0):
    """
    Returns per-pattern stats and overall performance from vault.csv.
    Pass ?window=20 to use rolling window (0 = all-time).
    """
    w       = window if window > 0 else None
    stats   = calculate_live_stats(window=w)
    overall = get_overall_stats()
    return {
        "overall": {
            "total_trades": overall.total_trades,
            "win_rate":     overall.win_rate,
            "avg_r":        overall.avg_r,
            "total_r":      overall.total_r,
            "tier":         overall.tier,
            "by_grade":     overall.by_grade,
            "by_phase":     overall.by_phase,
        },
        "patterns": {
            fp: {
                "trades":     s.trades,
                "win_rate":   s.win_rate,
                "avg_r":      s.avg_r,
                "tier":       s.tier,
                "quarantine": s.quarantine,
            }
            for fp, s in stats.items()
        },
    }


@app.get("/vault/report", dependencies=[Depends(verify_api_key)])
def vault_report():
    """Returns the vault report as plain text (same as manage.sh stats)."""
    import io
    import sys
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    print_report()
    sys.stdout = old_stdout
    return {"report": buf.getvalue()}


@app.get("/decay/{pattern_key}", dependencies=[Depends(verify_api_key)])
def check_decay(pattern_key: str, window: int = 20):
    return state.check_edge_decay(pattern_key, window)


@app.get("/memory", dependencies=[Depends(verify_api_key)])
def get_memory():
    """Returns PERSISTENT_MEMORY.md — the agent identity file."""
    mem_path = Path("PERSISTENT_MEMORY.md")
    if not mem_path.exists():
        raise HTTPException(404, "PERSISTENT_MEMORY.md not yet generated. Run POST /sync first.")
    return {"memory": mem_path.read_text()}


@app.post("/sync", dependencies=[Depends(verify_api_key)])
def manual_sync():
    """Manually trigger the daily sync. Useful for testing and first-run setup."""
    from automation.daily_sync import run_daily_sync
    return run_daily_sync()


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", 8000)),
        reload=False,
    )
