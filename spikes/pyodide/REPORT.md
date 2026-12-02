# Phase 0b report: Pyodide spike

Date: 2026-12-02. Throwaway measurement work for `docs/WEB_PORT_ROADMAP.md`,
Phase 0b. Full tables are in `results/tables.md` and `results/estimates.md`; this
file is the summary and the recommendation.

**Recommendation: go.** The core runs in Pyodide with results identical to native
Python, at about half the speed. All three targets are met on this machine. The
open risk is the error analysis on machines with fewer cores, and memory in the
browser pool, which was not measured.

## Environment

| | |
| --- | --- |
| Machine | Intel Core Ultra 5 125H, 18 logical CPUs (4 P cores with 2 threads, 8 E, 2 LP-E) |
| Native | CPython 3.13.18, NumPy 2.5.3, SciPy 1.18.1 |
| Pyodide | 314.0.8 (Python 3.14.2, NumPy 2.4.6, SciPy 1.18.0), in Node 26, headless Chromium and headless Firefox Web Workers |
| Data | `ExempleData1.csv`: full file (252,306 points) and the `Data1.pkl` region (41,186 points, 15 peaks) |
| Code | Copies of the application modules with DearPyGUI calls removed, in `core/` |

Single-instance timings were pinned to the P cores. A native run before and after
the Pyodide runs differed by 5 to 20 %, which is the noise level of every ratio
below.

## 1. `whittaker-eilers`

**Solved: the Rust package builds for Pyodide.** A WebAssembly wheel of
`whittaker-eilers` 0.2.0 was built from the upstream source with `pyodide build`
(second attempt, log in `wheel-build/attempt2.log`; toolchain installed locally in
`toolchains/`). It is 0.15 MB.

- 48 arrays (smoothing at every slider value, 2nd derivative, optimal lambda, on
  the full file and the region) compared with the native wheel: **all bit-identical**.
- The `scipy.sparse` replacement (`core/whittaker_scipy.py`) was also written. It
  finds the same optimal lambda and agrees with the Rust version to about 1e-8
  relative at the lambdas the saved sessions use (around 1,400), degrading to 1e-3
  and worse above 1e8. It is faster than the Rust wheel. It is not needed, and is
  kept only as a fallback.

Side finding: the x column of `ExempleData2.csv` is not monotonically increasing
(833 backward steps), so smoothing the unclipped file fails in both
implementations. The application hides this today with a bare `except`.

## 2. Load cost

| Asset | Compressed size |
| --- | --- |
| Pyodide runtime and standard library | 6.0 MB |
| NumPy | 2.8 MB |
| SciPy | 13.2 MB |
| pybaselines, whittaker-eilers | 0.35 MB |
| **Total needed by the core** | **about 22 MB** |
| pandas and its dependencies (file import only) | 4.5 MB more |

Start of one worker, from local files to the core imported: 6.0 s in Node, 6.3 s
in Chromium, 5.8 s in Firefox. Half of it (3.1 to 3.3 s) is the import of the
core, which is mostly the SciPy import.

Memory: 108 MB of WebAssembly heap per worker after start in both browsers. In the
Node pool, 188 MB of heap per worker at the end of a full error analysis, and
about 430 MB of process memory per worker.

## 3. Timings

Ratios are Pyodide over native.

| Operation | Native | Chromium | Firefox |
| --- | --- | --- | --- |
| Smoothing slider move, region | 29 ms | 47 ms (1.6x) | 52 ms (1.8x) |
| Clip or baseline slider move, region | 100 ms | 158 ms (1.6x) | 174 ms (1.7x) |
| Smoothing slider move, full file | 198 ms | 531 ms (2.7x) | 331 ms (1.7x) |
| Clip or baseline slider move, full file | 716 ms | 1,253 ms (1.8x) | 1,052 ms (1.5x) |
| Find peaks, region | 113 ms | 187 ms (1.7x) | 198 ms (1.8x) |
| Main fit, natural stop (311 iterations) | 19.7 s | 36.8 s (1.9x) | 38.7 s (2.0x) |
| One fit iteration | 56 ms | 110 ms (2.0x) | 117 ms (2.1x) |
| One bootstrap refit (32 iterations) | 2.06 s | 4.20 s (2.0x) | 4.57 s (2.2x) |
| One random-restart refit (mean of 3) | 14.3 s | 28.8 s (2.0x) | 31.9 s (2.2x) |

**Numerical parity.** With the same seed, the main fit stops at the same iteration
for the same reason on every platform, and fitted integrals and apexes are
identical to native (relative difference 0). Bootstrap refits differ by 4e-16
relative at most.

**Where the time goes.** On every platform, 62 to 70 % of the fit is spent in
`multi_bi_gaussian` (5,178 calls for 30 iterations), which evaluates every peak
over the whole range. Pyodide is uniformly about 2 times slower; no single
function is disproportionately slow. Speeding up that one function would help the
desktop and the browser alike.

## 4. Error analysis (512 bootstrap refits + 16 restarts)

| Run | Workers | Result |
| --- | --- | --- |
| **Pyodide in Node, full analysis, measured** | 8 | **12.2 min**, plus 8 s to start the workers; 512 of 512 bootstrap refits converged |
| Native process pool, 64 + 16 refits, extrapolated | 4 | 7.5 min |
| Native process pool, 64 + 16 refits, extrapolated | 8 | 6.7 min |
| Native process pool, 64 + 16 refits, extrapolated | 16 | 6.6 min |

On this machine the pool stops scaling beyond the 4 P cores: with 8 workers a
refit takes 1.7 to 1.85 times longer than alone, and 16 workers bring nothing.

Ideal-scaling estimates from single-refit times, for a machine whose cores are all
as fast as a P core here: 11 to 12 min on 4 workers, 6 min on 8, 3 min on 16 in a
browser.

## 5. Against the roadmap targets

| Target | Result | Verdict |
| --- | --- | --- |
| Slider recomputation under about 200 ms | 47 to 174 ms on a clipped region; 0.3 to 1.25 s on a full 250,000-point file (native is 0.2 to 0.7 s there) | Met for clipped data. Full files need the debounce and a busy indicator, as on the desktop |
| Main fit no more than about 3 times slower than native | 1.9 to 2.0 times | Met |
| Full error analysis on 8 cores under about 15 min | 12.2 min measured in Node with 8 workers | Met on this machine |

## Not measured

- Pools inside Chromium and Firefox (only the Node pool was run), and browser
  memory with 8 workers.
- Node pools with 4 and 16 workers.
- Cold and warm page load over HTTP (download plus compile time). The start times
  above are from local files.
- Any machine other than this one. A 4-core laptop should need about twice as long
  for the error analysis as the 8-worker figure, by the ideal-scaling estimate.
- Safari.

## Consequences for the roadmap

- Smoother: use the Rust package built for Pyodide. The build recipe must become a
  build script in Phase 2, and the wheel must be stored somewhere, since the
  toolchain is 2.9 GB.
- Bootstrap sample count (decision D5): no reduction is needed on this machine.
  Keep 512 and 16, show a time estimate, and make the pool size follow the number
  of cores with a cap for memory (about 200 MB of heap per worker).
- Pool workers do not need pandas. Loading SciPy lazily in pool workers would cut
  their start time and memory, if the refit path can avoid importing it.

## What is kept

Only this report, `results/tables.md`, `results/estimates.md` and the WebAssembly
wheel in `wheels/` are tracked by git. The benchmark scripts ran on a patched copy
of the application made before the core was extracted; they are superseded by
`msmbg_core` and were not kept. The items under "Not measured" are to be measured
on the real browser engine in Phase 2.

The wheel was built from the upstream source of `whittaker-eilers` 0.2.0 with
`pyodide build` for Pyodide 314.0.8. Phase 2 must turn this into a build script.
