// End-to-end tests of the user interface: the README workflow done with the
// widgets of the page (file inputs, sliders, fields, buttons) in a real browser,
// and the result compared with the golden files.
//
//   npm run build && node --test tests/ui.test.mjs
//   BROWSER=firefox ... to use Firefox (default: chromium)
//
// window.msmbg (the engine client) is used to read the results with all their
// digits, to seed the random generator as the golden runs do, and for the one
// setting the widgets cannot hold (see `iterations` below).
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { REPO } from "./boot_node.mjs";
import { RTOL, SCENARIOS, browserName, differences, golden, openPage } from "./browser_common.mjs";

// The page computes the smoothing window as 10 ** slider, which is not the same
// number in every JavaScript engine and in Python (a few units in the last
// place). The smoother amplifies this: about 3e-8 on the detected peaks, 3e-6
// after a fit. Hence a wider tolerance than for the tests that give the engine
// its numbers.
const UI_RTOL = Math.max(RTOL, 2e-5);

let server, browser, page, downloads;

before(async () => {
  downloads = mkdtempSync(path.join(tmpdir(), "msmbg-ui-"));
  ({ server, browser, page } = await openPage({ viewport: { width: 1500, height: 1000 }, acceptDownloads: true }));
  await page.getByText("Open data file").waitFor({ timeout: 120000 });
  console.log(`interface ready in ${browserName}`);
});

after(async () => {
  await browser?.close();
  await server?.close();
  if (downloads) rmSync(downloads, { recursive: true, force: true });
});

function assertGolden(actual, expected, where) {
  const found = differences(actual, expected, where, [], UI_RTOL);
  assert.deepEqual(found.slice(0, 20), [], `${found.length} differences`);
}

const tab = (name) => page.getByRole("tab", { name }).click();
const byId = (id) => page.getByTestId(id);

/** Type a value in a number field and validate it. */
async function type(field, value) {
  await field.fill(String(value));
  await field.press("Enter");
}

/** Wait until the engine holds these settings (`group`: finding, fit or matching). */
async function settled(group, expected) {
  await page.waitForFunction(
    async ({ group, expected }) => {
      const settings = (await window.msmbg.state()).settings[group];
      return Object.entries(expected).every(([key, value]) => (typeof value === "number" ? Math.abs(settings[key] - value) <= 1e-9 * Math.abs(value) : settings[key] === value));
    },
    { group, expected },
    { polling: 100, timeout: 60000 },
  );
}

const enginePeaks = () =>
  page.evaluate(async () => Object.fromEntries((await window.msmbg.peaks()).map(({ id, ...peak }) => [String(id), peak])));

/** The peak table as shown: one array of cell texts per row. */
const tableRows = () =>
  byId("peak-table")
    .locator("tbody tr")
    .evaluateAll((rows) => rows.map((row) => [...row.cells].map((cell) => cell.textContent.trim())));

/** A cell shows `value` with `digits` decimals (one unit of the last digit allowed, see UI_RTOL). */
function shows(text, value, digits, what) {
  assert.match(text, new RegExp(`^-?\\d+${digits ? `\\.\\d{${digits}}` : ""}( |$)`), `${what}: ${text}`);
  assert.ok(Math.abs(parseFloat(text) - value) <= 10 ** -digits, `${what}: ${text} for ${value}`);
}

/** Open a data file and set the Peak Finding tab as the scenario says. */
async function findPeaks(scenario, expected) {
  await page.evaluate((seed) => window.msmbg.seed(seed), scenario.seed);
  await tab("Home");
  await byId("data-file").setInputFiles(path.join(REPO, scenario.file));
  await page.getByText("Data Clipping:").waitFor({ timeout: 60000 });
  assert.equal(await page.getByRole("tab", { name: "Peak Finding" }).getAttribute("aria-selected"), "true");

  const { clip, baseline, detection } = scenario;
  const wanted = {
    baseline_window: baseline.window,
    baseline_correction: baseline.on,
    // The desktop slider holds log10 of the window, in single precision
    smoothing_window: 10 ** Math.fround(Math.log10(scenario.smoothing)),
    detection_threshold: detection.threshold,
    detection_threshold_x100: detection.x100,
    detection_width: detection.width,
    detection_distance: detection.distance,
    use_2nd_derivative: detection.use_2nd_derivative,
  };
  if (clip) {
    await byId("clip-left").fill(String(clip[0]));
    await byId("clip-right").fill(String(clip[1]));
    Object.assign(wanted, { clip_left: clip[0], clip_right: clip[1] });
  }
  await byId("baseline-window").fill(String(baseline.window));
  await page.getByLabel("Correct baseline").setChecked(baseline.on);
  await byId("smoothing").fill(String(Math.fround(Math.log10(scenario.smoothing))));
  await byId("threshold").fill(String(detection.threshold));
  await page.getByLabel("x100").setChecked(detection.x100);
  await byId("detection-width").fill(String(detection.width));
  await byId("detection-distance").fill(String(detection.distance));
  await page.getByLabel("Use 2nd order derivative").setChecked(detection.use_2nd_derivative);
  await settled("finding", wanted);

  await page.getByRole("button", { name: "Find Peaks" }).click();
  const detected = Object.values(expected.peaks_found).filter((peak) => !peak.user_added).length;
  await assert.doesNotReject(byId("found-peaks").locator("tbody tr").nth(detected - 1).waitFor());
  assert.equal(await byId("found-peaks").locator("tbody tr").count(), detected);

  for (const [i, userPeak] of scenario.user_peaks.entries()) {
    await page.getByRole("button", { name: "Add Peak" }).click();
    const row = byId("user-peaks").locator("tbody tr").nth(i);
    await row.waitFor();
    await type(row.locator("input[type=number]").nth(0), userPeak.x0);
    await type(row.locator("input[type=number]").nth(1), userPeak.width);
  }
  await page.waitForFunction(
    async (wanted) => {
      const user = (await window.msmbg.peaks()).filter((peak) => peak.user_added);
      return user.length === wanted.length && wanted.every((peak, i) => user[i].x0_init === peak.x0 && user[i].width === peak.width);
    },
    scenario.user_peaks,
    { polling: 100 },
  );
  assertGolden(await enginePeaks(), expected.peaks_found, "peaks_found");
}

/** Set the Fitting tab as the scenario says, run the fit, and check what is shown. */
async function fit(scenario, expected) {
  const settings = scenario.fit;
  await tab("Fitting and deconvolution");
  await page.locator("details.criteria > summary").click();
  await type(byId("theta-threshold"), settings.theta_threshold);
  await type(byId("r2-threshold"), settings.r2);
  await type(byId("r2-flat"), settings.r2_flat);
  if (settings.iterations >= 50) await type(byId("max-iterations"), settings.iterations);
  // As in the desktop application the field starts at 50: a lower cap, which
  // keeps the golden run of a real spectrum short, is given to the engine
  else await page.evaluate((iterations) => window.msmbg.setFit({ max_iterations: iterations }), settings.iterations);
  await page.getByRole("button", { name: "Fit options..." }).click();
  await page.getByLabel("Use Symmetric Gaussian").setChecked(settings.use_gaussian);
  await page.getByLabel("Use Lorentzian Peak Model").setChecked(settings.lorentzian);
  await page.getByLabel("Fit on filtered data").setChecked(settings.use_filtered);
  await page.getByLabel("Reduce width variance").setChecked(settings.use_reduced);
  await page.getByLabel("Accept only improving steps").setChecked(settings.accept_only_improving);
  await settled("fit", {
    max_iterations: settings.iterations,
    theta_threshold: settings.theta_threshold,
    r2_threshold: settings.r2,
    r2_flat_percent: settings.r2_flat,
    use_gaussian: settings.use_gaussian,
    lorentzian: settings.lorentzian,
    use_filtered: settings.use_filtered,
    use_reduced: settings.use_reduced,
    accept_only_improving: settings.accept_only_improving,
  });

  await byId("start-fit").click();
  await byId("stop").waitFor(); // the job bar, with its Stop button
  await byId("fit-status").waitFor({ timeout: 600000 });

  const peaks = await enginePeaks();
  assertGolden(peaks, expected.fit.peaks, "fit.peaks");
  const summary = await page.evaluate(async () => (await window.msmbg.state()).fit_summary);
  assert.equal(summary.stop_reason, expected.fit.summary.stop_reason);
  assert.equal(summary.iterations_done, expected.fit.summary.iterations_done);

  // The table shows the fitted peaks of the golden file, by increasing apex
  const fitted = Object.entries(expected.fit.peaks)
    .filter(([, peak]) => peak.fitted)
    .sort(([, a], [, b]) => a.x0_refined - b.x0_refined);
  await byId("peak-table").locator("tbody tr").nth(fitted.length - 1).waitFor();
  const rows = await tableRows();
  assert.equal(rows.length, fitted.length);
  for (const [i, [id, peak]] of fitted.entries()) {
    const [, , name, apex, , sigmaL, sigmaR, integral, , relativeError] = rows[i];
    assert.equal(name, `Peak ${id}`);
    shows(apex, peak.x0_refined, 2, `apex of peak ${id}`);
    shows(sigmaL, peak.sigma_L, 2, `sigma L of peak ${id}`);
    shows(sigmaR, peak.sigma_R, 2, `sigma R of peak ${id}`);
    shows(integral, peak.integral, 0, `integral of peak ${id}`);
    shows(relativeError, peak.fit_quality.relative_error, 4, `relative error of peak ${id}`);
  }
  assert.match(await byId("fit-summary").textContent(), new RegExp(`R² ${expected.fit.summary.r_squared.toFixed(4)}`));
  assert.match(await byId("analysis-status").textContent(), /Laplace only/);
  return rows;
}

test("README workflow on a real spectrum, with the widgets (exemple1_region)", async () => {
  const scenario = SCENARIOS.exemple1_region;
  const expected = golden("exemple1_region");
  await findPeaks(scenario, expected);
  const rows = await fit(scenario, expected);

  // Matching
  const match = scenario.matching;
  await tab("Matching");
  await type(byId("nb-series"), match.nb_series);
  await type(byId("block-width"), match.block_width);
  // The arrows apply at once, without Enter (Firefox reports them as typed text)
  await byId("block-width").press("ArrowUp");
  await settled("matching", { block_width: match.block_width + 1 });
  await byId("block-width").press("ArrowDown");
  await settled("matching", { block_width: match.block_width });
  await type(byId("refinement-width"), match.refinement_width);
  await page.getByLabel("Hide bad peaks").setChecked(match.hide_bad_peaks);
  for (const [k, series] of match.series.entries()) {
    const fields = byId(`series-${k}`).locator("input[type=number]");
    await type(fields.nth(0), series.mw);
    await type(fields.nth(1), series.charges);
    await type(fields.nth(2), series.nb_peaks);
  }
  for (const k of match.compare) await byId(`series-${k}`).getByLabel("Use for comparison").setChecked(true);
  assert.equal(await page.locator(".series-card").count(), match.nb_series);

  const shown = async (stage) => {
    for (const [k, series] of Object.entries(expected[stage].series)) {
      const card = byId(`series-${k}`);
      for (const text of Object.values(series.texts)) {
        if (text) await card.getByText(text, { exact: true }).waitFor({ timeout: 20000 });
      }
    }
    const view = await page.evaluate(() => window.msmbg.matching());
    for (const [k, series] of Object.entries(expected[stage].series)) assertGolden(view.mz_lines[k], series.mz_lines, `${stage}.mz_lines[${k}]`);
  };
  await shown("matching");
  for (const k of match.refine) await byId(`series-${k}`).getByRole("button", { name: "Refine" }).click();
  await shown("matching_refined");
  const refined = expected.matching_refined.series[String(match.refine[0])].molecular_weight;
  assert.equal(await byId(`series-${match.refine[0]}`).locator("input[type=number]").first().inputValue(), String(refined));

  // Save the session, start again from an empty page, and open the saved file
  await tab("Home");
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Save processed data" }).click()]);
  assert.match(download.suggestedFilename(), /\.msmbg$/);
  const saved = path.join(downloads, download.suggestedFilename());
  await download.saveAs(saved);

  await page.reload();
  await page.getByText("Open data file").waitFor({ timeout: 120000 });
  await byId("session-file").setInputFiles(saved);
  await tab("Fitting and deconvolution");
  await byId("peak-table").locator("tbody tr").nth(rows.length - 1).waitFor({ timeout: 60000 });
  assert.deepEqual(await tableRows(), rows);
  await tab("Matching");
  await shown("matching_refined");
});

test("fit of a synthetic spectrum with the widgets, error analysis started and stopped (synthetic_multi)", async () => {
  const scenario = SCENARIOS.synthetic_multi;
  const expected = golden("synthetic_multi");
  await findPeaks(scenario, expected);
  await fit(scenario, expected);

  // The error analysis starts its workers, reports its progress, and stops at once
  await byId("start-analysis").click();
  const ended = byId("stop")
    .waitFor({ state: "detached", timeout: 180000 })
    .then(async () => assert.fail(`the analysis ended early: ${await page.locator(".log-panel .last-line").textContent()}`));
  await Promise.race([page.locator(".job-text", { hasText: /\d+\/\d+ done/ }).waitFor({ timeout: 180000 }), ended]);
  ended.catch(() => {}); // the Stop button goes away below
  await byId("stop").click();
  await page.getByText("Error analysis stopped: previous errors kept.").first().waitFor({ timeout: 10000 });
  assert.equal(await byId("stop").count(), 0);
  assert.match(await byId("analysis-status").textContent(), /Laplace only/);
  assertGolden(await enginePeaks(), expected.fit.peaks, "peaks after a stopped analysis");
});

test("a 450,000-point spectrum: plot, zoom, dragged user peak, refused smoothing", async () => {
  // ExempleData2.csv as it is: some m/z values are repeated, which the smoother refuses
  await tab("Home");
  await byId("data-file").setInputFiles(path.join(REPO, "ExempleData2.csv"));
  await page.getByText("Data Clipping:").waitFor({ timeout: 120000 });
  await page.locator(".spectrum-plot canvas").waitFor();
  await page.getByLabel("Show Smoothed Data").setChecked(true);
  await page.getByText(/m\/z values of these data are not strictly increasing/).first().waitFor({ timeout: 60000 });

  // The same spectrum without the repeated values
  let previous = null;
  const rows = readFileSync(path.join(REPO, "ExempleData2.csv"), "utf8")
    .split("\n")
    .filter((row) => {
      const mz = row.slice(0, row.indexOf(","));
      const keep = row !== "" && mz !== previous;
      previous = mz;
      return keep;
    });
  assert.ok(rows.length > 440000);
  const file = path.join(downloads, "large.csv");
  writeFileSync(file, rows.join("\n") + "\n");
  await tab("Home");
  await byId("data-file").setInputFiles(file);
  // As in the desktop application the first row of a file is its header
  const points = rows.length - 1;
  await page.waitForFunction(async (points) => (await window.msmbg.state()).original_points === points, points, { polling: 100, timeout: 120000 });
  await page.getByText("large.csv").first().waitFor();
  await page.locator(".spectrum-plot canvas").waitFor();
  await page.getByText(/Smoothed Data/).first().waitFor();
  assert.equal(await page.evaluate(async () => (await window.msmbg.curves(["smoothed"])).smoothed.length), points);

  // A user peak appears in the middle; dragging its line moves it
  await page.getByRole("button", { name: "Add Peak" }).click();
  const line = page.locator(".spectrum-plot .drag-line");
  await line.waitFor();
  const userPeak = async () => (await page.evaluate(() => window.msmbg.peaks())).find((peak) => peak.user_added).x0_init;
  const drag = async (pixels) => {
    const before = await userPeak();
    const box = await line.boundingBox();
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + pixels / 2, y, { steps: 4 });
    await page.mouse.move(x + pixels, y, { steps: 4 });
    await page.mouse.up();
    await page.waitForFunction(async (before) => (await window.msmbg.peaks()).find((peak) => peak.user_added).x0_init !== before, before, { polling: 100 });
    return (await userPeak()) - before;
  };
  const range = await page.evaluate(async () => (await window.msmbg.state()).range);
  const plot = await page.locator(".spectrum-plot .u-over").boundingBox();
  const moved = await drag(100);
  // 100 pixels of a plot that shows the whole range
  assert.ok(Math.abs(moved / (((range[1] - range[0]) * 100) / plot.width) - 1) < 0.05, `moved by ${moved} m/z`);

  // Ten wheel steps zoom in around the line (0.8 each): the same drag moves the peak ten times less
  const box = await line.boundingBox();
  await page.mouse.move(box.x + box.width / 2, plot.y + plot.height / 2);
  const frames = [];
  for (let i = 0; i < 10; i++) {
    const before = Date.now();
    await page.mouse.wheel(0, -100);
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    frames.push(Date.now() - before);
  }
  console.log(`zoom steps drawn in ${frames.join(", ")} ms`);
  assert.ok(Math.max(...frames.slice(1)) < 500, "a zoom step takes too long");
  const movedZoomed = await drag(100);
  assert.ok(Math.abs(movedZoomed / (moved * 0.8 ** 10) - 1) < 0.1, `moved by ${movedZoomed} m/z when zoomed, ${moved} before`);
});
