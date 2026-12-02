"""One analysis session: a spectrum, its settings and the state of the last fit."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from msmbg_core.data_structures import MSData
from msmbg_core.settings import FindingSettings, FitSettings, MatchingSettings


@dataclass
class Session:
    """
    Everything one user is working on. A user interface holds one Session and
    passes it, or parts of it, to the core functions: the core has no global state.

    MSData still stores a copy of some settings (baseline, peak detection, smoothing,
    matching inputs) because saved sessions are pickles of MSData. The settings
    below take over as the core functions are extracted, and the two are merged by
    the new session file format (roadmap, Phase 1f).
    """

    spectrum: MSData = field(default_factory=MSData)
    finding: FindingSettings = field(default_factory=FindingSettings)
    fit: FitSettings = field(default_factory=FitSettings)
    matching: MatchingSettings = field(default_factory=MatchingSettings)
    # Peaks of the last fit, in the order they were given to the fit (None when the
    # last fit could not start)
    working_peak_list: Optional[List[int]] = field(default_factory=list)
    # Theoretical lines of each matching series: {series: [(charge, m/z), ...]}
    mz_lines: Dict[int, List[Tuple[int, float]]] = field(default_factory=dict)
