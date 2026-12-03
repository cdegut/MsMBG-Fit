import numpy as np
from scipy.integrate import quad


# Above this number of values (peaks x points) the peaks are evaluated one at a
# time, to bound the memory taken by the intermediate table
_TABLE_LIMIT = 2_000_000


def _peak_table(x, params):
    """
    The parameters as an (n_peaks, 4) table and x - x0 as an (n_peaks, n) table, or
    None when the peaks have to be evaluated one at a time (x not a 1-D array, no
    peak, table too large).
    """
    if not isinstance(x, np.ndarray) or x.ndim != 1 or len(params) < 4:
        return None
    table = np.array(params[: 4 * (len(params) // 4)], dtype=float).reshape(-1, 4)
    if table.shape[0] * x.shape[0] > _TABLE_LIMIT:
        return None
    return table, x[None, :] - table[:, 1:2]


def _sum_rows(rows, x):
    # Added one peak after the other, in the order of the peaks: the rounding is
    # that of the loop over the peaks
    y = np.zeros_like(x, dtype=float)
    for row in rows:
        y += row
    return y


# A bi-Gaussian peak is left out of the model further than this number of sigmas
# from its centre, on each side: there it is below exp(-8.5**2 / 2) = 2e-16 of its
# height, less than the rounding of a sum that holds the peak anywhere else.
TAIL_SIGMAS = 8.5


def is_increasing(x) -> bool:
    """Whether the values of a 1-D array never decrease (a window is then a slice)."""
    x = np.asarray(x)
    return bool(x.ndim == 1 and np.all(x[1:] >= x[:-1]))


def _bi_gaussians_near_their_centre(x, table):
    """
    Sum of bi-Gaussian peaks on increasing x, each one computed within TAIL_SIGMAS
    of its centre only. `table` holds one peak per row: A, x0, sigma_L, sigma_R.
    """
    y = np.zeros_like(x, dtype=float)
    centres = table[:, 1]
    starts = np.searchsorted(x, centres - TAIL_SIGMAS * np.abs(table[:, 2]), side="left")
    stops = np.searchsorted(x, centres + TAIL_SIGMAS * np.abs(table[:, 3]), side="right")
    middles = np.searchsorted(x, centres, side="left")  # first point not left of x0
    for i in np.nonzero(stops > starts)[0]:
        A, x0, sigma_L, sigma_R = table[i]
        start, stop, middle = int(starts[i]), int(stops[i]), int(middles[i])
        # The operations of bi_gaussian, each side with its own sigma
        d = x[start:stop] - x0
        np.square(d, out=d)
        np.negative(d, out=d)
        if middle > start:
            d[: middle - start] /= 2 * sigma_L**2
        if middle < stop:
            d[max(middle - start, 0) :] /= 2 * sigma_R**2
        np.exp(d, out=d)
        d *= A
        y[start:stop] += d
    return y


# Define multi-peak bi-Gaussian function
def multi_bi_gaussian(x, *params):
    """
    Sum of bi-Gaussian peaks (A, x0, sigma_L, sigma_R for each). On an array of
    increasing x each peak is computed near its centre only (TAIL_SIGMAS).
    """
    if isinstance(x, np.ndarray) and x.ndim == 1 and len(params) >= 4:
        table = np.array(params[: 4 * (len(params) // 4)], dtype=float).reshape(-1, 4)
        # Parameters that are not numbers give a model that is not one: left to
        # the complete evaluation below
        if is_increasing(x) and np.all(np.isfinite(table)):
            return _bi_gaussians_near_their_centre(x, table)

    # All peaks at once, one exponential per point: the same operations on each
    # value as bi_gaussian, so the same result to the last bit
    table = _peak_table(x, params)
    if table is not None:
        p, d = table
        denominator = np.where(d < 0, 2 * p[:, 2:3] ** 2, 2 * p[:, 3:4] ** 2)
        np.square(d, out=d)
        np.negative(d, out=d)
        np.divide(d, denominator, out=d)
        np.exp(d, out=d)
        np.multiply(p[:, 0:1], d, out=d)
        return _sum_rows(d, x)

    n_peaks = len(params) // 4
    y = np.zeros_like(x, dtype=float)
    for i in range(n_peaks):
        A, x0, sigma_L, sigma_R = params[i * 4 : (i + 1) * 4]
        y += bi_gaussian(x, A, x0, sigma_L, sigma_R)
    return y


def multi_bi_gaussian_using_I(x, *params):
    n_peaks = len(params) // 4
    y = np.zeros_like(x, dtype=float)
    for i in range(n_peaks):
        I, x0, sigma_L, sigma_R = params[i * 4 : (i + 1) * 4]
        A = I / (np.sqrt(2 * np.pi) * (sigma_L + sigma_R) / 2)
        y += np.where(
            x < x0,
            A * np.exp(-((x - x0) ** 2) / (2 * sigma_L**2)),
            A * np.exp(-((x - x0) ** 2) / (2 * sigma_R**2)),
        )
    return y


# Define bi-Gaussian function
def bi_gaussian(x, A, x0, sigma_L, sigma_R):
    return np.where(
        x < x0,
        A * np.exp(-((x - x0) ** 2) / (2 * sigma_L**2)),
        A * np.exp(-((x - x0) ** 2) / (2 * sigma_R**2)),
    )


def bi_gaussian_integral(A, sigmaL, sigmaR):
    """
    Compute total integral (area under curve) of an asymmetric bi-Gaussian.

    f(x) = A * exp(-((x - mu)^2)/(2*sigma_L^2)) for x < mu
         = A * exp(-((x - mu)^2)/(2*sigma_R^2)) for x >= mu

    Parameters
    ----------
    A : float
        Amplitude at x = mu
    sigmaL, sigmaR : float
        Left and right standard deviations

    Returns
    -------
    float
        Total integral over all x
    """
    return A * np.sqrt(np.pi / 2) * (sigmaL + sigmaR)


def bi_Lorentzian(x, amplitude, center, width_left, width_right):
    """
    Asymmetric Lorentzian function with different widths on each side

    Parameters:
    x: array of x values
    amplitude: peak height
    center: center position (x0)
    width_left: half-width at half-maximum for x < center (left side)
    width_right: half-width at half-maximum for x >= center (right side)
    """
    y = np.zeros_like(x)
    y += np.where(
        x < center,
        amplitude * (width_left**2) / ((x - center) ** 2 + width_left**2),
        amplitude * (width_right**2) / ((x - center) ** 2 + width_right**2),
    )

    return y


def multi_bi_Lorentzian(x, *params):
    """
    Multi-peak asymmetric Lorentzian function.

    Parameters
    ----------
    x : array-like
        Independent variable
    *params : tuple
        Flattened parameters: (A1, x0_1, width_L1, width_R1, A2, x0_2, width_L2, width_R2, ...)
        Each peak requires 4 parameters: amplitude, center, left width, right width

    Returns
    -------
    array-like
        Sum of all asymmetric Lorentzian peaks
    """
    table = _peak_table(x, params)
    if table is not None:  # all peaks at once, same operations as bi_Lorentzian
        p, d = table
        left = d < 0
        squared_width = np.where(left, p[:, 2:3] ** 2, p[:, 3:4] ** 2)
        numerator = np.where(left, p[:, 0:1] * p[:, 2:3] ** 2, p[:, 0:1] * p[:, 3:4] ** 2)
        np.square(d, out=d)
        np.add(d, squared_width, out=d)
        np.divide(numerator, d, out=d)
        return _sum_rows(d, x)

    n_peaks = len(params) // 4
    y = np.zeros_like(x, dtype=float)
    for i in range(n_peaks):
        A, x0, width_L, width_R = params[i * 4 : (i + 1) * 4]
        y += bi_Lorentzian(x, A, x0, width_L, width_R)
    return y


def bi_Lorentzian_integral(A, width_L, width_R):
    return A * np.pi * (width_L + width_R)


def bi_Lorentzian_integral_numerical(A, width_L, width_R, start, end):
    """
    Numerically integrate the bi-Lorentzian function from start to end.

    Parameters
    ----------
    A : float
        Amplitude at the center
    width_L : float
        Left width (HWHM for x < center)
    width_R : float
        Right width (HWHM for x >= center)
    start : float
        Lower integration limit
    end : float
        Upper integration limit

    Returns
    -------
    float
        Numerical integral of the bi-Lorentzian over [start, end]
    """

    # Assume center is at x=0 for integration
    center = 0.0

    def integrand(x):
        return bi_Lorentzian(x, A, center, width_L, width_R)

    result, _ = quad(integrand, start, end)
    return result


def combine_errors(noise: list[float], restart: float) -> float:
    """
    Final standard error: the largest of the available estimates (bootstrap,
    Laplace, random restarts). They are not independent (bootstrap refits include
    optimiser spread, restarts spread along the same flat directions Laplace
    measures), so adding them would double count. Values <= 0 are "not computed".
    """
    return float(max([0.0] + [v for v in [*noise, restart] if v > 0]))


def correlated_noise(residual: np.ndarray) -> np.ndarray:
    """
    Random noise with the same power spectrum as the residual (phase-randomised
    surrogate): same variance and same autocorrelation, new random realisation.
    Used by the parametric bootstrap instead of white noise, so that refits see
    noise as correlated between neighbouring points as the real residual.
    """
    r = np.asarray(residual, dtype=float) - np.mean(residual)
    spectrum = np.fft.rfft(r)
    phases = np.exp(2j * np.pi * np.random.random(len(spectrum)))
    phases[0] = 1.0  # zero frequency: keeps the mean (0)
    if len(r) % 2 == 0:
        phases[-1] = 1.0  # Nyquist term must stay real
    return np.fft.irfft(spectrum * phases, len(r))


def bootstrap_std(values: list[float]) -> float:
    """
    Standard error of a parameter estimated by resampling (bootstrap, random
    restarts): the standard deviation of the resampled values.
    """
    if len(values) < 2:
        return float("nan")
    return float(np.std(values, ddof=1))


def standard_error(values: list[float]) -> float:
    """
    Calculate the standard error of the mean for a list of values.

    Standard Error (SE) = Standard Deviation (SD) / sqrt(n)

    where n is the number of samples.

    Parameters
    ----------
    values : list of float
        The list of values to calculate the standard error for.

    Returns
    -------
    float
        The standard error of the mean.
    """
    n = len(values)
    if n == 0:
        return float("nan")
    sd = np.std(values, ddof=1)  # Sample standard deviation
    se = sd / np.sqrt(n)
    return se


def check_theta_convergence(theta_old, theta_new, tol_theta=1e-4, eps=1e-12):
    """
    Determine whether local optimization has converged.

    Parameters
    ----------
    theta_old : np.ndarray
        Previous parameter vector (flattened).
    theta_new : np.ndarray
        New parameter vector after an iteration.
    tol_theta : float
        Relative tolerance on parameter change.
    eps : float
        Small constant to avoid division by zero.

    Returns
    -------
    converged : bool
        True if both criteria are satisfied.
    delta_obj : float
        Relative change in objective (for logging/debug).
    delta_theta : float
        Relative change in parameters (for logging/debug).
    """

    # Parameter change (normalized L2 norm)
    # Convert to numpy arrays if needed
    theta_old = np.asarray(theta_old)
    theta_new = np.asarray(theta_new)
    diff = np.linalg.norm(theta_new - theta_old)
    norm = np.linalg.norm(theta_old) + eps
    delta_theta = diff / norm

    converged = delta_theta < tol_theta
    return bool(converged), delta_theta
