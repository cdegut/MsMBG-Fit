"""Unit tests of the pure functions in msmbg_core/math.py, against analytic results."""

import numpy as np
import pytest

from msmbg_core.math import (
    bi_gaussian,
    bi_gaussian_integral,
    bi_Lorentzian,
    bi_Lorentzian_integral,
    bi_Lorentzian_integral_numerical,
    bootstrap_std,
    check_theta_convergence,
    combine_errors,
    correlated_noise,
    multi_bi_gaussian,
    multi_bi_gaussian_using_I,
    multi_bi_Lorentzian,
    standard_error,
)

X = np.linspace(-200.0, 200.0, 400001)


def test_bi_gaussian_shape():
    y = bi_gaussian(X, 3.0, 5.0, 2.0, 4.0)
    assert bi_gaussian(np.array([5.0]), 3.0, 5.0, 2.0, 4.0)[0] == pytest.approx(3.0)
    assert X[np.argmax(y)] == pytest.approx(5.0, abs=1e-3)
    # One sigma away from the apex, each side follows its own width
    left, right = bi_gaussian(np.array([3.0, 9.0]), 3.0, 5.0, 2.0, 4.0)
    assert left == pytest.approx(3.0 * np.exp(-0.5))
    assert right == pytest.approx(3.0 * np.exp(-0.5))


def test_bi_gaussian_symmetric_is_gaussian():
    y = bi_gaussian(X, 2.0, 1.0, 3.0, 3.0)
    assert np.allclose(y, 2.0 * np.exp(-((X - 1.0) ** 2) / 18.0))


def test_bi_gaussian_integral_matches_numerical():
    y = bi_gaussian(X, 3.0, 5.0, 2.0, 4.0)
    assert bi_gaussian_integral(3.0, 2.0, 4.0) == pytest.approx(np.trapezoid(y, X), rel=1e-8)


def test_multi_bi_gaussian_is_sum_of_peaks():
    a, b = (3.0, 5.0, 2.0, 4.0), (1.5, -20.0, 6.0, 1.0)
    assert np.allclose(multi_bi_gaussian(X, *a, *b), bi_gaussian(X, *a) + bi_gaussian(X, *b))
    assert np.all(multi_bi_gaussian(X) == 0)


def _random_peaks(x):
    rng = np.random.default_rng(0)
    peaks = [
        (rng.uniform(1, 1e4), rng.uniform(880, 1120), rng.uniform(0.05, 30), rng.uniform(0.05, 30))
        for _ in range(12)
    ]
    peaks.append((3.0, float(x[100]), 2.0, 4.0))  # a centre exactly on a point
    return peaks


@pytest.mark.parametrize(
    "multi, single", [(multi_bi_gaussian, bi_gaussian), (multi_bi_Lorentzian, bi_Lorentzian)]
)
def test_multi_peak_models_equal_the_loop_over_peaks_exactly(multi, single, monkeypatch):
    """
    All peaks at once gives the result of the loop over the peaks, to the last bit.
    On x in any order: increasing x takes the bi-Gaussian shortcut tested below.
    """
    import msmbg_core.math as core_math

    x = np.random.default_rng(1).uniform(900, 1100, 5000)
    peaks = _random_peaks(x)
    params = [value for peak in peaks for value in peak]
    expected = np.zeros_like(x)
    for peak in peaks:
        expected += single(x, *peak)
    assert np.array_equal(multi(x, *params), expected)
    # Same result when the table would be too large, and for one value
    monkeypatch.setattr(core_math, "_TABLE_LIMIT", 0)
    assert np.array_equal(multi(x, *params), expected)
    assert multi(float(x[7]), *params) == pytest.approx(expected[7], rel=1e-15)


def test_bi_gaussian_peaks_are_left_out_far_from_their_centre_only():
    """On increasing x a peak is computed within TAIL_SIGMAS of its centre: what is
    left out is below the rounding of its height."""
    from msmbg_core.math import TAIL_SIGMAS

    x = np.sort(np.random.default_rng(1).uniform(900, 1100, 5000))
    peaks = _random_peaks(x)
    params = [value for peak in peaks for value in peak]
    expected = np.zeros_like(x)
    for peak in peaks:
        expected += bi_gaussian(x, *peak)
    found = multi_bi_gaussian(x, *params)
    assert np.max(np.abs(found - expected)) <= 4e-16 * sum(peak[0] for peak in peaks)
    assert not np.array_equal(found, expected)  # the shortcut was taken

    # One narrow peak: exact within its range, zero outside
    A, x0, sigma_L, sigma_R = 5.0, 1000.0, 0.5, 1.0
    found = multi_bi_gaussian(x, A, x0, sigma_L, sigma_R)
    inside = (x >= x0 - TAIL_SIGMAS * sigma_L) & (x <= x0 + TAIL_SIGMAS * sigma_R)
    assert np.array_equal(found[inside], bi_gaussian(x[inside], A, x0, sigma_L, sigma_R))
    assert np.all(found[~inside] == 0) and inside.sum() > 10 and (~inside).sum() > 10

    # Parameters that are not numbers still give the complete evaluation
    assert np.all(np.isnan(multi_bi_gaussian(x, A, x0, float("nan"), sigma_R)[x < x0]))


def test_multi_bi_gaussian_using_integral():
    A, x0, sL, sR = 3.0, 5.0, 2.0, 4.0
    integral = bi_gaussian_integral(A, sL, sR)
    assert np.allclose(
        multi_bi_gaussian_using_I(X, integral, x0, sL, sR), bi_gaussian(X, A, x0, sL, sR)
    )


def test_bi_lorentzian_half_width():
    y = bi_Lorentzian(np.array([5.0, 3.0, 9.0]), 2.0, 5.0, 2.0, 4.0)
    assert y == pytest.approx([2.0, 1.0, 1.0])  # half maximum at one width each side


def test_multi_bi_lorentzian_is_sum_of_peaks():
    a, b = (3.0, 5.0, 2.0, 4.0), (1.5, -20.0, 6.0, 1.0)
    assert np.allclose(
        multi_bi_Lorentzian(X, *a, *b), bi_Lorentzian(X, *a) + bi_Lorentzian(X, *b)
    )


def test_bi_lorentzian_numerical_integral():
    # Analytic value of the integral over [-a, b] of a peak centred on 0
    A, wL, wR, a, b = 2.0, 1.5, 3.0, 40.0, 25.0
    expected = A * (wL * np.arctan(a / wL) + wR * np.arctan(b / wR))
    assert bi_Lorentzian_integral_numerical(A, wL, wR, -a, b) == pytest.approx(expected, rel=1e-6)


def test_bi_lorentzian_integral_formula_is_recorded():
    # Recorded as implemented: A * pi * (wL + wR). The integral over the whole axis
    # is A * pi * (wL + wR) / 2; see the Phase 0 hand-off note.
    assert bi_Lorentzian_integral(2.0, 1.5, 3.0) == pytest.approx(2.0 * np.pi * 4.5)


def test_combine_errors_takes_the_largest_computed():
    assert combine_errors([0.2, 0.5], 0.3) == 0.5
    assert combine_errors([0.2, -1.0], 0.3) == pytest.approx(0.3)
    assert combine_errors([-1.0, -1.0], -1.0) == 0.0


@pytest.mark.parametrize("n", [1000, 1001])
def test_correlated_noise_keeps_the_power_spectrum(n):
    rng = np.random.RandomState(0)
    residual = np.convolve(rng.randn(n + 9), np.ones(10) / 10, mode="valid") + 3.0
    np.random.seed(1)
    noise = correlated_noise(residual)
    centred = residual - residual.mean()
    assert len(noise) == n
    assert noise.mean() == pytest.approx(0.0, abs=1e-12)
    assert np.allclose(np.abs(np.fft.rfft(noise)), np.abs(np.fft.rfft(centred)), atol=1e-9)
    assert noise.std() == pytest.approx(centred.std())
    assert not np.allclose(noise, centred)


def test_bootstrap_std_and_standard_error():
    values = [1.0, 2.0, 3.0, 4.0]
    sd = np.std(values, ddof=1)
    assert bootstrap_std(values) == pytest.approx(sd)
    assert standard_error(values) == pytest.approx(sd / 2)
    assert np.isnan(bootstrap_std([1.0]))
    assert np.isnan(standard_error([]))


def test_check_theta_convergence():
    converged, delta = check_theta_convergence([1.0, 0.0], [1.0, 1e-6])
    assert converged and delta == pytest.approx(1e-6)
    converged, delta = check_theta_convergence([3.0, 4.0], [3.0, 4.5], tol_theta=1e-4)
    assert not converged and delta == pytest.approx(0.1)
