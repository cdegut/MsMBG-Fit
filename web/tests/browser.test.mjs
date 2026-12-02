// The Phase 2 exit test: the whole workflow driven in a real browser through the
// typed client (window.msmbg), with real Web Workers and a real pool.
//
//   npm run build && node --test tests/browser.test.mjs
//   BROWSER=firefox ... to use Firefox (default: chromium); BROWSER_PATH for another binary
//
// Deterministic stages are compared with the golden files. The error analysis is
// not: refits draw random numbers in their own workers, so only the size of the
// errors is checked.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { chromium, firefox } from "playwright-core";
import { preview } from "vite";
import { REPO, WEB } from "./boot_node.mjs";

const RTOL = Number(process.env.MSMBG_GOLDEN_RTOL ?? 1e-6);
const ATOL = 1e-9;
const browserName = process.env.BROWSER ?? "chromium";
// Chromium: the system browser unless BROWSER_PATH says otherwise. Firefox: the
// build Playwright installs (`npx playwright-core install firefox`), since it
// cannot drive a stock Firefox.
const executablePath =
  process.env.BROWSER_PATH ?? (browserName === "chromium" && existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined);

const SCENARIOS = JSON.parse(
  execFileSync("python3", ["-c", "import json, scenarios; print(json.dumps(scenarios.SCENARIOS))"], {
    cwd: path.join(REPO, "tests"),
    encoding: "utf8",
  }),
);
const golden = (name) =>
  JSON.parse(readFileSync(path.join(REPO, "tests", "golden", `${name}.json`), "utf8").replace(/\bNaN\b/g, '"NaN"'), (_k, v) =>
    v === "NaN" ? NaN : v,
  );

/** Port of tests/compare.py: human-readable differences between two JSON values. */
function differences(actual, expected, where = "", out = []) {
  if (typeof expected === "number" && typeof actual === "number") {
    const same =
      (Number.isNaN(expected) && Number.isNaN(actual)) ||
      Math.abs(actual - expected) <= Math.max(RTOL * Math.max(Math.abs(actual), Math.abs(expected)), ATOL);
    if (!same) out.push(`${where}: ${actual} != ${expected}`);
  } else if (Array.isArray(expected) && Array.isArray(actual)) {
    if (expected.length !== actual.length) out.push(`${where}: length ${actual.length} != ${expected.length}`);
    else expected.forEach((value, i) => differences(actual[i], value, `${where}[${i}]`, out));
  } else if (expected && actual && typeof expected === "object" && typeof actual === "object") {
    for (const key of new Set([...Object.keys(expected), ...Object.keys(actual)])) {
      if (!(key in actual)) out.push(`${where}.${key}: missing`);
      else if (!(key in expected)) out.push(`${where}.${key}: not in the golden file`);
      else differences(actual[key], expected[key], `${where}.${key}`, out);
    }
  } else if (actual !== expected) out.push(`${where}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`);
  return out;
}

let server, browser, page;

before(async () => {
  assert.ok(existsSync(path.join(WEB, "dist", "index.html")), "run `npm run build` first");
  server = await preview({ root: WEB, preview: { port: 0, host: "127.0.0.1", strictPort: false }, logLevel: "silent" });
  browser = await { chromium, firefox }[browserName].launch({ executablePath, headless: true });
  page = await browser.newPage();
  page.on("pageerror", (error) => console.error("page error:", error.message));
  await page.goto(server.resolvedUrls.local[0]);
  const ready = await page.evaluate(() => window.msmbg.ready);
  console.log(`engine ready in ${browserName}: ${ready.bootMs} ms, Pyodide ${ready.pyodide}`);
});

after(async () => {
  await browser?.close();
  await server?.close();
});

/** Replays a scenario in the page (as tests/web_driver.py does in Python). */
async function runScenario(name, analysisWorkers) {
  const scenario = SCENARIOS[name];
  const file = [...readFileSync(path.join(REPO, scenario.file))];
  return page.evaluate(
    async ({ scenario, file, analysisWorkers }) => {
      const engine = window.msmbg;
      const out = {};
      // What a single precision widget of the desktop application holds
      const widget = Math.fround;
      const peaks = async () =>
        Object.fromEntries((await engine.peaks()).map(({ id, ...peak }) => [String(id), peak]));

      await engine.seed(scenario.seed);
      await engine.loadTable(new Uint8Array(file).buffer, scenario.file);
      const { x } = await engine.curves(["x"]);
      // The desktop application first clips to the whole m/z of its sliders
      await engine.setFinding({ clip_left: Math.trunc(x[0]), clip_right: Math.trunc(x[x.length - 1]) });
      if (scenario.clip) await engine.setFinding({ clip_left: scenario.clip[0], clip_right: scenario.clip[1] });
      const detection = scenario.detection;
      await engine.setFinding({
        baseline_window: scenario.baseline.window,
        baseline_correction: scenario.baseline.on,
        smoothing_window: 10 ** widget(Math.log10(scenario.smoothing)),
        detection_threshold: detection.threshold,
        detection_threshold_x100: detection.x100,
        detection_width: detection.width,
        detection_distance: detection.distance,
        use_2nd_derivative: detection.use_2nd_derivative,
      });
      await engine.detectPeaks();
      for (const userPeak of scenario.user_peaks) {
        const { peak } = await engine.addUserPeak(0);
        await engine.movePeak(peak, userPeak.x0);
        await engine.setPeakWidth(peak, userPeak.width);
      }
      out.peaks_found = await peaks();

      const fit = scenario.fit;
      await engine.setFit({
        max_iterations: fit.iterations,
        theta_threshold: widget(fit.theta_threshold),
        r2_threshold: widget(fit.r2),
        r2_flat_percent: widget(fit.r2_flat),
        use_filtered: fit.use_filtered,
        use_gaussian: fit.use_gaussian,
        use_reduced: fit.use_reduced,
        accept_only_improving: fit.accept_only_improving,
        lorentzian: fit.lorentzian,
      });
      const fitResult = await engine.runFit(50);
      const state = await engine.state();
      const { time_taken: _, ...summary } = state.fit_summary;
      out.fit = { summary, peaks: await peaks() };
      out.fitResult = { succeeded: fitResult.succeeded, changed: fitResult.changed, stopText: state.fit_stop_text };
      const curves = await engine.curves(["x", "corrected", "model", "residual"]);
      out.curveLengths = Object.fromEntries(Object.entries(curves).map(([key, values]) => [key, values.length]));
      out.curveKind = curves.model.constructor.name;

      if (scenario.error_analysis) {
        const progress = [];
        const started = performance.now();
        const change = await engine.runErrorAnalysis({
          bootstrap: scenario.error_analysis.bootstrap,
          restarts: scenario.error_analysis.restarts,
          workers: analysisWorkers,
          onProgress: (p) => progress.push(p),
        });
        out.error_analysis = { peaks: await peaks(), change, ms: Math.round(performance.now() - started) };
        out.analysisProgress = { reports: progress.length, last: progress[progress.length - 1] };
      }

      const match = scenario.matching;
      if (match) {
        await engine.setMatching({ nb_series: match.nb_series });
        await engine.setMatching({
          block_width: match.block_width,
          refinement_width: match.refinement_width,
          hide_bad_peaks: match.hide_bad_peaks,
        });
        for (const [k, series] of match.series.entries()) {
          await engine.setSeries(k, { molecular_weight: series.mw, charges: series.charges, nb_peaks: series.nb_peaks });
        }
        for (const k of match.compare) await engine.setSeries(k, { compare: true });
        const snapshot = async () => {
          const view = await engine.matching();
          const series = (await engine.state()).settings.matching.series;
          const names = ["series_quality_score", "series_quality_rmsd", "series_quality_modes", "series_quality_width", "MW_diff", "Integral_ratio"];
          return {
            series: Object.fromEntries(
              Object.entries(view.mz_lines).map(([k, lines]) => [
                k,
                {
                  molecular_weight: series[Number(k)].molecular_weight,
                  mz_lines: lines,
                  texts: Object.fromEntries(names.map((name) => [name, view.texts[k]?.[name] ?? ""])),
                },
              ]),
            ),
            matched_with: Object.fromEntries(
              (await engine.peaks()).filter((p) => p.matched_with.length).map((p) => [String(p.id), p.matched_with]),
            ),
            blocks: view.blocks.length,
          };
        };
        out.matching = await snapshot();
        for (const k of match.refine) await engine.refineSeries(k);
        out.matching_refined = await snapshot();
      }

      // Export the session, open it again, and check that nothing moved
      const saved = await engine.saveSession();
      out.sessionBytes = saved.length;
      out.sessionMagic = String.fromCharCode(saved[0], saved[1]);
      const before = { peaks: await engine.peaks(), settings: (await engine.state()).settings };
      await engine.loadSession(saved.buffer, "session.msmbg");
      const reloaded = { peaks: await engine.peaks(), settings: (await engine.state()).settings };
      out.sessionRoundTrip = JSON.stringify(before.settings) === JSON.stringify(reloaded.settings) && before.peaks.length === reloaded.peaks.length;
      return out;
    },
    { scenario, file, analysisWorkers },
  );
}

function assertGolden(actual, expected, where) {
  const found = differences(actual, expected, where);
  assert.deepEqual(found.slice(0, 20), [], `${found.length} differences`);
}

test("fit, matching and session export match the golden file (exemple1_region)", async () => {
  const expected = golden("exemple1_region");
  const actual = await runScenario("exemple1_region");
  assertGolden(actual.peaks_found, expected.peaks_found, "peaks_found");
  assertGolden(actual.fit.summary, (({ time_taken, ...rest }) => rest)(expected.fit.summary), "fit.summary");
  assertGolden(actual.fit.peaks, expected.fit.peaks, "fit.peaks");
  assert.equal(actual.fitResult.succeeded, true);
  assert.deepEqual(actual.fitResult.changed, ["peaks", "fit", "matching"]);
  assert.equal(actual.curveKind, "Float64Array");
  assert.equal(actual.curveLengths.model, actual.curveLengths.x);
  for (const stage of ["matching", "matching_refined"]) {
    const { blocks, ...snapshot } = actual[stage];
    const { matching_data: _, ...wanted } = expected[stage];
    assertGolden(snapshot, wanted, stage);
    assert.ok(blocks > 0);
  }
  assert.equal(actual.sessionMagic, "PK");
  assert.equal(actual.sessionRoundTrip, true);
});

test("error analysis on the worker pool (synthetic_multi)", async () => {
  const expected = golden("synthetic_multi");
  const scenario = SCENARIOS.synthetic_multi;
  const actual = await runScenario("synthetic_multi", 3);
  assertGolden(actual.fit.peaks, expected.fit.peaks, "fit.peaks");
  assert.deepEqual(actual.error_analysis.change.changed, ["peaks", "matching"]);
  const last = actual.analysisProgress.last;
  assert.equal(last.phase, "restarts");
  assert.equal(last.done, scenario.error_analysis.restarts);
  assert.ok(actual.analysisProgress.reports >= scenario.error_analysis.bootstrap);
  console.log(`error analysis: ${actual.error_analysis.ms} ms on 3 workers, ${actual.analysisProgress.reports} progress reports`);

  // Refits draw their random numbers in the pool workers: the errors are of the
  // size of those of the golden file, not equal to them
  let compared = 0;
  for (const [id, peak] of Object.entries(actual.error_analysis.peaks)) {
    const wanted = expected.error_analysis.peaks[id];
    for (const key of ["se_integral_bootstrap", "se_x0_bootstrap", "se_integral"]) {
      if (!(wanted[key] > 0)) continue;
      const ratio = peak[key] / wanted[key];
      assert.ok(ratio > 1 / 3 && ratio < 3, `peak ${id} ${key}: ${peak[key]} against ${wanted[key]}`);
      compared += 1;
    }
    // What the analysis does not touch is unchanged
    assert.equal(peak.integral, actual.fit.peaks[id].integral);
  }
  assert.ok(compared > 0);
});

test("a running fit and a running analysis can be stopped", async () => {
  const outcome = await page.evaluate(async () => {
    const engine = window.msmbg;
    await engine.setFit({ max_iterations: 100000, theta_threshold: 0, r2_threshold: 2, r2_flat_percent: 0 });
    let reports = 0;
    const running = engine.runFit(30);
    await new Promise((resolve) => setTimeout(resolve, 400));
    await engine.stopFit();
    const fit = await running;
    const state = await engine.state();
    const analysis = engine.runErrorAnalysis({ bootstrap: 64, restarts: 0, workers: 2, onProgress: () => (reports += 1) });
    while (reports < 3) await new Promise((resolve) => setTimeout(resolve, 50));
    const stopAt = performance.now();
    engine.stopAnalysis();
    const result = await analysis;
    const stopMs = performance.now() - stopAt;
    // The engine is usable again, and a refused request carries its message
    let refusal = "";
    await engine.deletePeak(98765).catch((error) => (refusal = `${error.name}: ${error.message}`));
    return { stopReason: state.fit_summary.stop_reason, iterations: fit.progress.iteration, result, stopMs, refusal, running: (await engine.state()).analysis_running };
  });
  assert.equal(outcome.stopReason, "user");
  assert.ok(outcome.iterations > 0 && outcome.iterations < 100000);
  assert.equal(outcome.result, null);
  assert.ok(outcome.stopMs < 2000, `stop took ${outcome.stopMs} ms`);
  assert.equal(outcome.refusal, "EngineError: Peak 98765 does not exist");
  assert.equal(outcome.running, false);
});
