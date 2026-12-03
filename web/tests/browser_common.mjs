// Shared by the browser tests: scenarios, golden files, comparison, page set-up.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { chromium, firefox } from "playwright-core";
import { preview } from "vite";
import { REPO, WEB } from "./boot_node.mjs";

export const RTOL = Number(process.env.MSMBG_GOLDEN_RTOL ?? 1e-6);
const ATOL = 1e-9;
export const browserName = process.env.BROWSER ?? "chromium";
// Chromium: the system browser unless BROWSER_PATH says otherwise. Firefox: the
// build Playwright installs (`npx playwright-core install firefox`), since it
// cannot drive a stock Firefox.
const executablePath =
  process.env.BROWSER_PATH ?? (browserName === "chromium" && existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined);

export const SCENARIOS = JSON.parse(
  execFileSync("python3", ["-c", "import json, scenarios; print(json.dumps(scenarios.SCENARIOS))"], {
    cwd: path.join(REPO, "tests"),
    encoding: "utf8",
  }),
);
export const golden = (name) =>
  JSON.parse(readFileSync(path.join(REPO, "tests", "golden", `${name}.json`), "utf8").replace(/\bNaN\b/g, '"NaN"'), (_k, v) =>
    v === "NaN" ? NaN : v,
  );

/** Port of tests/compare.py: human-readable differences between two JSON values. */
export function differences(actual, expected, where = "", out = [], rtol = RTOL) {
  if (typeof expected === "number" && typeof actual === "number") {
    const same =
      (Number.isNaN(expected) && Number.isNaN(actual)) ||
      Math.abs(actual - expected) <= Math.max(rtol * Math.max(Math.abs(actual), Math.abs(expected)), ATOL);
    if (!same) out.push(`${where}: ${actual} != ${expected}`);
  } else if (Array.isArray(expected) && Array.isArray(actual)) {
    if (expected.length !== actual.length) out.push(`${where}: length ${actual.length} != ${expected.length}`);
    else expected.forEach((value, i) => differences(actual[i], value, `${where}[${i}]`, out, rtol));
  } else if (expected && actual && typeof expected === "object" && typeof actual === "object") {
    for (const key of new Set([...Object.keys(expected), ...Object.keys(actual)])) {
      if (!(key in actual)) out.push(`${where}.${key}: missing`);
      else if (!(key in expected)) out.push(`${where}.${key}: not in the golden file`);
      else differences(actual[key], expected[key], `${where}.${key}`, out, rtol);
    }
  } else if (actual !== expected) out.push(`${where}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`);
  return out;
}

/** Serve the built site and open it in the browser under test. */
export async function openPage(options = {}) {
  assert.ok(existsSync(path.join(WEB, "dist", "index.html")), "run `npm run build` first");
  const server = await preview({ root: WEB, preview: { port: 0, host: "127.0.0.1", strictPort: false }, logLevel: "silent" });
  const browser = await { chromium, firefox }[browserName].launch({ executablePath, headless: true });
  const page = await browser.newPage(options);
  page.on("pageerror", (error) => console.error("page error:", error.message));
  await page.goto(server.resolvedUrls.local[0]);
  return { server, browser, page };
}
