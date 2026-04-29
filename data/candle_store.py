from __future__ import annotations
from collections import deque
from typing import Literal

Timeframe = Literal["1", "5", "15", "60", "240", "1W"]

# Map TradingView resolution strings to internal labels
TF_ALIASES = {
    "1":    "1m",
    "5":    "5m",
    "15":   "15m",
    "60":   "1H",
    "240":  "4H",
    "1W":   "1W",
    "D":    "1D",
}

BUFFER_SIZES: dict[str, int] = {
    "1m":  500,
    "5m":  500,
    "15m": 300,
    "1H":  200,
    "4H":  200,
    "1D":  100,
    "1W":  52,
}


class CandleStore:
    """
    In-memory ring buffer for OHLCV candles across multiple timeframes.
    Thread-safe reads (deques are atomic for append/pop in CPython).
    """

    def __init__(self):
        self._buffers: dict[str, deque] = {}
        for tf, size in BUFFER_SIZES.items():
            self._buffers[tf] = deque(maxlen=size)

    def push(self, candle: dict, timeframe: str) -> str:
        """
        Add a candle to the appropriate buffer.
        timeframe = TradingView resolution string ("15", "240", "1W") or internal label.
        Returns the normalized timeframe label.
        candle must have: {open, high, low, close, volume, timestamp}
        """
        label = TF_ALIASES.get(timeframe, timeframe)
        if label not in self._buffers:
            self._buffers[label] = deque(maxlen=200)
        self._buffers[label].append(candle)
        return label

    def get(self, timeframe: str, count: int | None = None) -> list[dict]:
        """Return candles oldest-first, optionally limited to last `count` bars."""
        label = TF_ALIASES.get(timeframe, timeframe)
        buf   = self._buffers.get(label, deque())
        candles = list(buf)
        if count is not None:
            candles = candles[-count:]
        return candles

    def latest(self, timeframe: str) -> dict | None:
        label = TF_ALIASES.get(timeframe, timeframe)
        buf   = self._buffers.get(label)
        return buf[-1] if buf else None

    def count(self, timeframe: str) -> int:
        label = TF_ALIASES.get(timeframe, timeframe)
        return len(self._buffers.get(label, []))

    def all_counts(self) -> dict[str, int]:
        return {tf: len(buf) for tf, buf in self._buffers.items()}
