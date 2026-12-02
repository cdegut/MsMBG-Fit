"""
Golden-test scenarios, as data.

A scenario describes what a user does, independently of how the application is
driven. tests/harness.py replays them through the DearPyGUI callbacks; later
drivers (the GUI-free core, the browser engine) must replay the same scenarios and
reproduce the same golden files.

All values are what the corresponding widget would hold.
"""

DEFAULT_FIT = {
    "iterations": 1000,
    "theta_threshold": 0.3,
    "r2": 0.991,
    "r2_flat": 0.5,  # percent, as shown in the GUI
    "use_filtered": False,
    "use_gaussian": False,
    "use_reduced": True,
    "accept_only_improving": False,
    "lorentzian": False,
}

SCENARIOS = {
    # One synthetic bi-gaussian peak, everything at its simplest
    "synthetic_single": {
        "file": "synthetic_bi_gaussian.csv",
        "seed": 1,
        "clip": None,
        "baseline": {"on": False, "window": 1000},
        "smoothing": 10.0,
        "auto_tools": True,  # automatic smoothing and width estimation buttons
        "detection": {
            "threshold": 1,
            "x100": False,
            "width": 1,
            "distance": 1,
            "use_2nd_derivative": True,
        },
        "user_peaks": [],
        # R² threshold within reach, so the fit stops on it
        "fit": dict(DEFAULT_FIT, r2=0.9),
        "error_analysis": None,
        "matching": None,
    },
    # Several overlapping synthetic peaks, with the complete error analysis
    # (reduced number of refits) and the Lorentzian-free default model
    "synthetic_multi": {
        "file": "synthetic_multi_bi_gaussian.csv",
        "seed": 2,
        "clip": (-45, 75),
        "baseline": {"on": False, "window": 1000},
        "smoothing": 10.0,
        "auto_tools": False,
        "detection": {
            "threshold": 1,
            "x100": False,
            "width": 2,
            "distance": 2,
            "use_2nd_derivative": True,
        },
        "user_peaks": [],
        # Loose parameter-stability threshold, so the fit stops on it
        "fit": dict(DEFAULT_FIT, iterations=300, theta_threshold=5.0),
        "error_analysis": {"bootstrap": 24, "restarts": 4},
        "matching": None,
    },
    # Same data with the other code paths: Lorentzian model, smoothed data,
    # threshold detection instead of the 2nd derivative, accept-only-improving
    "synthetic_multi_options": {
        "file": "synthetic_multi_bi_gaussian.csv",
        "seed": 3,
        "clip": (-45, 75),
        "baseline": {"on": True, "window": 200},
        "smoothing": 10.0,
        "auto_tools": False,
        "detection": {
            "threshold": 1,
            "x100": False,
            "width": 2,
            "distance": 2,
            "use_2nd_derivative": False,
        },
        "user_peaks": [],
        "fit": dict(
            DEFAULT_FIT,
            iterations=150,
            r2_flat=10.0,  # loose flatness threshold, so the fit stops on it
            use_filtered=True,
            use_reduced=False,
            accept_only_improving=True,
            lorentzian=True,
        ),
        "error_analysis": None,
        "matching": None,
    },
    # Real spectrum, settings of the saved session Data1.pkl, with baseline
    # correction, a user-added peak and two matching series
    "exemple1_region": {
        "file": "ExempleData1.csv",
        "seed": 4,
        "clip": (9668, 11513),
        "baseline": {"on": True, "window": 580},
        "smoothing": 1432.0,
        "auto_tools": False,
        "detection": {
            "threshold": 100,
            "x100": False,
            "width": 13,
            "distance": 13,
            "use_2nd_derivative": True,
        },
        "user_peaks": [{"x0": 10135.0, "width": 20}],
        # Capped: a full fit of this region takes minutes
        "fit": dict(DEFAULT_FIT, iterations=40),
        "error_analysis": None,
        "matching": {
            "nb_series": 3,
            "block_width": 25,
            "refinement_width": 200,
            "hide_bad_peaks": True,
            "series": [
                {"mw": 546877, "charges": 56, "nb_peaks": 8},
                {"mw": 557500, "charges": 56, "nb_peaks": 8},
            ],
            "compare": [0, 1],
            "refine": [0],
        },
    },
}
