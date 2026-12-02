"""
Peak Finding: pre-processing of the spectrum (clipping, baseline, smoothing, 2nd
derivative) and detection and editing of the starting peaks.

Every function works on an MSData and a FindingSettings and returns plain values;
drawing the result is left to the user interface.
"""

from __future__ import annotations

from typing import List, Optional

import numpy as np
from scipy.signal import find_peaks

from msmbg_core.data_structures import MSData, peak_params
from msmbg_core.settings import FindingSettings

# Index of the first peak added by the user; detected peaks are numbered from 0
FIRST_USER_PEAK = 500


# ------------------------------------------------------------ pre-processing


def clip(spectrum: MSData, settings: FindingSettings) -> bool:
    """
    Restrict the working data to ]clip_left, clip_right[ and ask for a new baseline.
    Returns False, and changes nothing, when the bounds or the data are unusable.
    """
    if len(spectrum.original_data) <= 2:
        return False
    left, right = settings.clip_left, settings.clip_right
    if left is None:
        left = -np.inf
    if right is None:
        right = np.inf
    if left >= right:
        return False
    spectrum.clip_data(left, right)
    spectrum.request_baseline_update()
    return True


def correct_baseline(spectrum: MSData, settings: FindingSettings) -> None:
    """Recompute the baseline and the baseline-corrected data."""
    spectrum.baseline_toggle = settings.baseline_correction
    spectrum.correct_baseline(settings.baseline_window)


def smoothed(spectrum: MSData, settings: FindingSettings, baseline: bool = False) -> list:
    """Smoothed working data (baseline-corrected data when `baseline`)."""
    return spectrum.get_filtered_data(settings.smoothing_window, baseline=baseline)


def second_derivative(spectrum: MSData, settings: FindingSettings) -> Optional[list]:
    """Display-scaled 2nd derivative of the smoothed data, None when unavailable."""
    derivative = spectrum.get_2nd_derivative(settings.smoothing_window)
    if derivative is None or len(derivative) != len(spectrum.working_data):
        return None
    return derivative


def optimal_smoothing_window(spectrum: MSData) -> float:
    """Smoother lambda chosen by cross-validation."""
    return spectrum.get_smoothing_window()


def estimate_detection_width(spectrum: MSData) -> Optional[tuple[int, int]]:
    """
    Peak detection width estimated from the spikes of the 2nd derivative:
    (width, number of spikes used), or None when it cannot be estimated.
    """
    avg_length, spike_count, _ = spectrum.get_average_spike_length(
        min_spike_width=1, use_baseline_corrected=True
    )
    if spike_count == 0:
        return None
    sampling_rate = spectrum.guess_sampling_rate()
    if sampling_rate is None:
        return None
    width = int(avg_length * sampling_rate * 0.5)
    return (width if width >= 2 else 2), spike_count


# ------------------------------------------------------------ peak detection


def detect_peaks(spectrum: MSData, settings: FindingSettings) -> np.ndarray:
    """
    Detect peaks with the current settings and replace the detected peaks of the
    working range (user-added peaks are kept). Returns the detected positions.
    """
    threshold = settings.effective_threshold
    width = settings.detection_width
    distance = settings.detection_distance
    # Saved with the spectrum
    spectrum.peak_detection_parameters["threshold"] = int(threshold)
    spectrum.peak_detection_parameters["width"] = int(width)
    spectrum.peak_detection_parameters["distance"] = int(distance)
    spectrum.peak_detection_parameters["use_2nd_derivative"] = settings.use_2nd_derivative

    # Scale with sampling rate
    sampling_rate = np.mean(np.diff(spectrum.working_data[:, 0]))
    max_width = 4 * width
    width = width / sampling_rate
    distance = distance / sampling_rate
    return peaks_finder(
        spectrum,
        threshold,
        width,
        max_width,
        distance,
        settings.smoothing_window,
        settings.baseline_window,
        settings.use_2nd_derivative,
    )


def peaks_finder(
    spectrum: MSData,
    threshold: int,
    width: int,
    max_width: int,
    distance: int,
    filter_window: int,
    baseline_window: int,
    use_derivative2nd: bool = True,
) -> np.ndarray:

    spectrum.correct_baseline(baseline_window)
    baseline = spectrum.baseline[:, 1]

    if use_derivative2nd:
        filtered = spectrum.get_2nd_derivative(filter_window)
    else:
        filtered = spectrum.get_filtered_data(filter_window)
        filtered = np.where(
            np.abs(filtered - baseline) <= threshold, 0, (filtered - baseline)
        )
    peaks, peaks_data = find_peaks(filtered, width=width, distance=distance)

    # Delete previous peaks
    peak_to_delete = []
    for old_peak in spectrum.peaks:
        # Do not delete custom peaks
        if spectrum.peaks[old_peak].user_added:
            continue

        if (
            spectrum.peaks[old_peak].x0_init > spectrum.working_data[:, 0][0]
            and spectrum.peaks[old_peak].x0_init < spectrum.working_data[:, 0][-1]
        ):
            peak_to_delete.append(old_peak)
    for peak in peak_to_delete:
        del spectrum.peaks[peak]

    try:
        new_peak_index = (
            max(
                [
                    key
                    for key in spectrum.peaks.keys()
                    if not spectrum.peaks[key].user_added
                ]
            )
            + 1
        )
    except ValueError:
        new_peak_index = 0

    filtered_data = spectrum.get_filtered_data(
        window_length=filter_window, baseline=True
    )
    # Iterate over the peaks and add them to the dictionary
    i = 0
    for peak in peaks:
        sample = spectrum.working_data[:, 0][peak - 250 : peak + 250]
        sampling_rate = np.mean(np.diff(sample))
        width = peaks_data["widths"][i] * sampling_rate

        if width > max_width:
            width = max_width
        if width <= 0:
            width = 1
        if np.isnan(width):
            width = 1

        A_init = filtered_data[peak]
        if A_init < threshold:
            continue

        width_half = int(peaks_data["widths"][i] / 2)
        search_start = max(0, peak - width_half)
        search_end = min(len(filtered_data), peak + width_half)

        local_region_x = spectrum.working_data[search_start:search_end, 0]
        local_region_y = filtered_data[search_start:search_end]

        # Find the index of maximum intensity in the local region
        local_max_idx = np.argmax(local_region_y)
        corrected_x0_init = (
            local_region_x[local_max_idx] + spectrum.working_data[peak, 0]
        ) / 2

        # if use_derivative2nd:
        #     width = width * 2  # 2nd derivative makes peaks thinner

        new_peak = peak_params(
            A_init=A_init, x0_init=float(corrected_x0_init), width=width
        )
        spectrum.peaks[new_peak_index] = new_peak
        new_peak_index += 1
        i += 1

    return spectrum.working_data[:, 0][peaks]


def clear_detected_peaks(spectrum: MSData) -> None:
    """Remove every detected peak; user-added peaks are kept."""
    for peak in [p for p in spectrum.peaks if not spectrum.peaks[p].user_added]:
        del spectrum.peaks[peak]


def toggle_peak_use(spectrum: MSData, peak: int) -> None:
    """'Use' tick box of a detected peak: left out of the fit when unticked."""
    spectrum.peaks[peak].do_not_fit = not spectrum.peaks[peak].do_not_fit


# ------------------------------------------------------------ peak editing


def peak_height(
    spectrum: MSData, x0: float, smoothing_window: float, baseline: bool = True
):
    """Largest smoothed intensity within 0.5 m/z of x0 (0 when there is no data)."""
    filtered_data = np.array(
        spectrum.get_filtered_data(window_length=smoothing_window, baseline=baseline)
    )
    x_data = spectrum.working_data[:, 0]

    mask = (x_data > x0 - 0.5) & (x_data < x0 + 0.5)
    center_slice = filtered_data[mask]
    max_y = max(center_slice) if len(center_slice) > 0 else 0
    return max_y


def add_user_peak(spectrum: MSData, settings: FindingSettings, position: float) -> int:
    """
    Add a peak at `position`, as wide as the median of the existing peaks (the
    detection width when there is none). Returns the index of the new peak.
    """
    widths: List[float] = [spectrum.peaks[peak].width for peak in spectrum.peaks]
    med_width = np.median(widths) if len(widths) > 0 else 0
    width = int(med_width if med_width != 0 else settings.detection_width)

    existing = [peak for peak in spectrum.peaks if spectrum.peaks[peak].user_added]
    new_peak_index = FIRST_USER_PEAK
    while new_peak_index in existing:
        new_peak_index += 1

    max_y = peak_height(spectrum, position, settings.smoothing_window)
    spectrum.peaks[new_peak_index] = peak_params(
        A_init=max_y, x0_init=position, width=width, user_added=True
    )
    return new_peak_index


def move_peak(spectrum: MSData, settings: FindingSettings, peak: int, x0: float):
    """
    Move a peak to x0. Returns the height of the uncorrected smoothed data there
    (the height at which the interface draws the peak marker).
    """
    spectrum.peaks[peak].A_init = peak_height(spectrum, x0, settings.smoothing_window)
    spectrum.peaks[peak].x0_init = x0
    return peak_height(spectrum, x0, settings.smoothing_window, baseline=False)


def set_peak_width(spectrum: MSData, peak: int, width) -> None:
    spectrum.peaks[peak].width = width


def delete_peak(spectrum: MSData, peak: int) -> None:
    del spectrum.peaks[peak]
