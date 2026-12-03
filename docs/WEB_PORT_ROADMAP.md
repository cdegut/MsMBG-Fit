# MsMBG-Fit web port: feasibility and roadmap

This document is the working plan for turning MsMBG-Fit from a DearPyGUI desktop
application into a web application that runs **entirely in the browser**: a React
interface, with the existing Python core executed by Pyodide (CPython compiled to
WebAssembly) inside Web Workers. There is no application server. The result is a
folder of static files.

It is written for the agents who will do the work, one phase at a time. Read
sections 1 to 4 once, then work from the phase you were assigned in section 5.
Status is tracked in the checklist at the end.

---

## 1. Feasibility

**Verdict: feasible, with one thing to measure first.** Every numerical dependency
either ships with Pyodide or can be made to. What is not yet known is how long the
error analysis takes in a browser. Phase 0b measures it before anything else is
built.

### 1.1 What "WebAssembly core" means here

Python is not compiled to WebAssembly function by function. Two routes exist:

| Route | What it is | Assessment |
| --- | --- | --- |
| **Pyodide** | The CPython interpreter, NumPy and SciPy are already compiled to WebAssembly. The core runs as the same Python source as on the desktop. | **Chosen.** One implementation of the science, shared with the desktop app. Algorithm changes stay in Python. |
| Rewrite the core in Rust or C++ | Roughly 3,000 lines of numerics rewritten and compiled with `wasm-bindgen`. | Faster and a much smaller download, but every future change to the fit would be made in a second language, and numerical parity with the Python version would have to be proven and maintained. Kept as a fallback for a hot loop only (section 5, Phase 0b). |

### 1.2 Dependencies in Pyodide

Checked against the Pyodide package list and PyPI on 2026-12-02.

| Dependency | Used for | In the browser |
| --- | --- | --- |
| `numpy` | everything, including `fft` and `linalg.svd` | Built into Pyodide |
| `scipy` | `find_peaks`, `medfilt`, `quad` | Built into Pyodide |
| `pybaselines` | SNIP baseline | Pure Python wheel, installs as is |
| `pandas` | `read_csv`, `read_excel` | Built into Pyodide (a newer major version than the desktop lock file). `xlrd` is built in, `openpyxl` is pure Python |
| `scikit-learn` | one `LinearRegression` in `peak_starting_points.py` | Built in, but a large download for one straight-line fit. Replace with NumPy least squares |
| `whittaker-eilers` | smoothing, 2nd derivative, optimal lambda | No published WebAssembly build, but Phase 0b built one with `pyodide build`; its output is bit-identical to the native wheel |
| `matplotlib`, `seaborn` | colour lists only | Not needed |
| `multiprocessing`, `ProcessPoolExecutor` | error analysis | **Not available.** Replaced by a pool of Web Workers |
| `dearpygui` | GUI | Not needed |

The fit itself uses no SciPy optimiser. `refiner.py` is custom NumPy code, which is
why it ports without difficulty.

### 1.3 What this choice removes and what it costs

Removed, compared with a server-backed design: the backend, authentication, user
sessions, job queues, CPU sharing between users, data protection questions (spectra
never leave the user's computer), and hosting costs. Any static host works, including
GitHub Pages.

Costs:

- **Speed.** NumPy in WebAssembly is slower than native, and the error analysis
  (512 bootstrap refits plus 16 restarts) runs on the user's own cores rather than
  on a 16-core machine. On a 4-core laptop this may be long. Measured in Phase 0b.
- **Memory.** Each worker holds its own Python interpreter, NumPy and SciPy. The
  pool size has to be capped.
- **First load.** Tens of megabytes of WebAssembly and wheels, cached afterwards.
- **No shared memory by default.** Workers exchange messages. A running Python call
  cannot be interrupted from outside, so long jobs must be written to run in steps
  (section 3.1).

### 1.4 What the code looks like today

About 7,500 lines of Python, roughly 1,000 `dpg.*` calls in 12 files, no tests.

| Group | Files | Lines | `dpg` calls | Fate |
| --- | --- | --- | --- | --- |
| Pure numerics | `math.py`, `fitting/refiner.py`, `fitting/peak_starting_points.py`, `data_structures.py` | ~1,300 | 0 | Move to core as is |
| Numerics with GUI calls mixed in | `fitting/fitting_quality.py` (12), `fitting/MBGfit.py` (19), `finding.py` (48), `matching.py` (79), `rendercallback.py` (9) | ~3,100 | ~170 | Split: logic to core, drawing dropped |
| Pure GUI | `main.py`, `intialise.py`, `finding_dpg.py`, `matching_dpg.py`, `fitting/dpg_fitting.py`, `fitting/dpg_callbacks.py`, `dpg_style.py`, small helpers | ~2,700 | ~800 | Rewritten in React |

### 1.5 Coupling that has to be removed

Each item is a task in Phase 1.

- **Settings are read from widgets inside compute code.**
  `dpg.get_value("use_reduced")`, `"fitting_r2"`, `"accept_only_improving"`,
  `"baseline_window"`, `"smoothing_window"` and others are read in `MBGfit.py`,
  `fitting_quality.py`, `finding.py` and `matching.py`, some on every iteration of
  the fit loop.
- **Progress and live curves are pushed from inside the fit loop.**
  `refine_peak_parameters` calls `show_MBG`, sets the `residual` series and the
  `Fitting_indicator_text` on every iteration.
- **Stop is a polled widget**, read with `dpg.get_value("stop_fitting_button")`.
- **The error analysis owns its process pool.** `advanced_statistical_analysis`
  builds tasks, creates a `ProcessPoolExecutor` per batch, waits, aggregates and
  updates widgets in one function. Each task (`QuickFitInterface`) carries the whole
  spectrum.
- **Matching is computed while drawing.** `matching.redraw_blocks` both draws the
  blocks and fills `peak.matched_with`. `dpg_callbacks.draw_base_projection` also
  resets `matched_with` as a side effect. Theoretical m/z lines are stored on
  `RenderCallback.mz_lines`, and molecular weights and charges live only in widgets.
- **Global singletons.** `get_global_msdata_ref()` and
  `get_global_render_callback_ref()` are imported everywhere.
- **The render loop does work.** `RenderCallback.execute` debounces baseline
  correction by waiting for 20 stable frames.
- **Sessions are pickles** of the whole `MSData` object, tied to the module path
  `modules.data_structures`.
- **Output to the terminal.** `matching.print_to_terminal` prints results for the
  user to copy.

### 1.6 Size of the work

| Phase | Size | Risk |
| --- | --- | --- |
| 0a. Safety net | Small | Low |
| 0b. Pyodide spike (go or no-go) | Small | This is where the risk is found |
| 1. Core extraction | Large | High: silent numerical changes |
| 2. Browser engine (workers, pool, packaging) | Medium | Medium |
| 3. Frontend foundation and plot component | Medium | Medium: plot performance |
| 4. The four tabs | Large | Low once Phase 3 is solid |
| 5. Parity and end-to-end tests | Medium | Low |
| 6. Static deployment | Small | Low |

---

## 2. Decisions for the maintainer

Assumed defaults. An agent must not change them without the maintainer's agreement.

| # | Question | Assumed default |
| --- | --- | --- |
| D1 | Pyodide, or a rewrite of the core in a compiled language? | Pyodide. Revisit only if Phase 0b fails its targets. |
| D2 | Where is it hosted? | Static files, on GitHub Pages or any web server. Pyodide and all wheels are served from the same site, with versions pinned, not from a public CDN. |
| D3 | Does the desktop app survive? | Yes, until the web app reaches parity. It runs on the same core and is the reference. |
| D4 | What happens to existing `.pkl` sessions? | A new `.msmbg` format becomes the default. The web app can still import `.pkl`, since unpickling happens inside the browser sandbox on the user's own file. |
| D5 | Can the number of bootstrap samples be reduced in the browser? | Decided after Phase 0b, from the measured timings. Default stays 512 and 16. |

---

## 3. Target architecture

```
msmbg_core/        Pure Python. No dearpygui, no multiprocessing, no browser code.
modules/           Existing DearPyGUI app, rewired to call msmbg_core.
msmbg_web/         Thin Python facade called from JavaScript (runs in Pyodide).
web/               React + TypeScript + Vite. Workers, pool, UI.
tests/             core/ (golden and unit), pyodide/ (same goldens in WebAssembly),
                   e2e/ (Playwright).
tools/             Build scripts: core wheel, Pyodide asset bundle.
```

```mermaid
flowchart LR
  UI[React UI<br/>main thread] <-->|messages, transferable arrays| SW[Session worker<br/>Pyodide + msmbg_core<br/>holds the Session]
  UI <--> P1[Pool worker 1<br/>Pyodide + msmbg_core]
  UI <--> P2[Pool worker 2]
  UI <--> PN[Pool worker N]
  SW -. refit tasks via UI .-> P1
```

### 3.1 Core (`msmbg_core`)

- `Session`: owns one `MSData`, the settings and the matching inputs. Replaces both
  global singletons.
- Settings as dataclasses, the single source of truth: `FindingSettings`,
  `FitSettings`, `MatchingSettings` (inventory in section 6).
- **Long operations are steppable.** This is the constraint the browser imposes, and
  it also suits the desktop app.
  - The main fit is a generator. Each iteration yields a progress object (iteration
    number, metrics, progress text). The caller decides when to ask for curves and
    when to stop. The `yield` goes where `render_callback.execute()` is today.
  - The error analysis is split into three pure parts: `make_tasks(...)` returns
    small picklable tasks, `run_task(task, context)` performs one refit,
    `collect(results)` computes the standard errors. The spectrum and other shared
    data form a `context` sent to each worker once, not with every task.
  - The desktop app drives the generator from its callback and runs tasks on its
    `ProcessPoolExecutor`. The browser drives the generator from JavaScript and runs
    tasks on Web Workers. Same code, two drivers.
- Matching becomes a pure function returning a result object (blocks, lines,
  annotations, per-peak `matched_with`, quality scores, table rows). Nothing in core
  draws.
- Random numbers come from an object passed in, so that tests can seed it and each
  pool worker gets an independent stream. It must be a `numpy.random.RandomState`
  (the legacy generator behind `np.random.seed`), not `default_rng`: the golden
  files were recorded with `np.random.seed(n)`, and `RandomState(n)` reproduces
  that stream exactly. The calls must also stay in the same order.
- Session files: a zip named `*.msmbg` containing `session.json` (versioned schema:
  settings, peaks, fit summary, matching inputs, Laplace correlation) and
  `original_data.npy`. Derived arrays are recomputed on load.
- The core supports both the desktop Python version and the Python version of the
  pinned Pyodide release.

### 3.2 Browser engine

- **Session worker.** One Web Worker loads Pyodide, installs the `msmbg_core` wheel
  and holds the `Session`. All Python runs off the main thread.
- **Facade.** `msmbg_web` exposes plain functions (load file, set settings, find
  peaks, start fit, step fit, matching, export) and converts results to plain
  objects and typed arrays. Curves cross the worker boundary as transferable
  `Float64Array` buffers, never as JSON.
- **State.** The worker is authoritative. Every call that changes something returns
  the new `revision` and the list of resources that changed, and the UI refetches
  those. No science is duplicated in TypeScript.
- **Fit loop.** The worker steps the fit generator for a time budget of about
  100 ms, posts progress and a decimated live curve, then yields to its event loop
  so a pending Stop message is processed. No special HTTP headers are required.
- **Pool.** N extra workers, each with Pyodide and the core, created lazily on the
  first error analysis. N defaults to the number of logical cores minus one, with a
  cap set from the memory measured in Phase 0b. The UI dispatches tasks, forwards
  results to the session worker, and shows progress and a time estimate. Stop
  terminates the pool workers.
- **Files.** Open with a file input or drag and drop, the bytes go to the worker.
  Save is a browser download.
- **Packaging.** A build script produces the core wheel and copies the pinned Pyodide
  distribution and the required wheels into the site's assets. A service worker may
  cache them for offline use.

### 3.3 Frontend

- React, TypeScript, Vite. Worker calls wrapped in a typed client.
- Plots: **uPlot**. It draws several hundred thousand points on canvas and has draw
  hooks for overlays. One shared `SpectrumPlot` component provides: line series,
  shaded series, vertical lines, data-space bands, annotations, a draggable vertical
  line, programmatic zoom, and min/max decimation per pixel column.
- Small state store (Zustand): session snapshot, curve cache keyed by revision, job
  state, log.
- A sortable table for the peak table, with coloured cells and tooltips.
- Layout follows the current four tabs: Home, Peak Finding, Fitting and
  deconvolution, Matching. A loading screen covers the first start of Pyodide.

### 3.4 DearPyGUI to web mapping

| Today | Web |
| --- | --- |
| `dpg.file_dialog` open | File input, then a sheet picker for multi-sheet Excel |
| `dpg.file_dialog` save `.pkl` | Download of a `.msmbg` file |
| Viewport title with dataset name | Page header |
| `message_box` log | Log panel |
| Slider, input, checkbox with callback | Controlled input, debounced call to the worker |
| Render-loop baseline debounce | Debounce in the UI, recompute in the worker |
| `add_line_series`, `add_shade_series` | uPlot series |
| `add_drag_line` (user peaks) | Draggable line overlay, throttled update of the peak |
| `draw_line` with `thickness=block_width` (matching blocks, peak width markers) | Band drawn in data coordinates from `x - w/2` to `x + w/2`, which is what the matching test in `redraw_blocks` means |
| `add_plot_annotation` | Annotation overlay |
| `set_axis_limits` then `split_frame` (zoom to peak) | `setScale`, UI only |
| Table sort callback | Sort in the UI |
| Selectable used as Stop | Stop button |
| `ProcessPoolExecutor` | Web Worker pool |
| `print_to_terminal` | Copy to clipboard and download as text or CSV |
| `dpg_style.py` themes | CSS variables. Keep the peak colours from `modules/var.py` and the quality colour thresholds from `dpg_callbacks.quality_theme` |

---

## 4. Rules for every agent

1. **Do not change numerical behaviour.** Phases 0 to 2 are refactoring. Constants,
   thresholds, iteration order and formulas stay exactly as they are. If a refactor
   forces a behaviour change, list it under "Behaviour changes" in your hand-off and
   get the maintainer's agreement.
2. **The golden tests must pass before and after every change** to core, natively
   and, from Phase 2 on, inside Pyodide. If they fail, the refactor is wrong, not
   the test.
3. **`msmbg_core` never imports `dearpygui`, `multiprocessing`,
   `concurrent.futures`, `js`, `pyodide` or anything from `modules/`.** A test
   enforces it.
4. **No science in TypeScript.** If the UI needs a number, the worker computes it.
5. **The desktop app keeps working until Phase 5 is signed off** (D3). After each
   Phase 1 step, launch it and run the README workflow on `ExempleData1.csv`.
6. **One phase or sub-phase per branch.**
7. **Hand-off note.** End each phase by updating the checklist in section 7 and
   adding a short note: what was done, what was left, behaviour changes, anything
   the next agent must know.
8. Do not add features or tidy unrelated code. Dead code found on the way (for
   example `dpg_test.py`, `read_excel.py`, `dpg_draw.py`, `MSData.import_csv`) is
   listed in the hand-off note, not deleted silently.

---

## 5. Phases

### Phase 0a: safety net

Goal: be able to prove that later phases change no result.

1. Add `pytest` as a dev dependency and a `tests/` folder.
2. Write a headless harness that drives the *current* code end to end without
   opening a window: create the DearPyGUI context, build the windows as `main.py`
   does, do not show the viewport, load a CSV through `finalise_loading`, set widget
   values with `dpg.set_value`, call the callbacks directly. Use a virtual display
   (`xvfb-run`) if DearPyGUI needs one.
3. Record golden outputs as JSON in `tests/golden/` for at least
   `synthetic_bi_gaussian.csv`, `synthetic_multi_bi_gaussian.csv`, and a clipped
   region of `ExempleData1.csv` with baseline correction on. For each: baseline and
   corrected data (a few sampled values and summary statistics), smoothed data, 2nd
   derivative, found peaks, every `peak_params` field after the main fit, the
   `FitSummary`, the Laplace results, and the matching result for one series with a
   fixed molecular weight.
4. Comparisons use a relative tolerance, not exact equality: results will later be
   reproduced in WebAssembly with a different NumPy build.
5. The main fit calls `np.random.permutation` (`MBGfit.py`), and the error analysis
   uses `np.random` throughout. Seed the global generator in the harness so the
   goldens are reproducible. Record a reduced error analysis (for example 32
   bootstrap samples) the same way.
6. Unit tests for the pure functions in `modules/math.py`.

Done when: `uv run pytest` passes on a clean checkout, and deliberately changing a
constant in `refiner.py` makes it fail.

### Phase 0b: Pyodide spike (go or no-go)

Goal: retire the two real unknowns before investing in Phase 1. This is throwaway
code in a scratch folder. It may copy and patch the current modules freely.

1. **`whittaker-eilers`.** Try, in this order:
   a. Build a Pyodide wheel from the upstream source with `pyodide build` (the
      package is a PyO3 crate with a stable-ABI wheel, which is the supported case).
   b. If that fails, write a replacement with `scipy.sparse` that reproduces
      `smooth` for unevenly spaced x and `smooth_optimal`, and compare it with the
      Rust version on the three example files. Report the largest difference.
   Option a keeps the numbers identical and is preferred.
2. **Load.** A minimal page that starts Pyodide in a worker, installs NumPy, SciPy,
   `pybaselines` and the smoother, and imports the patched core. Record download
   size, cold and warm start time, and memory per worker.
3. **Timings**, on a clipped region of `ExempleData1.csv` with a realistic number of
   peaks, native Python against Pyodide in Chrome and Firefox:
   - baseline, smoothing, 2nd derivative (these run on every slider move);
   - one iteration of the main fit, and a full fit;
   - one bootstrap refit.
4. From these, estimate the full error analysis for 4, 8 and 16 workers, and the
   memory that many workers need.

Report to the maintainer with the numbers. Suggested targets: slider-driven
recomputation under about 200 ms, main fit no more than about 3 times slower than
native, full error analysis on 8 cores under about 15 minutes. If the error analysis
misses badly, the options are, in order: fewer samples in the browser (D5), profile
`refiner.refine_iteration` and vectorise it, then move that one function to a
compiled extension built for both desktop and Pyodide.

Done when: the maintainer has the report and has said go.

### Phase 1: extract the core

Goal: `msmbg_core` contains all the science, with no GUI or process-pool imports,
and the desktop app runs on top of it with unchanged results.

Do the sub-phases in order. Each ends with green golden tests and a manual run of
the desktop app.

- **1a. Package and state.** Create `msmbg_core` as an installable package. Move
  `math.py`, `data_structures.py`, `fitting/refiner.py`,
  `fitting/peak_starting_points.py`. Leave thin re-export modules in `modules/` so
  imports and old pickles keep working. Introduce `Session` and the settings
  dataclasses. The desktop side keeps one module-level `Session`; core functions
  receive what they need as arguments. Replace `LinearRegression` with NumPy least
  squares and drop `scikit-learn`, `matplotlib` and `seaborn` from the core's
  dependencies. Apply the smoother decision from Phase 0b.
- **1b. Peak finding.** Split `finding.py`: `peaks_finder`, `get_peak_A_init`, and
  adding, moving, resizing and deleting user peaks become core functions on
  `Session`. Adding a peak takes its x position as an argument (today it reads the
  plot's axis limits). Move baseline, clipping, smoothing and 2nd derivative
  orchestration out of `rendercallback.py` and `finding_dpg.py` into core functions
  that return arrays.
- **1c. Main fit as a generator.** `MBG_fit`, `initial_peaks_parameters` and
  `refine_peak_parameters` take `FitSettings` and yield progress. Settings are
  snapshotted when the fit starts. Today `use_reduced` and `show_residual_checkbox`
  are re-read on each iteration: list this as a behaviour change. The desktop
  callback drives the generator and does what the inline widget calls did.
- **1d. Error analysis as tasks.** Split `advanced_statistical_analysis` into
  `make_tasks`, `run_task` and `collect` as described in section 3.1, with the
  shared `context` separated from the per-task data. `run_advanced_statistical_analysis`
  and the combination of bootstrap, Laplace and restart errors move to core. The
  desktop app keeps its `ProcessPoolExecutor`, batching, progress text and Stop on
  top of these three functions. Random numbers come from a passed-in generator.
- **1e. Matching.** The largest untangling job. Produce
  `compute_matching(session) -> MatchingResult` containing everything
  `redraw_blocks`, `draw_mz_lines`, `matching_quality`, `check_mass_difference`,
  `check_integral_ratio`, `analyze_series`, `refine_matching` and
  `print_to_terminal` compute. Molecular weight, charges and number of peaks per
  series move from widgets into `MatchingSettings`. The desktop drawing code becomes
  a renderer of `MatchingResult`. Remove the `matched_with` reset from
  `draw_base_projection`.
- **1f. Session files.** Implement `.msmbg` save and load in core, with a schema
  version and the upgrade logic that `upgrade_peak_params` and `upgrade_fit_summary`
  provide today. Keep `.pkl` import. Check that the four `.pkl` files in the
  repository load and convert.

Watch for: NumPy scalars and `NaN` in values that will be serialised
(`FitSummary.r2_flat_gain` starts as `NaN`); integer peak ids used as dictionary keys
(user-added peaks start at 500); `peak_params.is_bad` being a property.

Done when: golden tests pass against `msmbg_core` called directly, in an environment
where DearPyGUI is not installed; `grep -r "dpg\." msmbg_core` is empty; the import
test of rule 3 passes.

### Phase 2: browser engine

Goal: the whole workflow can be driven from a script in a browser, with no UI.

1. Build script: `msmbg_core` wheel, pinned Pyodide distribution, required wheels,
   all copied into `web/public/`.
2. Session worker and the `msmbg_web` facade, with a typed TypeScript client.
3. Curve transfer as typed arrays, and the revision and invalidation mechanism.
4. Stepped fit with time budget, live progress, decimated live curves, Stop.
5. Worker pool: lazy start, context broadcast, task dispatch, result collection,
   progress with time estimate, Stop by termination, pool size setting.
6. File import (CSV, Excel with sheet selection, `.msmbg`, `.pkl`) and export. Input
   validation with clear messages: two numeric columns after dropping empty rows.
7. Run the golden tests inside Pyodide (Playwright driving a test page, or Pyodide
   under Node) in continuous integration.

Done when: a browser test loads a CSV, finds peaks, fits, runs a reduced error
analysis on the pool, matches one series and exports a session, and the results
match the golden files within tolerance.

### Phase 3: frontend foundation

Goal: a working shell and a plot component good enough that the tabs are assembly
work. Can start in parallel with Phase 2, against a mocked client.

1. Vite, React, TypeScript, linting, the state store, the curve cache.
2. `SpectrumPlot` with every capability listed in section 3.3. Build it against
   `ExempleData2.csv` (450,000 points) from the start.
3. App shell: loading screen, tabs, header with dataset name, log panel, job status
   bar with Stop.
4. Home tab: open data, sheet picker, open and save session.
5. Theme: light theme as CSS variables, peak colour list from `modules/var.py`.

Done when: a 450,000-point spectrum loads, pans and zooms smoothly, a dragged line
reports its position, and a band, an annotation and a shaded series render correctly
at any zoom level.

### Phase 4: the tabs

Three independent work items once Phases 2 and 3 are merged. They can run in
parallel, one agent each. For each tab, the source of truth for what must exist is
the corresponding `*_dpg.py` file: every widget, label and tooltip text is carried
over.

- **4a. Peak Finding** (`finding_dpg.py`, `finding.py`): clipping sliders with plus
  and minus buttons, smoothing slider (logarithmic, see `finding_callback.py`) and
  automatic smoothing, smoothed data and 2nd derivative toggles, baseline toggle and
  window with the automatic window, threshold display, detection parameters, find
  and clear, found-peaks table with tick boxes, user peaks with drag, width edit and
  delete.
- **4b. Fitting** (`dpg_fitting.py`, `dpg_callbacks.py`): plot with corrected data,
  MBG, residual, fitted peaks with shading and labels, initial peaks, baseline
  projections; fit options; stopping criteria panel with the status of each
  criterion; live progress during the fit; fit summary; peak table with sorting,
  quality colours, flags, error breakdown tooltips, the "Good" tick box and zoom to
  peak; Laplace analysis; error analysis with progress, time estimate and Stop.
- **4c. Matching** (`matching_dpg.py`, `matching.py`): plot with blocks, theoretical
  lines and annotations; up to 10 series each with molecular weight, charges, number
  of peaks and refine; tolerance; hide bad peaks; matched peaks display; quality
  scores; mass difference and integral ratio tables; copy and download of results.

Done when, for each tab: every control of the DearPyGUI tab has an equivalent, and
the README workflow can be completed for that tab in the browser.

### Phase 5: parity and end-to-end tests

1. Playwright tests running the README workflow on a synthetic file and on
   `ExempleData1.csv`, comparing the peak table with the golden values.
2. A parity checklist, tab by tab, comparing the desktop and web apps on the same
   session file. Differences are fixed or listed for the maintainer.
3. Performance and memory pass in Chrome, Firefox and Safari: slider drags, live
   fit updates, a full error analysis, behaviour when a worker runs out of memory.
4. Maintainer sign-off. Only after this may the desktop app be retired (D3).

### Phase 6: static deployment

1. Production build and a continuous integration workflow that publishes the site
   (GitHub Pages by default, D2).
2. Long-lived caching of the Pyodide assets, with versioned file names. Optional
   service worker for offline use.
3. Documentation: README section for the web app, a note that data stays in the
   browser, supported browsers, expected duration of the error analysis by number of
   cores.

---

## 6. Settings inventory

Every tag below is read with `dpg.get_value` today. Each becomes a settings field or
UI-only view state. The Phase 1 agent completes this table from the source and keeps
it as the checklist for 1a to 1e.

| Tag | Used in | Becomes |
| --- | --- | --- |
| `L_data_clipping`, `R_data_clipping` | clipping | `FindingSettings` |
| `smoothing_window` (stored as log10) | smoothing, fit | `FindingSettings` |
| `baseline_correction_checkbox`, `baseline_window` | baseline | `FindingSettings` |
| `peak_detection_threshold`, `threshold_x100`, `peak_detection_width`, `peak_detection_distance`, `use_2nd_derivative_checkbox` | peak detection | `FindingSettings` |
| `use_lorentzian_checkbox` | peak model | `FitSettings` |
| `fitting_iterations`, `theta_threshold_selector`, `fitting_r2`, `fitting_r2_flat` | stopping criteria | `FitSettings` |
| `use_filtered`, `use_gaussian`, `use_reduced`, `accept_only_improving` | fit options | `FitSettings` |
| `nb_peak_series`, `block_width`, `refinement_width`, `hide_bad_peaks` | matching | `MatchingSettings` |
| `molecular_weight_{k}`, `charges_{k}`, `nb_peak_show_{k}` | matching series | `MatchingSettings.series[k]` |
| `compare_checkbox_{k}`, `compare_set_{k}` | integral comparison | `MatchingSettings` |
| `show_smoothed_data_checkbox`, `show_derivative2nd_checkbox`, `show_residual_checkbox`, `show_projection_checkbox` | display only | UI view state |
| `stop_fitting_button` | stop | Stop request to the job driver |
| `sheet_selector` | Excel import | Import parameter |

---

## 7. Progress

- [x] Phase 0a: safety net
- [x] Phase 0b: Pyodide spike (measurements done, report in `spikes/pyodide/REPORT.md`; awaiting maintainer go)
- [x] Phase 1a: package and state
- [x] Phase 1b: peak finding
- [x] Phase 1c: main fit as a generator
- [x] Phase 1d: error analysis as tasks
- [x] Phase 1e: matching
- [x] Phase 1f: session files
- [x] Phase 2: browser engine
- [x] Phase 3: frontend foundation
- [x] Phase 4a: Peak Finding tab
- [x] Phase 4b: Fitting tab
- [x] Phase 4c: Matching tab
- [ ] Phase 5: parity and end-to-end tests (tests, parity list and performance pass done in Chromium and Firefox; Safari and the maintainer sign-off remain)
- [ ] Phase 6: static deployment (workflow and documentation ready; the first publication happens when the branch reaches `main` and Pages is set to "GitHub Actions")

### Hand-off notes

#### 2026-12-02, Phase 0a: safety net

Done:

- `tests/scenarios.py`: four scenarios described as data (what the user does), so
  that later drivers replay the same ones. Together they cover both peak models,
  both detection modes, baseline on and off, smoothed and raw fitting, width
  regularisation on and off, accept-only-improving, a user-added peak, the reduced
  error analysis, two matching series with refinement and integral ratio, and all
  four stop reasons (`max_iter`, `theta`, `r2`, `flat`).
- `tests/harness.py`: drives the current application through its DearPyGUI
  callbacks. It needs no display and no virtual display: the context is created and
  the windows are built, but no viewport is shown.
- `tests/golden/*.json`: recorded results. `uv run pytest` takes about 15 seconds.
  `uv run pytest --update-golden` re-records.
- `tests/test_math.py`: unit tests of `modules/math.py` against analytic values.

For the next agent:

- Each scenario runs in its own process, because the application state is global.
- Phase 1 adds a second driver that replays `SCENARIOS` on `msmbg_core` and must
  produce the same snapshots. Keep the DearPyGUI driver until Phase 5.
- With the seed set, everything is reproduced bit for bit on one machine, except
  the error analysis, which differs in the last digit: finished refits are read
  from a set, so their order varies. The comparison tolerance is 1e-6 relative
  (`MSMBG_GOLDEN_RTOL`). It may need loosening for WebAssembly, where an iterative
  fit can amplify rounding differences. Judge that in Phase 2, not before.
- In the tests the error analysis runs its refits in-process, one after the other,
  on the seeded stream (`_SerialExecutor` replaces `ProcessPoolExecutor`), with 24
  bootstrap samples and 4 restarts instead of 512 and 16.
- `add_peak` places the new peak at the centre of the plot's x axis, which is 0
  without a viewport. The harness then drags it, as a user would.
- Changing one constant in `refiner.py` (the 1 % width adjustment) was detected by
  the real-data scenario only. The synthetic scenarios do not exercise every branch
  of the refiner.

Existing behaviour found while writing the tests, recorded as is and **not fixed**
(rule 1). For the maintainer to decide:

1. `finding_dpg.auto_window_callback` applies `log10` twice: it takes the log of
   the optimal lambda, then `set_smoothing_window` takes the log again. The slider
   ends up at `log10(log10(lambda))`, and the callback raises a math error when the
   optimum is 1. The harness records the optimal lambda itself and does not call
   the callback.
2. `math.bi_Lorentzian_integral` returns `A * pi * (wL + wR)`. The area of the
   curve drawn by `bi_Lorentzian` is half of that. Ratios between peaks are
   unaffected, absolute Lorentzian integrals are doubled.
3. `matching.matching_quality` shows "Warning! None modes detected" for a series
   with fewer than three matched peaks, and its "No matching peaks" and "Only 1
   peak match" messages are overwritten on the next line.
4. In the real error analysis on Linux, worker processes are forked and all start
   with the same random state. Bootstrap data and starting points are drawn in the
   parent and are unaffected; only the order in which peaks are refined inside each
   refit is the same sequence in every worker.

Dead code seen: `modules/dpg_test.py`, `modules/read_excel.py`,
`modules/dpg_draw.py`, `MSData.import_csv`, `MSData.fft_filter_data`.

#### 2026-12-02, Phase 0b: Pyodide spike

Full report: `spikes/pyodide/REPORT.md`. Recommendation: go.

- `whittaker-eilers` builds for Pyodide and gives bit-identical results. The wheel
  is kept in `spikes/pyodide/wheels/`. Phase 1a keeps the package as it is; the
  `scipy.sparse` replacement is not needed.
- Pyodide is about 2 times slower than native, uniformly. With the same seed the
  fit is identical to native (same stopping iteration, relative difference 0), so
  the golden tolerance of 1e-6 should hold in WebAssembly.
- Targets: slider recomputation 47 to 174 ms on a clipped region (met; a full
  250,000-point file takes 0.3 to 1.25 s and needs a busy indicator); main fit 1.9
  to 2.0 times native (met); full error analysis 12.2 min with 8 workers in Node
  (met on the test machine, 4 fast cores plus slower ones).
- About 22 MB to download, about 6 s to start a worker, about 200 MB of heap per
  pool worker.
- Not measured: pools inside browsers, browser memory with a full pool, page load
  over HTTP, other machines, Safari. Phase 2 must measure these when the real pool
  exists.
- D5: no reduction of the bootstrap sample count is needed on the test machine.
- `multi_bi_gaussian` takes 62 to 70 % of the fit time on every platform. It is the
  place to optimise later, outside the refactoring phases.
- The x column of `ExempleData2.csv` is not monotonically increasing (833 backward
  steps); smoothing the unclipped file fails and the application silently ignores
  it.

#### 2026-12-02, Phase 1a: package and state

Done:

- `msmbg_core/` holds `math.py`, `data_structures.py`, `fitting/refiner.py`,
  `fitting/peak_starting_points.py`, plus the new `settings.py` and `session.py`.
  The files of the same name in `modules/` are re-export shims.
- The desktop application has one `Session`, created in
  `modules/data_structures.py` (`get_session()`). `get_global_msdata_ref()` returns
  its spectrum. `RenderCallback` is now a plain class wrapping the session;
  `working_peak_list` and `mz_lines` live on the session.
- `LinearRegression` replaced by `linear_regression` in
  `peak_starting_points.py`. The golden files still match at a relative tolerance of
  1e-13. `scikit-learn` is removed from the dependencies; `threadpoolctl`, which
  came with it and limits BLAS threads in the refit workers, is now listed
  explicitly.
- `tests/test_core.py`: forbidden imports in the core (rule 3), the core imports
  without loading DearPyGUI, the four `.pkl` sessions of the repository still load,
  and the defaults of the settings dataclasses equal the widget defaults.

Left for later, deliberately:

- `msmbg_core` is a top-level folder imported from the repository root, like
  `modules/`. It has no packaging metadata yet; the wheel build belongs to Phase 2.
- The settings dataclasses exist but nothing reads them yet. Sub-phases 1b to 1e
  add, each for its own part, the function that copies widget values into them.
- `MSData` still stores its own copy of some settings (baseline, detection,
  smoothing, matching inputs), because sessions are pickles of it. Phase 1f merges
  the two.
- `matplotlib` and `seaborn` are still dependencies of the desktop application
  (`var.py` imports one without using it, `dpg_callbacks.py` takes a colour palette
  from the other). The core does not import them.

Behaviour changes:

- Sessions saved from now on name `msmbg_core.data_structures` in the pickle.
  Versions of the application from before this phase cannot open them. Older
  sessions open in the new version as before.

Not done: the manual run of the desktop application (rule 5). The headless tests
drive the same callbacks, but nobody has looked at the window since the move.

#### 2026-12-02, Phase 1b: peak finding

Done:

- `msmbg_core/finding.py`: clipping, baseline, smoothing, 2nd derivative, optimal
  smoothing window, detection width estimate, peak detection, and adding, moving,
  resizing, deleting and ticking peaks. All take an `MSData` and a
  `FindingSettings` and return values.
- Desktop: `finding_callback.finding_settings()` copies the Peak Finding widgets
  into `session.finding`; `finding.py`, `finding_dpg.py` and `rendercallback.py`
  call the core and only draw.
- `tests/core_driver.py` replays the scenarios on the core alone, with no
  DearPyGUI, and `test_core_reproduces_golden` compares it with the same golden
  files (stages `preprocess` and `peaks_found` so far). Extend `STAGES` and the
  driver in each following sub-phase.

For the next agent:

- On load, the desktop application clips to its integer sliders set to the data
  range, which drops the first and last points. The core driver reproduces this
  explicitly. The web application has to decide what it does on load (Phase 2).
- `get_smoothing_window()` is still read directly by the fit code; that goes away
  in 1c.

Behaviour changes:

- The baseline on or off state now follows the tick box
  (`settings.baseline_correction`). Before, ticking flipped a separate flag on the
  spectrum, which could in principle get out of step with the box.
- When the 2nd derivative cannot be computed, the curve is left unchanged; before,
  the plot series was set to an empty value.

#### 2026-12-02, Phase 1c: main fit as a generator

Done:

- `msmbg_core/fitting/quality.py`: quality metrics, `ConvergenceMonitor`,
  `R2FlatnessMonitor` and `laplace_covariance_analysis(spectrum)`, moved out of
  `modules/fitting/fitting_quality.py` (which re-exports them).
- `msmbg_core/fitting/mbg_fit.py`: `FitRun(session)` is iterated one
  `FitProgress` per iteration; set `run.stop_requested` to end it. `run.residual()`
  and `run.model_curve()` give the curves to display. Also
  `update_peak_integrals`, which the peak table used to do while drawing.
- Desktop: `MBGfit.fit_settings()` copies the Fitting widgets into `session.fit`;
  `MBG_fit` drives the generator, pumps the render loop, reads the Stop widget and
  draws.
- The core logs through the standard `logging` module (logger `msmbg_core`);
  `modules/utils.py` attaches a handler that writes to the message box.
- The core driver now replays the fit and the Laplace analysis and matches the
  golden files to 1e-12. Core comparisons use a tolerance 1,000 times tighter than
  the desktop ones.

For the next agent:

- DearPyGUI float widgets hold single precision. The core driver mimics this
  (`widget_float`), including for the smoothing slider, which stores log10 of the
  window. A user-added peak made this visible: without it the fit differed by 2e-6.
  The web application will send exact values, so its results will differ from the
  desktop at that level for the same nominal settings.
- `FitSettings.lorentzian` is applied to `spectrum.peak_model` when a fit starts.

Behaviour changes:

- Fit settings are copied when the fit starts. Ticking "Reduce width variance"
  during a fit no longer affects the fit in progress.
- When Stop is pressed, the state of the current iteration is drawn once more
  before the fit ends. The fitted values are the same as before.

#### 2026-12-02, Phase 1d: error analysis as tasks

Done:

- `msmbg_core/fitting/error_analysis.py`:
  - `RefitTask` (small, picklable) and `RefitContext` (the spectrum, shared by all
    refits of an analysis); `run_task(task, context, should_stop)` runs one refit.
  - `RefitAnalysis`: `make_tasks(start, end)`, `add_result`, `collect`, plus
    `preview_noise` and `progress_text`.
  - `ErrorAnalysisPlan.prepare(session)`, then `.bootstrap()`, `.restarts()` and
    `.store(...)`: the sequence that was in `run_advanced_statistical_analysis`.
- Desktop `fitting_quality.advanced_statistical_analysis(analysis, render_callback,
  workers)` keeps the process pool, batching, progress, time estimate and Stop. One
  pool now serves a whole analysis instead of one per batch, and each worker
  receives the context once, at start, instead of a copy of the spectrum per task.
- The core driver replays the error analysis in-process and matches the golden
  file. A run on the real process pool (48 + 8 refits) completed with errors of the
  same size as the serial run.

For the next agent:

- Each batch draws one noise preview from the random stream before its tasks are
  created. A driver that wants the same numbers must call `preview_noise()` once
  per batch, and use the same batch size (32 in the tests).
- A refit copies the peaks of the context spectrum and shares its data arrays. It
  must never write to those arrays.
- The Pyodide spike measured a pool; its `core/error_analysis.py` is a separate
  throwaway copy and is not this module.

Behaviour changes:

- Refits that finish at the same moment are recorded in the order they were
  submitted. Results are now reproduced bit for bit between runs; before, the last
  digit could vary.

#### 2026-12-02, Phase 1e: matching

Done:

- `msmbg_core/matching.py`:
  - `update_series_lines(session, k)` computes the lines of a series from
    `MatchingSettings.series[k]` and stores them in `session.mz_lines`.
  - `compute_matching(session) -> MatchingResult` sets `matched_with` on the peaks
    and returns the peak blocks, their labels, the lines, the quality metrics, the
    number of modes and the texts of the tab.
  - `refine_series(session, k)`, `integral_ratio_texts(session)`,
    `matched_peaks_report(spectrum)`, `calculate_quality_score`, `analyze_series`,
    `closed_geometric_mean_shares`.
- Desktop `modules/matching.py` copies the widgets into `session.matching`
  (`matching_settings()`) and draws the result. The matched peak shapes
  (`draw_biG_matched_peaks`) stay in the desktop and read `matched_with`.
- The `matched_with` reset is removed from `draw_base_projection`.
- The core driver replays the `matching` and `matching_refined` stages and matches
  the golden file, texts included.

For the next agent:

- `MatchingResult.texts` lists only the texts that the computation sets, keyed by
  `(name, series)`. A text that is not listed keeps its previous value, as in the
  desktop application. The React tab should decide whether to keep this (see the
  issues below) rather than copy it blindly.
- The quality texts are computed for every series that has lines, the integral
  ratios only for the displayed series (`nb_series`).
- `session.mz_lines` only holds the series whose lines were computed at least
  once. It is not cleared when another file is loaded.

Behaviour changes:

- "Series k is not unimodal" and "not enough points" are no longer printed to the
  terminal at each redraw. They are debug messages of the `msmbg_core.matching`
  logger.
- A "Compare with set" value outside 0 to 9 leaves the mass difference text
  unchanged. Before, it raised an error inside the callback.
- Showing or hiding the projection on the Fitting tab no longer clears the matches.

Issues found, not fixed:

- With fewer than 3 matched peaks the modes text reads "Warning! None modes
  detected".
- With 0 or 1 matched peak the score text keeps the value of the previous match.
- The integral ratio text of a series stays after its comparison box is unticked.

#### 2026-12-02, Phase 1f: session files (Phase 1 complete)

Done:

- `msmbg_core/session_file.py`:
  - `save_session(session, file)` and `session_bytes(session)` write a `.msmbg`
    file: a zip of `session.json` (format version 1, strict JSON) and
    `original_data.npy`. Saving the same session twice gives the same bytes.
  - `load_session(file, into=None)` reads it. Clipped data are rebuilt from two
    stored bounds, the baseline is recomputed.
  - `load_pickle_session(file, into=None)` reads a `.pkl` of an earlier version
    with an unpickler that only builds the session classes and NumPy arrays, and
    fills the settings from what the pickle holds.
  - `read_session(file, into=None)` accepts either format, told apart by content.
  - `UPGRADES` and `upgrade_document` carry a file of an older format version to
    the current one. A file of a newer version is refused with a clear message.
- Desktop: the Open and Save dialogs offer `.msmbg` first and `.pkl`. Opening a
  `.msmbg` also restores the fit options, the stopping criteria and the comparison
  settings, which a `.pkl` never held.
- The four `.pkl` sessions of the repository load, convert and reload. Peaks, fit
  summary, matching inputs and clipped data are identical after conversion. The
  `.msmbg` files are 4 to 6 times smaller (1.0 to 1.7 MB against 5.4 to 9.7 MB).
- Phase 1 exit conditions: the core driver reproduces all golden stages with
  imports of `dearpygui` and `modules` blocked; `msmbg_core` contains no `dpg.`
  call; the forbidden import test passes. The check without DearPyGUI was run in a
  separate environment holding only NumPy, SciPy, pandas, pybaselines and
  whittaker-eilers (0 differences at a relative tolerance of 1e-9), and also with
  an import blocker in the project environment.

For the next agent:

- `into=` replaces the content of an existing session and keeps its `MSData`
  object. The desktop needs this (modules keep references); the web worker can use
  the returned session instead.
- NaN and infinities are stored as the strings `"NaN"`, `"Infinity"` and
  `"-Infinity"`, so `session.json` can be parsed by JavaScript.
- A field added to a dataclass needs no format change: a missing field takes its
  default, an unknown field is ignored. Increase `VERSION` and add an `UPGRADES`
  entry only for a renamed or re-scaled field.
- `MSData` still keeps its copies of some settings (`baseline_window`,
  `matching_data`, ...) and both are stored. The desktop restores its widgets from
  the `MSData` copies, as before.
- `working_data.npy` is written only when two clipping bounds cannot rebuild the
  clipped data. No current code path produces such a session.

Behaviour changes:

- "Save processed data" writes `.msmbg` unless the file name ends in `.pkl`.
- A file that is not a session is refused with a message in the message box.
  Before, the callback raised an error.
- A converted session has a recomputed baseline. For `data2.pkl` it differs from
  the stored one by 8e-7 relative (the stored baseline probably comes from another
  version of the baseline library); for the three others by 1e-13 or less.

Issues found, not fixed:

- Each time the desktop application opens a saved session, of either format, it
  clips the data again to the whole m/z values of its sliders. About 20 points are
  lost at the right edge of `Data1.pkl` per open, and the Laplace errors change
  slightly (0.1 % on that file).
- `Sharp.pkl` holds plain numbers in `matched_with` (an early format). They are
  kept as they are and ignored by the matching, as before.

#### 2026-12-02, Phase 2: browser engine

Done:

- `web/scripts/build_engine.py` (`npm run build:engine`) puts the pinned Pyodide
  314.0.8 runtime, the wheels and `engine.zip` (`msmbg_core` and `msmbg_web`) in
  `web/public/`. Every download is checked against a pinned SHA-256. The result is
  38 MB on disk.
- `msmbg_web` (Python, no browser import except in `bridge.py`):
  - `Engine`: one session and the whole workflow as plain calls. Every call that
    changes the session returns `{revision, changed}`, where `changed` lists the
    resources to fetch again: `data`, `peaks`, `fit`, `matching`, `settings`.
  - `pool`: what a pool worker runs. It does not load pandas.
  - `bridge`: converts JavaScript arguments, returns JSON text or binary objects.
- `web/src/engine` (TypeScript): `EngineClient` (typed, one method per engine
  call), the session worker, the pool worker and `WorkerPool`.
  - Curves, files and tasks cross as typed arrays, transferred and not copied.
  - The fit runs in slices of about 100 ms and posts progress and the live model
    after each one; Stop is received between slices.
  - The error analysis runs on the pool: started on first use, context sent once
    to each worker, results recorded in task order, progress with a time estimate,
    Stop by terminating the workers.
- File import: CSV, `.xlsx` (openpyxl), `.xls` (xlrd), `.msmbg`, `.pkl`, with
  messages for the user when a file is not two numeric columns.
- Tests:
  - `tests/test_web_engine.py`: the facade replays the golden scenarios in
    ordinary Python, error analysis included, with tasks passed as bytes.
  - `web/tests/golden.test.mjs` (`npm run test:engine`): the core and the facade
    replay the four golden scenarios inside Pyodide under Node.
  - `web/tests/browser.test.mjs` (`npm run test:browser`): the Phase 2 exit test,
    in Chromium and in Firefox. It loads a CSV, finds peaks, fits, runs a reduced
    error analysis on a pool of 3 workers, matches two series, exports and reopens
    the session, and stops a fit and an analysis.
- `.github/workflows/ci.yml` runs all of the above; `deploy.yml` publishes
  `web/dist` to GitHub Pages. Neither has run yet when this note was written.

Measured on the development machine:

| | Chromium | Firefox |
| --- | --- | --- |
| Engine start (local server) | 5.8 to 6.3 s | 6.9 s |
| Error analysis of `synthetic_multi`, 24 + 4 refits, 3 workers, workers started | 10 to 15 s | 12 s |
| Stop of a running analysis | under 0.1 s | under 0.1 s |

Inside Pyodide, three golden scenarios agree with the native results to 1e-12
relative. `exemple1_region`, the one with baseline correction, differs by about
1e-7 relative in the baseline (same library versions: a floating-point difference
of the WebAssembly build), inside the 1e-6 tolerance.

For the next agent:

- The page `web/index.html` and `web/src/main.ts` are placeholders. They expose the
  client as `window.msmbg`; the browser test relies on it. Keep that handle (or
  change the test) when the user interface replaces them.
- Error analysis results are identical between runs only when refits run on one
  random stream (the Python and Node tests). On a real pool each worker has its
  own stream, so the browser test checks the size of the errors, not their value.
- Chromium can fail to download a wheel when several workers start together
  (`ERR_CACHE_WRITE_FAILURE`), and Pyodide then goes on without the package.
  `boot.ts` collects these failures and asks again, up to 4 times.
- Playwright cannot drive a stock Firefox: it needs its own build.
- `tests/compare.py`: `MSMBG_GOLDEN_STRICT=0` compares the core with the
  cross-platform tolerance (1e-6) instead of 1e-9. Continuous integration sets it.
- Not done from the Phase 2 list: decimation of the live curve beyond what the
  core already does (the model on half the points), and a setting for the pool
  size in a user interface (the client takes `workers`).
- Not measured: memory of a pool of 8 in a browser, and load time over a real
  network.

Changes outside the web folder:

- `msmbg_core.data_structures` no longer imports pandas (pool workers start
  without it). `initialise_dataframe` accepts the same tables as before.
- `openpyxl` is now a dependency of the desktop application. It was missing:
  opening an `.xlsx` file could not work without it.
- The WebAssembly wheel of `whittaker-eilers` moved to `web/vendor/`.

#### 2026-12-03, Phases 3 and 4: frontend and tabs

Done:

- `web/src/`: React 19, TypeScript, Vite, a Zustand store (`state/store.ts`) and
  uPlot. `App.tsx` is the shell: loading screen, the four tabs, header with the
  dataset name, job bar with Stop, message panel, error banner.
- `plot/SpectrumPlot.tsx`: one uPlot wrapper for the three plots. Lines are typed
  arrays straight from the engine. Overlays are drawn in data coordinates on the
  canvas: vertical and horizontal lines, bands (matching blocks, peak width
  markers), shapes (fitted peaks with shading, the live model), labels. Lines
  that can be dragged are DOM elements over the plot. Drag selects an x range,
  the wheel zooms around the cursor, shift and wheel pans, double-click resets.
- `tabs/`: Home (open data with sheet picker, open and save session), Peak
  Finding, Fitting and deconvolution, Matching. Labels, defaults, ranges and
  tooltip texts come from the `*_dpg.py` files.
- `msmbg_core/report.py`: what the fit table shows beyond the peak parameters
  (flags, residual metrics, error analysis status, start of a peak, shares, the
  curve of each peak). `peak_flags` and `residual_metrics` moved there from
  `modules/fitting/dpg_callbacks.py`, which now imports them. The engine exposes
  them as `fit_view` and `peak_shapes`.
- The state flows one way: an engine call returns the resources that changed and
  a revision; `applyChange` reloads the state, and the peaks and matching view
  when they changed; `useCurves` reloads curves when their resources changed.
  Setting changes that arrive faster than the engine applies them (a slider being
  dragged) are merged into the next call (`merged`), never dropped.

For the next agent:

- **The page loads the engine from `web/public/engine/engine.zip`.** After a
  change in `msmbg_core` or `msmbg_web`, run `npm run build:engine`, or the page
  runs the old code. This cost an afternoon ("no such engine method").
- `window.msmbg` is the engine client: the browser tests use it. Changes made
  through it are not seen by the store until the next call made by the page.
- A JavaScript `null` argument reaches Python as `pyodide.ffi.jsnull`, not
  `None`: `msmbg_web.bridge.to_python` converts it.
- `Math.pow(10, slider)` is not the same number in every JavaScript engine and in
  Python (a few units in the last place), and the smoother amplifies it: 3e-8 on
  the detected peaks of `ExempleData1.csv`, 3e-6 after the fit. The tests that go
  through the widgets compare with 2e-5 (`UI_RTOL` in `web/tests/ui.test.mjs`).
- Tick boxes and sliders show their new value at once and the engine follows.
  Number fields commit on Enter or when left, as the desktop inputs do.
- No linter is set up (item 1 of Phase 3): `tsc` in strict mode, run by
  `npm run build`, is the only static check.

#### 2026-12-03, Phase 5: parity and end-to-end tests

Done:

- `web/tests/ui.test.mjs` (`npm run test:ui`), in Chromium and Firefox:
  1. The README workflow on `ExempleData1.csv` done with the widgets: open the
     file, clip, baseline, smoothing, detection, a user peak, fit, the three
     matching settings, two series, comparison, refine, save the session, reload
     the page, open the saved file. Peaks, fit table and matching texts are
     compared with `tests/golden/exemple1_region.json`. One setting does not go
     through a widget: the cap of 40 iterations of that scenario, below the
     minimum of the field (50, as in the desktop application).
  2. The same on the synthetic spectrum (`synthetic_multi`), then the error
     analysis started with its button and stopped with the Stop button.
  3. A 450,000-point spectrum (`ExempleData2.csv`): drawn, zoomed with the wheel,
     a user peak dragged before and after zooming. This test found a zoom bug
     (the wheel over a line that can be dragged zoomed around the wrong point).
- Continuous integration runs the three web suites in Chromium.
- An independent read of the desktop and web sources, control by control, gave
  the parity list below.

Measured (16-thread desktop, local server):

| | Chromium | Firefox |
| --- | --- | --- |
| Engine start | about 6 s | about 7 s |
| 450,000 points: open and draw | 2.3 s | 2.3 s |
| 450,000 points: one zoom step | within two frames | within two frames |
| 450,000 points: baseline on, then window change | 2.9 s, 0.85 s | 3.0 s, 0.9 s |
| 450,000 points: smoothing change with the smoothed curve | 0.3 s | 0.4 s |
| Complete error analysis of `synthetic_multi` (512 + 16), 8 workers | 20 to 30 s | not measured |

Defects of the browser engine found by these tests, and fixed:

- **Workers starting together.** Several workers downloading the same files at
  once make browsers fail: Chromium cut `pyodide.asm.wasm` while it compiled
  (Pyodide then never starts and reports nothing) and failed to write SciPy to
  its cache; Firefox ran out of memory loading SciPy in 8 workers. Seen after a
  page reload, and with the cache headers GitHub Pages sends. Now: workers load
  Python one after the other (Web Locks, `boot.ts`); the analysis starts with
  the first worker ready and the others join (`pool.ts`); a worker that cannot
  start is left out with a message; a pool worker that has not started after
  120 s is given up.
- The analysis started from the page, without a number of refits, failed (the
  `null` argument above).
- Data the smoother refuses (repeated m/z values, as in `ExempleData2.csv`) gave
  a Python traceback: the bridge now answers with a sentence.

Parity with the desktop application. Carried over after the comparison: the
width estimate also sets the minimal distance; a new user peak appears at the
centre of the view; the residual is shown by default and during the fit; good
peaks are green in the table and on the plots; "Detected N peaks" and the
converged and rejected counts of the analysis are reported; an empty session is
refused; the sheet name is part of the dataset name; "Hide lines" keeps the peak
labels.

Differences that remain, for the maintainer:

- Plots zoom and pan along x only; y follows the data shown. No box zoom.
  "Zoom to peak" sets x only.
- A user peak moves when its line is dropped, not while it is dragged. Its x0 can
  also be typed.
- Sliders have no typed entry (ctrl and click in the desktop application), apart
  from the fields that already are number inputs.
- The messages are in a panel folded at the bottom (the last one always shows);
  the desktop box is always open. After a fit, the complete final text is there,
  the short one is next to the button.
- No preview of the resampled noise during the error analysis.
- "Use Lorentzian Peak Model" takes effect at the next fit, not on the peaks
  already drawn.
- "Show matched peaks" stays on when a setting changes (the desktop application
  switches it off at each redraw). The 2nd derivative can be shown without the
  smoothed data. The baseline is drawn only when the correction is on.
- Colours: light theme, data in blue, width markers in amber.
- Tooltips are browser tooltips: they appear after the browser delay.
- The number of detected peaks in the message is the number kept in the table.
  The desktop message counts the candidates before filtering.

Not done:

- Safari. Nothing was run on it; Web Locks and module workers need Safari 15.4.
- Memory was not measured. The pool is capped at 8 workers and falls back to
  fewer when workers cannot start.
- Maintainer sign-off (item 4). The desktop application is untouched in its
  behaviour and has not been launched on a screen during this work: the tests
  drive it without a viewport.

Behaviour of the desktop application found on the way, carried over as is and
**not fixed**, for the maintainer:

- The first row of a data file is always taken as its header: a file without a
  header loses its first point (`pd.read_csv` default).
- `ExempleData2.csv` cannot be smoothed (833 repeated m/z values): the desktop
  application raises in the smoother, the web application says why.
- The smoothing result is sensitive to the last digits of the window (see the
  Phase 3 note): results are reproducible to about 1e-6 across platforms, not
  better.

#### 2026-12-03, Phase 6: static deployment

Done:

- `.github/workflows/deploy.yml`: on a push to `main` that touches the web
  application or the core (or by hand), builds the engine and the site, runs the
  three web suites, and publishes `web/dist` to GitHub Pages.
- The site uses relative links only (`base: "./"`). Checked by serving
  `web/dist` under a `/MsMBG-Fit/` prefix with the cache headers of GitHub Pages
  and running a fit and a pooled analysis there.
- README: what the web version is, that data stay in the browser, browsers,
  first download, duration of the error analysis by number of workers, how to
  build, test and publish.

To publish, the maintainer has to: merge to `main`, and set Settings, Pages,
Source to "GitHub Actions" once.

Not done:

- Long-lived caching and versioned file names (item 2). GitHub Pages sets its
  own cache headers (10 minutes, then a revalidation that downloads nothing when
  the file is unchanged), so versioned names would bring nothing there. The
  engine archive is already requested with its hash. On another host, serve
  `pyodide/` with a long `max-age`: its content changes only with the Pyodide
  version in `web/scripts/build_engine.py`.
- Service worker for offline use (optional in the plan).


#### 2026-12-03, speed of the fit (after Phase 6)

Measured on ExempleData1, clipped region (41,186 points, 9 peaks, 158 iterations).
All changes keep the results identical to the last bit (same operations on each
value); the golden files were not re-recorded.

| | native | Pyodide (Node) |
|---|---|---|
| before | 4.4 s | not measured |
| one exponential per point, windows by bisection | 2.2 s | 3.8 s |
| model evaluated once per refinement step, live display from the metrics | 1.65 s | 2.8 s |

- `multi_bi_gaussian` / `multi_bi_Lorentzian`: all peaks in one table, one branch
  computed per point (`msmbg_core/math.py`). Above `_TABLE_LIMIT` values the peaks
  are evaluated one at a time.
- `refine_iteration`: windows are slices found by bisection when the m/z values are
  increasing (`increasing`, checked once per fit by the callers), masks otherwise;
  the model is evaluated once over the range of the windows.
- `FitRun.model_on_data()`: while the fit is suspended at an iteration, the model
  computed for the metrics of that iteration. `fit_live` uses it, so the live model
  is now drawn on the data points (it was on half as many).
- Removed `quality_history` in the fit loop: never read, and it kept one array of
  the length of the spectrum per iteration (3.6 MB per iteration on a 450,000-point
  spectrum).
- **Not bit-identical (asked by the maintainer):** on increasing x a bi-Gaussian
  peak is computed within `TAIL_SIGMAS` = 8.5 sigmas of its centre only
  (`msmbg_core/math.py`); beyond, it is below 2e-16 of its height. Same fit: 1.16 s
  native, 1.8 s in Pyodide. The whole ExempleData1 (252,306 points, 8 peaks, 40
  iterations): 3.4 s to 1.65 s native. Largest change of a fitted parameter on the
  clipped region: 1.5e-12 relative; the golden files pass unchanged, strict
  tolerance included. The Lorentzian model has long tails and is computed everywhere.
- What is left is mostly the exponentials themselves (about 45 % in Pyodide) and
  one-off costs (three SVD of the Laplace Jacobian, 0.15 s each in Pyodide).
  Further gains change the numbers slightly (leaving out peaks further than some
  number of sigmas) or need compiled code; neither is done.
