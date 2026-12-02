"""
Analysis settings: every value the numerical code needs from the user.

These dataclasses are the single source of truth for the core. A user interface
only copies its widget values into them (desktop) or edits them directly (web).
The defaults are those of the desktop widgets.

docs/WEB_PORT_ROADMAP.md, section 6, lists the widget each field comes from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

MAX_MATCHING_SERIES = 10


@dataclass
class FindingSettings:
    """Peak Finding tab: clipping, smoothing, baseline and peak detection."""

    # Data clipping bounds in m/z; None = the full range of the loaded data
    clip_left: Optional[float] = None
    clip_right: Optional[float] = None
    # Whittaker smoother lambda. The desktop slider holds log10 of this value
    smoothing_window: float = 100.0
    baseline_correction: bool = False
    baseline_window: int = 1000
    detection_threshold: int = 100
    detection_threshold_x100: bool = False
    detection_width: int = 10
    detection_distance: int = 10
    use_2nd_derivative: bool = True

    @property
    def effective_threshold(self) -> int:
        """Detection threshold with the 'x100' tick box applied."""
        return self.detection_threshold * (100 if self.detection_threshold_x100 else 1)


@dataclass
class FitSettings:
    """Fitting tab: model options and stopping criteria."""

    lorentzian: bool = False
    max_iterations: int = 1000
    # Largest allowed parameter move per convergence window, in Laplace error bars
    theta_threshold: float = 0.3
    r2_threshold: float = 0.991
    # Relative residual drop per window below which R² is flat, in percent
    r2_flat_percent: float = 0.5
    use_filtered: bool = False
    use_gaussian: bool = False
    use_reduced: bool = True  # "Reduce width variance"
    accept_only_improving: bool = False

    @property
    def r2_flat_threshold(self) -> float:
        """R² flatness threshold as a fraction (the interface shows percent)."""
        return self.r2_flat_percent / 100.0


@dataclass
class MatchingSeries:
    """One theoretical charge-state series of the Matching tab."""

    molecular_weight: int = 549000
    charges: int = 52
    nb_peaks: int = 5
    # Integral comparison between series
    compare: bool = False
    compare_set: int = 0


@dataclass
class MatchingSettings:
    """Matching tab."""

    nb_series: int = 5
    block_width: int = 25  # matching tolerance in m/z
    refinement_width: int = 200  # molecular weight search range in Da
    hide_bad_peaks: bool = True
    series: List[MatchingSeries] = field(
        default_factory=lambda: [MatchingSeries() for _ in range(MAX_MATCHING_SERIES)]
    )
