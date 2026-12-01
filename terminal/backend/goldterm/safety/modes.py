"""The five execution modes and what each one may do."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Mode(str, Enum):
    ANALYSIS_ONLY = "analysis_only"
    SIGNAL_ONLY = "signal_only"
    PAPER = "paper"
    MANUAL_APPROVAL = "manual_approval"
    AUTOMATED_LIVE = "automated_live"


@dataclass(frozen=True)
class ModeInfo:
    can_signal: bool
    venue: str  # "none", "paper" or "live"
    needs_human_approval: bool
    description: str


MODE_INFO = {
    Mode.ANALYSIS_ONLY: ModeInfo(False, "none", False, "Analysis and commentary only. No signals, no orders."),
    Mode.SIGNAL_ONLY: ModeInfo(True, "none", False, "Signals and proposals are shown. No orders of any kind."),
    Mode.PAPER: ModeInfo(True, "paper", False, "Orders go to the simulated paper venue after risk approval."),
    Mode.MANUAL_APPROVAL: ModeInfo(True, "live", True, "Real orders, each only after an explicit human approval."),
    Mode.AUTOMATED_LIVE: ModeInfo(True, "live", False, "Real orders placed automatically after risk approval."),
}

# Derived from the venue so the two can never drift apart.
LIVE_CAPABLE = frozenset(m for m, info in MODE_INFO.items() if info.venue == "live")


def parse_mode(value) -> Mode:
    try:
        return Mode(value)
    except (ValueError, TypeError):
        raise ValueError(
            "unknown mode %r; valid modes: %s" % (value, ", ".join(m.value for m in Mode))
        ) from None
