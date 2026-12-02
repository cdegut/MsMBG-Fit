### Environment

|  | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| python | 3.13.18 | 3.14.2 | 3.14.2 | 3.14.2 |
| numpy | 2.5.3 | 2.4.6 | 2.4.6 | 2.4.6 |
| scipy | 1.18.1 | 1.18.0 | 1.18.0 | 1.18.0 |
| pybaselines | 1.2.1 | 1.2.1 | 1.2.1 | 1.2.1 |

### Slider operations, region (41186 points), smoother = rust (median ms, ratio to native)

| operation | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| clip | 1.0 | 2.0 (2.1x) | 2.0 (2.0x) | 1.7 (1.8x) |
| SNIP baseline, window 1000 (widget default) | 138.2 | 216.7 (1.6x) | 215.9 (1.6x) | 245.3 (1.8x) |
| SNIP baseline, window 580 (session) | 80.0 | 127.2 (1.6x) | 124.4 (1.6x) | 140.9 (1.8x) |
| smoothing, slider 2.0 (default) | 12.2 | 17.5 (1.4x) | 18.9 (1.5x) | 20.5 (1.7x) |
| smoothing, slider 3.16 (session) | 12.3 | 18.2 (1.5x) | 18.9 (1.5x) | 21.0 (1.7x) |
| 2nd derivative, slider 3.16 | 16.9 | 28.2 (1.7x) | 29.3 (1.7x) | 31.4 (1.9x) |
| **smoothing slider move** (smooth + 2nd derivative) | 29.4 | 45.3 (1.5x) | 47.0 (1.6x) | 52.1 (1.8x) |
| **clip / baseline slider move** (clip + SNIP 580 + 2nd derivative) | 100.4 | 161.1 (1.6x) | 158.4 (1.6x) | 174.2 (1.7x) |
| Auto Window button (smooth_optimal) | 275.8 | 383.9 (1.4x) | 377.3 (1.4x) | 406.4 (1.5x) |
| Find peaks button | 113.2 | 187.7 (1.7x) | 187.3 (1.7x) | 198.2 (1.8x) |
| optimal lambda | 1000.0 | 1000 | 1000 | 1000 |
| peaks found | 9 | 9 | 9 | 9 |

### Slider operations, full (252306 points), smoother = rust (median ms, ratio to native)

| operation | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| clip | 3.1 | 6.8 (2.2x) | 7.5 (2.4x) | 5.7 (1.8x) |
| SNIP baseline, window 1000 (widget default) | 1601.4 | 1569.8 (1.0x) | 1547.2 (1.0x) | 1468.4 (0.9x) |
| SNIP baseline, window 580 (session) | 809.9 | 944.7 (1.2x) | 1135.6 (1.4x) | 827.5 (1.0x) |
| smoothing, slider 2.0 (default) | 101.9 | 130.2 (1.3x) | 220.5 (2.2x) | 132.7 (1.3x) |
| smoothing, slider 3.16 (session) | 87.4 | 124.5 (1.4x) | 182.8 (2.1x) | 132.2 (1.5x) |
| 2nd derivative, slider 3.16 | 125.6 | 184.8 (1.5x) | 309.2 (2.5x) | 198.1 (1.6x) |
| **smoothing slider move** (smooth + 2nd derivative) | 197.8 | 315.8 (1.6x) | 531.2 (2.7x) | 330.9 (1.7x) |
| **clip / baseline slider move** (clip + SNIP 580 + 2nd derivative) | 715.9 | 1066.7 (1.5x) | 1253.4 (1.8x) | 1052.1 (1.5x) |
| Auto Window button (smooth_optimal) | 1802.9 | 2488.0 (1.4x) | 2452.6 (1.4x) | 2475.5 (1.4x) |
| Find peaks button | 814.0 | 1140.9 (1.4x) | 1162.6 (1.4x) | 1180.7 (1.5x) |
| optimal lambda | 1000.0 | 1000 | 1000 | 1000 |
| peaks found | 8 | 8 | 8 | 8 |

### Slider operations, region (41186 points), smoother = scipy (median ms, ratio to native)

| operation | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| clip | 1.0 | 2.1 (2.2x) | 2.0 (2.1x) | 1.6 (1.7x) |
| SNIP baseline, window 1000 (widget default) | 136.7 | 229.3 (1.7x) | 219.4 (1.6x) | 241.2 (1.8x) |
| SNIP baseline, window 580 (session) | 79.1 | 127.3 (1.6x) | 162.8 (2.1x) | 138.4 (1.7x) |
| smoothing, slider 2.0 (default) | 9.2 | 14.6 (1.6x) | 23.8 (2.6x) | 16.6 (1.8x) |
| smoothing, slider 3.16 (session) | 9.3 | 15.3 (1.6x) | 21.6 (2.3x) | 16.6 (1.8x) |
| 2nd derivative, slider 3.16 | 12.9 | 22.9 (1.8x) | 27.6 (2.1x) | 24.6 (1.9x) |
| **smoothing slider move** (smooth + 2nd derivative) | 21.9 | 39.4 (1.8x) | 49.1 (2.2x) | 41.5 (1.9x) |
| **clip / baseline slider move** (clip + SNIP 580 + 2nd derivative) | 92.9 | 162.3 (1.7x) | 178.4 (1.9x) | 165.8 (1.8x) |
| Auto Window button (smooth_optimal) | 54.8 | 111.6 (2.0x) | 117.2 (2.1x) | 116.0 (2.1x) |
| Find peaks button | 103.5 | 177.7 (1.7x) | 217.4 (2.1x) | 184.0 (1.8x) |
| optimal lambda | 1000.0 | 1000 | 1000 | 1000 |
| peaks found | 9 | 9 | 9 | 9 |

### Slider operations, full (252306 points), smoother = scipy (median ms, ratio to native)

| operation | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| clip | 2.8 | 6.1 (2.1x) | 7.2 (2.5x) | 5.7 (2.0x) |
| SNIP baseline, window 1000 (widget default) | 986.3 | 1446.6 (1.5x) | 1470.7 (1.5x) | 1463.4 (1.5x) |
| SNIP baseline, window 580 (session) | 574.5 | 839.2 (1.5x) | 813.9 (1.4x) | 838.0 (1.5x) |
| smoothing, slider 2.0 (default) | 66.8 | 90.3 (1.4x) | 107.0 (1.6x) | 97.1 (1.5x) |
| smoothing, slider 3.16 (session) | 65.3 | 95.2 (1.5x) | 102.7 (1.6x) | 96.1 (1.5x) |
| 2nd derivative, slider 3.16 | 87.3 | 143.2 (1.6x) | 148.0 (1.7x) | 145.3 (1.7x) |
| **smoothing slider move** (smooth + 2nd derivative) | 150.3 | 228.2 (1.5x) | 254.5 (1.7x) | 242.1 (1.6x) |
| **clip / baseline slider move** (clip + SNIP 580 + 2nd derivative) | 677.0 | 1083.8 (1.6x) | 1009.9 (1.5x) | 995.6 (1.5x) |
| Auto Window button (smooth_optimal) | 276.9 | 470.2 (1.7x) | 558.9 (2.0x) | 434.0 (1.6x) |
| Find peaks button | 732.9 | 1134.4 (1.5x) | 1223.8 (1.7x) | 1053.1 (1.4x) |
| optimal lambda | 1000.0 | 1000 | 1000 | 1000 |
| peaks found | 8 | 8 | 8 | 8 |

### Main fit (region, 15 peaks)

|  | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| natural stop: total s (median of 3) | 19.72 (1.00x) | 34.42 (1.75x) | 36.77 (1.86x) | 38.71 (1.96x) |
| natural stop: iterations done / stop reason | 311 / flat | 311 / flat | 311 / flat | 311 / flat |
| natural stop: one iteration, median ms | 56.3 (1.00x) | 110.3 (1.96x) | 109.8 (1.95x) | 116.6 (2.07x) |
| natural stop: final R² | 0.987324 | 0.987324 | 0.987324 | 0.987324 |
| fixed 200 iterations: total s (median of 3) | 12.44 (1.00x) | 22.61 (1.82x) | 22.35 (1.80x) | 24.81 (1.99x) |
| fixed 200 iterations: iterations done / stop reason | 200 / max_iter | 200 / max_iter | 200 / max_iter | 200 / max_iter |
| fixed 200 iterations: one iteration, median ms | 59.6 (1.00x) | 101.7 (1.71x) | 104.4 (1.75x) | 115.7 (1.94x) |
| fixed 200 iterations: final R² | 0.986718 | 0.986718 | 0.986718 | 0.986718 |
| Laplace analysis s | 0.18 | 0.51 | 0.53 | 0.50 |

Largest relative difference of a fitted peak integral or apex vs native (same seed):
- fit_natural {'Pyodide, Node': '0.00e+00', 'Pyodide, Chromium worker': '0.00e+00', 'Pyodide, Firefox worker': '0.00e+00'}
- fit_fixed {'Pyodide, Node': '0.00e+00', 'Pyodide, Chromium worker': '0.00e+00', 'Pyodide, Firefox worker': '0.00e+00'}

### Refits of the error analysis (same start state and seeds on every platform)

|  | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| bootstrap refit: mean s over 8 seeds | 2.06 (1.00x) | 4.14 (2.01x) | 4.20 (2.04x) | 4.57 (2.22x) |
| bootstrap refit: median s | 2.08 | 4.13 | 4.20 | 4.58 |
| bootstrap refit: iterations run | 32 32 32 32 32 32 32 32 | 32 32 32 32 32 32 32 32 | 32 32 32 32 32 32 32 32 | 32 32 32 32 32 32 32 32 |
| bootstrap refit: task creation ms (median) | 8.3 | 11.2 | 10.4 | 10.9 |
| random restart refit: mean s over 3 seeds | 14.27 (1.00x) | 28.27 (1.98x) | 28.75 (2.01x) | 31.89 (2.24x) |
| random restart refit: median s | 12.91 | 25.57 | 26.63 | 29.40 |
| random restart refit: iterations run | 241 352 263 | 241 352 263 | 241 352 263 | 241 352 263 |
| random restart refit: task creation ms (median) | 1.7 | 2.1 | 2.0 | 2.4 |

Largest relative difference of a refitted integral vs native (bootstrap): {'Pyodide, Node': '4.28e-16', 'Pyodide, Chromium worker': '4.28e-16', 'Pyodide, Firefox worker': '4.28e-16'}

Largest relative difference of a refitted integral vs native (restart): {'Pyodide, Node': '0.00e+00', 'Pyodide, Chromium worker': '0.00e+00', 'Pyodide, Firefox worker': '0.00e+00'}

### NumPy primitives at the sizes the refiner uses

| primitive | Native CPython (faster of 2 runs) | Pyodide, Node | Pyodide, Chromium worker | Pyodide, Firefox worker |
| --- | --- | --- | --- | --- |
| mask_full_us | 7.7 | 70.6 (9.2x) | 70.5 (9.2x) | 70.1 (9.1x) |
| bool_index_full_us | 4.2 | 7.0 (1.7x) | 6.8 (1.6x) | 6.3 (1.5x) |
| exp_window_us | 6.0 | 11.4 (1.9x) | 12.1 (2.0x) | 12.9 (2.1x) |
| where_window_us | 1.6 | 3.2 (2.0x) | 3.6 (2.2x) | 4.5 (2.8x) |
| calculate_mbg_window_15peaks_us | 286.5 | 535.1 (1.9x) | 556.7 (1.9x) | 610.8 (2.1x) |
| calculate_mbg_full_15peaks_us | 6333.4 | 11013.5 (1.7x) | 11338.5 (1.8x) | 11819.0 (1.9x) |
| mean_window_us | 1.7 | 4.3 (2.6x) | 4.4 (2.6x) | 7.7 (4.5x) |
| python_loop_1000_us | 28.7 | 58.1 (2.0x) | 61.1 (2.1x) | 63.2 (2.2x) |
| svd_41k_x_60_ms | 86.6 | 319.1 (3.7x) | 330.9 (3.8x) | 296.2 (3.4x) |
| rfft_irfft_41k_us | 4806.9 | 7398.0 (1.5x) | 7614.5 (1.6x) | 7634.0 (1.6x) |

### cProfile of 30 iterations of the main fit (tottime)


Native CPython (faster of 2 runs): 1.94 s unprofiled, 2.18 s under the profiler

| % tottime | s | calls | function |
| --- | --- | --- | --- |
| 70.4 | 1.534 | 5178 | `math.py:7:multi_bi_gaussian` |
| 12.3 | 0.268 | 465 | `refiner.py:119:refine_iteration` |
| 4.9 | 0.106 | 67673 | `math.py:35:bi_gaussian` |
| 2.4 | 0.052 | 1 | `peak_starting_points.py:7:update_peak_starting_points` |
| 2.2 | 0.048 | 5178 | `data_structures.py:212:calculate_mbg` |
| 1.3 | 0.028 | 32 | `fitting_quality.py:81:calculate_fit_quality_metrics` |
| 1.1 | 0.023 | 313916 | `~:0:<method 'append' of 'list' objects>` |
| 0.6 | 0.012 | 6436 | `_methods.py:115:_mean` |

Pyodide, Node: 3.38 s unprofiled, 4.17 s under the profiler

| % tottime | s | calls | function |
| --- | --- | --- | --- |
| 65.2 | 2.722 | 5178 | `math.py:7:multi_bi_gaussian` |
| 13.7 | 0.571 | 465 | `refiner.py:119:refine_iteration` |
| 5.2 | 0.219 | 67673 | `math.py:35:bi_gaussian` |
| 2.6 | 0.109 | 1 | `peak_starting_points.py:7:update_peak_starting_points` |
| 2.6 | 0.107 | 5178 | `data_structures.py:212:calculate_mbg` |
| 1.9 | 0.078 | 313916 | `~:0:<method 'append' of 'list' objects>` |
| 1.3 | 0.056 | 32 | `fitting_quality.py:81:calculate_fit_quality_metrics` |
| 0.9 | 0.036 | 145343 | `multiarray.py:403:where` |

Pyodide, Chromium worker: 3.40 s unprofiled, 4.18 s under the profiler

| % tottime | s | calls | function |
| --- | --- | --- | --- |
| 62.5 | 2.615 | 5178 | `math.py:7:multi_bi_gaussian` |
| 12.4 | 0.521 | 465 | `refiner.py:119:refine_iteration` |
| 6.0 | 0.251 | 67673 | `math.py:35:bi_gaussian` |
| 3.5 | 0.147 | 5178 | `data_structures.py:212:calculate_mbg` |
| 2.9 | 0.122 | 1 | `peak_starting_points.py:7:update_peak_starting_points` |
| 2.9 | 0.121 | 313916 | `~:0:<method 'append' of 'list' objects>` |
| 1.3 | 0.056 | 145343 | `multiarray.py:403:where` |
| 1.2 | 0.050 | 32 | `fitting_quality.py:81:calculate_fit_quality_metrics` |

Pyodide, Firefox worker: 3.72 s unprofiled, 4.63 s under the profiler

| % tottime | s | calls | function |
| --- | --- | --- | --- |
| 62.3 | 2.885 | 5178 | `math.py:7:multi_bi_gaussian` |
| 11.5 | 0.534 | 465 | `refiner.py:119:refine_iteration` |
| 6.4 | 0.297 | 67673 | `math.py:35:bi_gaussian` |
| 3.3 | 0.151 | 1 | `peak_starting_points.py:7:update_peak_starting_points` |
| 3.2 | 0.149 | 5178 | `data_structures.py:212:calculate_mbg` |
| 3.2 | 0.147 | 313916 | `~:0:<method 'append' of 'list' objects>` |
| 1.2 | 0.058 | 145343 | `multiarray.py:403:where` |
| 1.1 | 0.050 | 32 | `fitting_quality.py:81:calculate_fit_quality_metrics` |

### Drift of the machine: native set before and after the Pyodide sets

|  | native, before | native, after |
| --- | --- | --- |
| main fit, natural stop, s | 21.27 | 19.72 |
| main fit, 200 iterations, s | 13.15 | 12.44 |
| bootstrap refit, mean s | 2.12 | 2.06 |
| restart refit, mean s | 15.51 | 14.27 |
| ACTION_smoothing_slider, region, rust smoother, ms | 34.4 | 29.4 |
| ACTION_smoothing_slider, full, rust smoother, ms | 254.5 | 197.8 |
| ACTION_baseline_or_clip_slider, region, rust smoother, ms | 113.6 | 100.4 |
| ACTION_baseline_or_clip_slider, full, rust smoother, ms | 765.2 | 715.9 |
| baseline_snip_w1000, region, rust smoother, ms | 149.3 | 138.2 |
| baseline_snip_w1000, full, rust smoother, ms | 1846.3 | 1601.4 |
