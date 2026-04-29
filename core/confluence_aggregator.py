from __future__ import annotations
import json
import os
from dataclasses import dataclass, field
from typing import Optional

BRAIN_PATH = os.path.join(os.path.dirname(__file__), "..", "brain.json")

WEIGHTS = {
    "htf_structure":   20,
    "liquidity_swept": 20,
    "displacement":    15,
    "fvg_15m":         15,
    "fvg_4h":          10,
    "ote":             10,
    "stdev":            5,
    "killzone":         5,
}

GRADE_A_THRESHOLD = 75
GRADE_B_THRESHOLD = 50


@dataclass
class ConfluenceResult:
    # Raw boolean flags
    htf_structure_aligned: bool
    liquidity_swept:        bool
    displacement_valid:     bool
    fvg_15m_present:        bool
    fvg_4h_present:         bool
    ote_zone_hit:           bool
    stdev_confluence:       bool
    killzone_active:        bool

    # Derived
    score:       int
    grade:       str        # "A" | "B" | "C"
    fingerprint: str
    direction:   str        # "bull" | "bear" | "none"

    # Brain context (loaded from brain.json for this fingerprint)
    brain_win_rate:     Optional[float]
    brain_trade_count:  int
    is_quarantined:     bool
    brain_status:       str     # "HEALTHY" | "DECAYING" | "UNKNOWN"


class ConfluenceAggregator:
    """
    Combines all structural signals into a scored ConfluenceResult.

    Input: the state dict produced by StateSnapshot._build_preliminary_state()
    Output: ConfluenceResult with score, grade, fingerprint, brain context.
    """

    def __init__(self):
        self._brain: dict = {}
        self._load_brain()

    def _load_brain(self) -> None:
        try:
            with open(BRAIN_PATH, "r") as f:
                self._brain = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self._brain = {}

    def reload_brain(self) -> None:
        self._load_brain()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def aggregate(self, state: dict) -> ConfluenceResult:
        """
        state keys expected:
            phase           str
            killzone_window str | None
            is_killzone     bool
            swing_highs     list[SwingPoint]
            swing_lows      list[SwingPoint]
            displacement    DisplacementLeg | None
            liquidity       dict  (from LiquidityTracker.get_levels())
            fvgs_15m        list[dict]
            fvgs_4h         list[dict]
            ote_levels      dict | None
            price           float
            stdev_levels    dict | None
            direction_bias  str  "bull" | "bear" | "none"
        """
        direction = state.get("direction_bias", "none")

        htf_ok    = self._check_htf_structure(state, direction)
        liq_ok    = self._check_liquidity_swept(state)
        disp_ok   = self._check_displacement(state, direction)
        fvg15_ok  = self._check_fvg(state.get("fvgs_15m", []), state.get("price", 0))
        fvg4h_ok  = self._check_fvg(state.get("fvgs_4h", []), state.get("price", 0))
        ote_ok    = self._check_ote(state)
        stdev_ok  = self._check_stdev(state)
        kz_ok     = state.get("is_killzone", False)

        score = self._compute_score(htf_ok, liq_ok, disp_ok, fvg15_ok, fvg4h_ok, ote_ok, stdev_ok, kz_ok)
        grade = self._grade(score)
        fp    = self._build_fingerprint(liq_ok, fvg15_ok, fvg4h_ok, ote_ok, stdev_ok, state.get("phase", ""))

        brain_wr, brain_cnt, quarantine, brain_status = self._lookup_brain(fp)

        return ConfluenceResult(
            htf_structure_aligned = htf_ok,
            liquidity_swept       = liq_ok,
            displacement_valid    = disp_ok,
            fvg_15m_present       = fvg15_ok,
            fvg_4h_present        = fvg4h_ok,
            ote_zone_hit          = ote_ok,
            stdev_confluence      = stdev_ok,
            killzone_active       = kz_ok,
            score                 = score,
            grade                 = grade,
            fingerprint           = fp,
            direction             = direction,
            brain_win_rate        = brain_wr,
            brain_trade_count     = brain_cnt,
            is_quarantined        = quarantine,
            brain_status          = brain_status,
        )

    # ------------------------------------------------------------------
    # Individual signal checks
    # ------------------------------------------------------------------

    def _check_htf_structure(self, state: dict, direction: str) -> bool:
        """HTF structure = 4H FVG exists in the expected direction."""
        fvgs_4h = state.get("fvgs_4h", [])
        if not fvgs_4h or direction == "none":
            return False
        for fvg in fvgs_4h:
            if fvg.get("status") == "active":
                fvg_dir = fvg.get("direction", "")
                if (direction == "bull" and fvg_dir == "bull") or \
                   (direction == "bear" and fvg_dir == "bear"):
                    return True
        return False

    def _check_liquidity_swept(self, state: dict) -> bool:
        """At least one liquidity level has been swept this session."""
        liq = state.get("liquidity", {})
        sweep_log = liq.get("sweep_log", [])
        return len(sweep_log) > 0

    def _check_displacement(self, state: dict, direction: str) -> bool:
        """Displacement leg is valid and matches the bias direction."""
        disp = state.get("displacement")
        if disp is None:
            return False
        valid = getattr(disp, "valid", disp.get("valid", False) if isinstance(disp, dict) else False)
        disp_dir = getattr(disp, "direction", disp.get("direction", "") if isinstance(disp, dict) else "")
        return bool(valid) and disp_dir == direction

    def _check_fvg(self, fvgs: list, price: float) -> bool:
        """An active FVG exists and price is currently inside it."""
        for fvg in fvgs:
            if fvg.get("status") == "active":
                top    = fvg.get("top", 0)
                bottom = fvg.get("bottom", 0)
                if bottom <= price <= top:
                    return True
        return False

    def _check_ote(self, state: dict) -> bool:
        """Price is inside the OTE zone (0.62–0.79)."""
        ote = state.get("ote_levels")
        if not ote:
            return False
        price = state.get("price", 0)
        ote_low  = ote.get("ote_low",  0)
        ote_high = ote.get("ote_high", 0)
        return ote_low <= price <= ote_high

    def _check_stdev(self, state: dict) -> bool:
        """Primary STDEV target zone (-2.0 to -2.5) is visible / not yet hit."""
        stdev = state.get("stdev_levels")
        if not stdev:
            return False
        return stdev.get("minus_2") is not None and stdev.get("minus_2_5") is not None

    # ------------------------------------------------------------------
    # Scoring and grading
    # ------------------------------------------------------------------

    def _compute_score(self, htf, liq, disp, fvg15, fvg4h, ote, stdev, kz) -> int:
        total = 0
        if htf:   total += WEIGHTS["htf_structure"]
        if liq:   total += WEIGHTS["liquidity_swept"]
        if disp:  total += WEIGHTS["displacement"]
        if fvg15: total += WEIGHTS["fvg_15m"]
        if fvg4h: total += WEIGHTS["fvg_4h"]
        if ote:   total += WEIGHTS["ote"]
        if stdev: total += WEIGHTS["stdev"]
        if kz:    total += WEIGHTS["killzone"]
        return total

    def _grade(self, score: int) -> str:
        if score >= GRADE_A_THRESHOLD:
            return "A"
        if score >= GRADE_B_THRESHOLD:
            return "B"
        return "C"

    # ------------------------------------------------------------------
    # Fingerprint
    # ------------------------------------------------------------------

    def _build_fingerprint(self, liq: bool, fvg15: bool, fvg4h: bool, ote: bool,
                            stdev: bool, phase: str) -> str:
        parts = []
        if liq:   parts.append("liq_sweep")
        if fvg15: parts.append("15m_fvg")
        if fvg4h: parts.append("4h_fvg")
        if ote:   parts.append("ote")
        if stdev: parts.append("stdev")
        if phase and phase not in ("UNKNOWN", ""):
            parts.append(phase.lower())
        return "_".join(parts) if parts else "no_confluence"

    # ------------------------------------------------------------------
    # Brain lookup
    # ------------------------------------------------------------------

    def _lookup_brain(self, fingerprint: str):
        rates = self._brain.get("confluence_win_rates", {})
        if fingerprint not in rates:
            return None, 0, False, "UNKNOWN"
        entry  = rates[fingerprint]
        wr     = entry.get("win_rate")
        cnt    = entry.get("trades", 0)
        quar   = entry.get("quarantine", False)
        status = entry.get("status", "UNKNOWN")
        return wr, cnt, quar, status
