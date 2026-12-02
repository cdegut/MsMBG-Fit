import numpy as np
from msmbg_core.data_structures import MSData
from msmbg_core.math import bi_gaussian, bi_Lorentzian


def linear_regression(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """
    Slope and intercept of the least-squares line through (x, y), on centred data
    (as scikit-learn's LinearRegression, which this replaces).
    """
    x_mean, y_mean = np.mean(x), np.mean(y)
    dx = x - x_mean
    slope = float(np.dot(dx, y - y_mean) / np.dot(dx, dx))
    return slope, float(y_mean - slope * x_mean)


def update_peak_starting_points(spectrum: MSData):

    for peak in spectrum.peaks:
        if not spectrum.peaks[peak].fitted:
            continue

        for i in range(2):
            if i == 1:
                k = -1
            else:
                k = 1
            A = spectrum.peaks[peak].A_refined
            apex = spectrum.peaks[peak].x0_refined
            start = apex
            sigma_L = spectrum.peaks[peak].sigma_L

            while True:
                if spectrum.peak_model == "lorentzian":
                    A_current = bi_Lorentzian(
                        start,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )
                else:
                    A_current = bi_gaussian(
                        start,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )
                start -= 0.02 * k
                if A_current <= 0.95 * A:
                    break

            mz80pcs = start

            while True:
                if spectrum.peak_model == "lorentzian":
                    A_current = bi_Lorentzian(
                        start,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )
                else:
                    A_current = bi_gaussian(
                        start,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )

                start -= 0.02 * k
                if A_current <= 0.30 * A:
                    break

            mz25pcs = start

            sample_points = np.linspace(mz80pcs, mz25pcs, 10)
            mz_samples = []
            A_samples = []

            for sample_mz in sample_points:
                if spectrum.peak_model == "lorentzian":
                    A_sample = bi_Lorentzian(
                        sample_mz,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )
                else:
                    A_sample = bi_gaussian(
                        sample_mz,
                        spectrum.peaks[peak].A_refined,
                        apex,
                        spectrum.peaks[peak].sigma_L,
                        spectrum.peaks[peak].sigma_R,
                    )
                mz_samples.append(sample_mz)
                A_samples.append(A_sample)

            a, b = linear_regression(np.array(mz_samples), np.array(A_samples))

            if i == 0:
                spectrum.peaks[peak].regression_fct = (a, b)
                spectrum.peaks[peak].start_end = (-b / a, 0.0)
            else:
                spectrum.peaks[peak].start_end = (
                    spectrum.peaks[peak].start_end[0],
                    -b / a,
                )
