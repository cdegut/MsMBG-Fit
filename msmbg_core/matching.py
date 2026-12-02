"""
Matching of fitted peaks with theoretical charge-state series.

A series is a molecular weight, a highest charge and a number of peaks; its lines
are the m/z of each charge state. A fitted peak matches a line when the line falls
within the tolerance (`MatchingSettings.block_width`) of the peak base, the point
where the regression line through the peak starting points crosses zero.

`compute_matching(session)` does the whole computation and returns a
`MatchingResult` that a user interface only has to draw.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from msmbg_core.data_structures import MatchedWith, MSData
from msmbg_core.session import Session
from msmbg_core.settings import MAX_MATCHING_SERIES

logger = logging.getLogger(__name__)

# Mass added per charge to get the m/z of a charge state
CHARGE_CARRIER_MASS = 0.007


@dataclass
class MatchQualityMetrics:
    peaks: int
    rmsd: float
    score: float
    widths: Tuple[float, float]


@dataclass
class MatchLabel:
    """Label of the first peak matched with a line: `series:charge+` at the apex."""

    series: int
    charge: int
    x: float
    y: float
    # Number of matches the peak already had: labels of one peak are stacked
    stack: int


@dataclass
class PeakBlock:
    """A fitted peak on the matching plot."""

    peak: int
    position: float  # peak base, in m/z
    is_bad: bool
    matches: List[MatchedWith] = field(default_factory=list)
    labels: List[MatchLabel] = field(default_factory=list)


@dataclass
class SeriesLine:
    """A theoretical line of a displayed series."""

    series: int
    charge: int
    mz: float
    height: float  # highest data point within 0.5 m/z of the line
    matched: bool


@dataclass
class MatchingResult:
    blocks: List[PeakBlock] = field(default_factory=list)
    lines: List[SeriesLine] = field(default_factory=list)
    quality: Dict[int, MatchQualityMetrics] = field(default_factory=dict)
    modes: Dict[int, Optional[int]] = field(default_factory=dict)
    # Texts to show, as {(name, series): text}. Only the texts that change are
    # listed: a text that is not listed keeps its previous value
    texts: Dict[Tuple[str, int], str] = field(default_factory=dict)


def series_lines(molecular_weight: float, charges: int, nb_peaks: int) -> List[Tuple[int, float]]:
    """(charge, m/z) of the `nb_peaks` charge states starting at `charges`."""
    lines = []
    for i in range(nb_peaks):
        z = charges - i
        if z == 0:
            break
        lines.append((z, (molecular_weight + z * CHARGE_CARRIER_MASS) / z))
    return lines


def update_series_lines(session: Session, k: int) -> List[Tuple[int, float]]:
    """Recompute the lines of series `k` from its settings and store them."""
    spectrum = session.spectrum
    series = session.matching.series[k]
    entry = [series.molecular_weight, series.charges, series.nb_peaks]
    if len(spectrum.matching_data) <= k:  # sessions saved with fewer series
        spectrum.matching_data = list(spectrum.matching_data) + [
            [] for _ in range(MAX_MATCHING_SERIES - len(spectrum.matching_data))
        ]
    spectrum.matching_data[k] = entry
    lines = series_lines(series.molecular_weight, series.charges, series.nb_peaks)
    session.mz_lines[k] = lines
    return lines


def hidden_in_matching(session: Session, peak: int) -> bool:
    """Peaks not ticked 'Good' in the peak table are left out of matching when asked."""
    return bool(session.matching.hide_bad_peaks) and session.spectrum.peaks[peak].is_bad


def peak_base(spectrum: MSData, peak: int) -> float:
    """Where the regression line through the peak starting points crosses zero."""
    slope, intercept = spectrum.peaks[peak].regression_fct[:2]
    if slope == 0:
        return 0
    return -intercept / slope


def compute_matching(session: Session) -> Optional[MatchingResult]:
    """
    Match the fitted peaks with the lines of the displayed series and store the
    matches in the peaks (`matched_with`). Returns None when there is no data.
    """
    spectrum = session.spectrum
    settings = session.matching
    if len(spectrum.baseline_corrected) == 0:
        return None

    block_width = settings.block_width
    spectrum.block_width = block_width
    spectrum.matching_series = settings.nb_series
    result = MatchingResult()

    displayed = [k for k in session.mz_lines if int(k) < settings.nb_series]
    labelled = set()
    matched_lines = set()

    for peak in spectrum.peaks:
        # Reset before skipping: a hidden peak must not keep an old match (the
        # integral ratios and the matched peak plots read matched_with)
        spectrum.peaks[peak].matched_with = []
        if not spectrum.peaks[peak].fitted or hidden_in_matching(session, peak):
            continue

        position = peak_base(spectrum, peak)
        block = PeakBlock(peak, position, spectrum.peaks[peak].is_bad)
        result.blocks.append(block)

        for k in displayed:
            for z, mz in session.mz_lines[k]:
                if not (position - block_width / 2 < mz < position + block_width / 2):
                    continue
                stack = len(spectrum.peaks[peak].matched_with)
                match = MatchedWith(k, z, mz * z, 1.0)
                spectrum.peaks[peak].matched_with.append(match)
                block.matches.append(match)
                matched_lines.add((k, z))
                if (k, z) not in labelled:
                    labelled.add((k, z))
                    x0_fit = spectrum.peaks[peak].x0_refined
                    block.labels.append(
                        MatchLabel(k, z, x0_fit, spectrum.calculate_mbg(x0_fit), stack)
                    )

    x = spectrum.baseline_corrected[:, 0]
    y = spectrum.baseline_corrected[:, 1]
    for k in displayed:
        for z, mz in session.mz_lines[k]:
            center_slice = y[(x > mz - 0.5) & (x < mz + 0.5)]
            height = max(center_slice) if len(center_slice) > 0 else 0
            result.lines.append(SeriesLine(k, z, mz, height, (k, z) in matched_lines))

    _series_quality(session, result)
    _mass_differences(session, result)
    result.texts.update(
        {("Integral_ratio", k): text for k, text in integral_ratio_texts(session).items()}
    )
    return result


def calculate_quality_score(session: Session, k: int, shift=0) -> MatchQualityMetrics:
    """
    Quality of the match between series `k` and the fitted peaks, with the
    molecular weight of the series shifted by `shift` Da.
    """
    spectrum = session.spectrum
    block_width = session.matching.block_width
    squares = []
    widths = []

    for z, mz in session.mz_lines[k]:
        for peak in spectrum.peaks:
            if not spectrum.peaks[peak].fitted or hidden_in_matching(session, peak):
                continue
            position = peak_base(spectrum, peak)
            mz_shifted = mz + (shift / z)
            if position - block_width / 2 < mz_shifted < position + block_width / 2:
                squares.append((mz_shifted - position) ** 2)
                widths.append(spectrum.peaks[peak].sigma_L + spectrum.peaks[peak].sigma_R)

    peaks = len(squares)
    if peaks > 0:
        rmsd = np.sqrt(np.mean(squares))
        score = (1 / rmsd) * 100 + (len(squares) * 20)
        return MatchQualityMetrics(
            peaks=peaks,
            rmsd=rmsd,
            score=score,
            widths=(float(np.median(widths)), float(np.std(widths))),
        )
    return MatchQualityMetrics(peaks=0, rmsd=0, score=0, widths=(0, 0))


def analyze_series(session: Session, k: int) -> Optional[int]:
    """
    Number of modes of the integrals of the peaks matched with series `k`, taken in
    charge order. A charge-state distribution is expected to have one. Returns None
    with fewer than 3 matched peaks.
    """
    spectrum = session.spectrum
    charge_integral_pairs = []
    for z, _ in session.mz_lines[k]:
        for peak in spectrum.peaks:
            if not spectrum.peaks[peak].fitted or hidden_in_matching(session, peak):
                continue
            for m in spectrum.peaks[peak].matched_with:
                if m.set == k and m.charge == z:
                    charge_integral_pairs.append((z, spectrum.peaks[peak].integral))

    if len(charge_integral_pairs) < 3:
        logger.debug("Series %s: not enough points for distribution analysis (need at least 3)", k)
        return None

    charge_integral_pairs.sort(key=lambda pair: pair[0])
    integrals = np.array([pair[1] for pair in charge_integral_pairs])

    mode_count = 0
    if integrals[0] > integrals[1]:
        mode_count += 1
    if integrals[-1] > integrals[-2]:
        mode_count += 1
    for i in range(1, len(integrals) - 1):
        if integrals[i] > integrals[i - 1] and integrals[i] > integrals[i + 1]:
            mode_count += 1

    if mode_count > 1:
        logger.debug("Series %s is not unimodal", k)
    return mode_count


def _series_quality(session: Session, result: MatchingResult):
    for k in session.mz_lines:
        metrics = calculate_quality_score(session, k)
        result.quality[k] = metrics
        texts = result.texts

        if metrics.peaks > 1:
            texts["series_quality_score", k] = f"{metrics.peaks} Peaks - Score: {metrics.score:.2f}"
            texts["series_quality_rmsd", k] = f"RMSD: {metrics.rmsd:.2f}"
            texts["series_quality_width", k] = (
                f"mean Width: {metrics.widths[0]:.2f} ± {metrics.widths[1]:.2f}"
            )
        elif metrics.peaks == 1:
            texts["series_quality_rmsd", k] = "RMSD:"
            texts["series_quality_width", k] = f"mean Width: {metrics.widths[0]:.2f}"
        else:
            texts["series_quality_rmsd", k] = "RMSD centers:"
            texts["series_quality_width", k] = "mean Width:"

        modes = analyze_series(session, int(k))
        result.modes[k] = modes
        if modes == 1:
            texts["series_quality_modes", k] = "Unimodal distribution"
        else:
            texts["series_quality_modes", k] = f"Warning! {modes} modes detected"


def _mass_differences(session: Session, result: MatchingResult):
    series = session.matching.series
    for k in range(len(series)):
        other = series[k].compare_set
        if not 0 <= other < len(series):
            continue
        diff = series[k].molecular_weight - series[other].molecular_weight
        result.texts["MW_diff", k] = f"d{diff}"


def refine_series(session: Session, k: int) -> int:
    """
    Search, within the refinement width, the molecular weight of series `k` that
    matches the most peaks with the smallest RMSD. Updates the series and its
    lines and returns the new molecular weight.
    """
    refinement_width = session.matching.refinement_width
    local_score = []
    for shift in range(-refinement_width, refinement_width + 1, 1):
        metrics = calculate_quality_score(session, k, shift)
        local_score.append((shift, metrics.peaks, metrics.rmsd, metrics.score))

    max_peaks = max(local_score, key=lambda x: x[1])[1]
    best = min([x for x in local_score if x[1] == max_peaks], key=lambda x: x[2])
    series = session.matching.series[k]
    series.molecular_weight = series.molecular_weight + best[0]
    update_series_lines(session, k)
    return series.molecular_weight


def integral_ratio_texts(session: Session) -> Dict[int, str]:
    """
    Relative abundance of the series ticked for comparison, over the charge states
    they have in common, as the text shown for each of these series.
    """
    spectrum = session.spectrum
    settings = session.matching
    selected_sets = [k for k in range(0, settings.nb_series) if settings.series[k].compare]

    def matches(peak):  # older files store plain numbers here: skip them
        return [m for m in spectrum.peaks[peak].matched_with if isinstance(m, MatchedWith)]

    ions_lists = []
    for peak_set in selected_sets:
        ions_list = []
        for peak in spectrum.peaks:
            for match in matches(peak):
                if match.set == peak_set:
                    ions_list.append(match.charge)
        ions_lists.append(ions_list)

    useful_ions = set(ions_lists[0]) if ions_lists else set()
    for ions in ions_lists[1:]:
        useful_ions &= set(ions)

    ions = sorted(useful_ions)
    if not ions:
        return {peak_set: "No charge state in common" for peak_set in selected_sets}

    # Peaks of each set at each charge state (ion)
    set_ion_peaks: dict[tuple[int, int], list[int]] = {
        (k, ion): [] for k in selected_sets for ion in ions
    }
    for peak in spectrum.peaks:
        for match in matches(peak):
            if match.set in selected_sets and match.charge in useful_ions:
                set_ion_peaks[(match.set, match.charge)].append(peak)

    shares, errors = closed_geometric_mean_shares(spectrum, selected_sets, ions, set_ion_peaks)
    return {
        peak_set: f"{shares[k]:.2f} ± {errors[k]:.3f} using {len(ions)} ions"
        for k, peak_set in enumerate(selected_sets)
    }


def closed_geometric_mean_shares(
    spectrum: MSData,
    sets: list[int],
    ions: list[int],
    set_ion_peaks: dict[tuple[int, int], list[int]],
) -> tuple[np.ndarray, np.ndarray]:
    """
    Relative abundance of each set: share of the charge-state total, averaged over
    charge states as a geometric mean, then closed (divided by the sum) so the
    shares add up to 1 (centre of compositional data).

    Standard errors combine
    - the measurement error, propagated from the peak integrals with their full
      covariance (Laplace correlations, see MSData.integral_covariance): overlapping
      species are anticorrelated, and each species is part of the total;
    - the scatter between charge states (sample covariance of the log shares).
    Both are propagated through the closure.
    """
    n, K = len(ions), len(sets)
    peaks = sorted({p for ps in set_ion_peaks.values() for p in ps})
    col = {p: i for i, p in enumerate(peaks)}
    integral = np.array([spectrum.peaks[p].integral for p in peaks])

    # Log shares L[z, k] and gradient of their mean m_k w.r.t. the peak integrals
    L = np.zeros((n, K))
    G = np.zeros((K, len(peaks)))
    for z, ion in enumerate(ions):
        set_totals = [sum(integral[col[p]] for p in set_ion_peaks[(k, ion)]) for k in sets]
        total = sum(set_totals)
        for k, peak_set in enumerate(sets):
            L[z, k] = np.log(set_totals[k] / total)
            for p in set_ion_peaks[(peak_set, ion)]:
                G[k, col[p]] += 1 / (n * set_totals[k])
            for other in sets:
                for p in set_ion_peaks[(other, ion)]:
                    G[k, col[p]] -= 1 / (n * total)

    geo = np.exp(L.mean(axis=0))
    shares = geo / geo.sum()
    # Closure s = geo / sum(geo): ds = diag(s) (I - 1 s^T) dm
    J = np.diag(shares) @ (np.eye(K) - np.outer(np.ones(K), shares))

    cov_m = G @ spectrum.integral_covariance(peaks) @ G.T
    if n > 1:
        cov_m = cov_m + np.atleast_2d(np.cov(L, rowvar=False, ddof=1)) / n
    cov_s = J @ cov_m @ J.T
    return shares, np.sqrt(np.clip(np.diag(cov_s), 0, None))


@dataclass
class MatchedPeakRow:
    peak: int
    charge: int
    mz: float
    x0: float
    base: float
    integral: float
    se_integral: float


def matched_peaks_report(spectrum: MSData) -> Dict[int, Tuple[float, List[MatchedPeakRow]]]:
    """
    Matched peaks grouped by series, as {series: (molecular weight, rows)} with the
    rows by decreasing charge. The molecular weight is that of the first match.
    """
    grouped: Dict[int, List[Tuple[MatchedWith, MatchedPeakRow]]] = {}
    for peak, params in spectrum.peaks.items():
        if not params.fitted:
            continue
        for m in params.matched_with:
            base = -params.regression_fct[1] / params.regression_fct[0]
            row = MatchedPeakRow(
                peak, m.charge, m.mw / m.charge, params.x0_refined, base,
                params.integral, params.se_integral,
            )
            grouped.setdefault(m.set, []).append((m, row))

    return {
        group: (
            entries[0][0].mw,
            [row for _, row in sorted(entries, key=lambda e: e[0].charge, reverse=True)],
        )
        for group, entries in grouped.items()
    }
