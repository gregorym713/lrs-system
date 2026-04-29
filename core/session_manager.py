from __future__ import annotations
from datetime import datetime, time
from enum import Enum
from zoneinfo import ZoneInfo

EST = ZoneInfo("America/New_York")


class AMDPhase(str, Enum):
    PRE_SESSION      = "PRE_SESSION"       # 5:00 PM – 6:00 PM EST (brain sync)
    ACCUMULATION     = "ACCUMULATION"      # 7:00 PM – 1:00 AM EST
    MANIPULATION     = "MANIPULATION"      # 1:00 AM – 7:00 AM EST
    DISTRIBUTION     = "DISTRIBUTION"      # 7:00 AM – 1:00 PM EST
    POST_DISTRIBUTION = "POST_DISTRIBUTION" # 1:00 PM – 5:00 PM EST


KILLZONE_WINDOWS = ["08:00", "08:30", "09:00", "09:30"]


class SessionManager:
    """
    Tracks session boundaries and AMD phase for a 6 PM – 5 PM EST trading day.
    Session start: 6:00 PM EST. Brain sync / nightly reset: 5:00–6:00 PM EST.
    """

    def __init__(self):
        self._distribution_triggered_by: str | None = None  # which killzone fired

    def now_est(self) -> datetime:
        return datetime.now(EST)

    def get_phase(self, dt: datetime | None = None) -> AMDPhase:
        dt = (dt or self.now_est()).astimezone(EST)
        t = dt.time()

        # PRE_SESSION: 5:00 PM – 6:00 PM
        if time(17, 0) <= t < time(18, 0):
            return AMDPhase.PRE_SESSION

        # ACCUMULATION: 7:00 PM – 1:00 AM (spans midnight)
        if t >= time(19, 0) or t < time(1, 0):
            return AMDPhase.ACCUMULATION

        # MANIPULATION: 1:00 AM – 7:00 AM
        if time(1, 0) <= t < time(7, 0):
            return AMDPhase.MANIPULATION

        # DISTRIBUTION: 7:00 AM – 1:00 PM
        if time(7, 0) <= t < time(13, 0):
            return AMDPhase.DISTRIBUTION

        # POST_DISTRIBUTION: 1:00 PM – 5:00 PM
        return AMDPhase.POST_DISTRIBUTION

    def get_session_date(self, dt: datetime | None = None) -> str:
        """
        Returns the logical session date string (YYYY-MM-DD).
        Sessions start at 6 PM, so anything before 6 PM belongs to yesterday's session label.
        """
        dt = (dt or self.now_est()).astimezone(EST)
        # If before 6 PM, session date is today; if after 6 PM it rolls to next calendar day
        if dt.time() >= time(18, 0):
            from datetime import timedelta
            session_date = dt.date() + timedelta(days=1)
        else:
            session_date = dt.date()
        return session_date.isoformat()

    def is_in_killzone(self, dt: datetime | None = None) -> tuple[bool, str | None]:
        """Returns (True, window_label) if currently in a killzone minute."""
        dt = (dt or self.now_est()).astimezone(EST)
        label = dt.strftime("%H:%M")
        if label in KILLZONE_WINDOWS:
            return True, label
        return False, None

    def record_distribution_trigger(self, window: str) -> None:
        """Call when the distribution move fires at a specific killzone window."""
        if window in KILLZONE_WINDOWS:
            self._distribution_triggered_by = window

    def get_distribution_trigger(self) -> str | None:
        return self._distribution_triggered_by

    def reset_daily(self) -> None:
        """Call at 6 PM EST session open."""
        self._distribution_triggered_by = None

    def state_snapshot(self, dt: datetime | None = None) -> dict:
        dt = dt or self.now_est()
        in_kz, kz_label = self.is_in_killzone(dt)
        return {
            "current_time_est":     dt.astimezone(EST).isoformat(),
            "phase":                self.get_phase(dt).value,
            "session_date":         self.get_session_date(dt),
            "in_killzone":          in_kz,
            "killzone_window":      kz_label,
            "distribution_trigger": self._distribution_triggered_by,
        }
