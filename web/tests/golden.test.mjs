// The golden scenarios, replayed inside Pyodide on the built engine: once on the
// core alone and once through the facade the web application calls.
//
//   node --test web/tests/        (after `npm run build:engine`)
import assert from "node:assert/strict";
import { test } from "node:test";
import { bootEngine, copyTestFiles } from "./boot_node.mjs";

// Results on another platform than the one that recorded the golden files
const RTOL = Number(process.env.MSMBG_GOLDEN_RTOL ?? 1e-6);

const COMPARE = `
import json
import compare, core_driver, web_driver
from scenarios import SCENARIOS

def check(name, rtol):
    scenario = SCENARIOS[name]
    golden = json.load(open(f"/repo/tests/golden/{name}.json"))
    found = []
    core = core_driver.run_scenario(scenario)
    for stage in core_driver.STAGES:
        if stage in golden:
            expected = {k: v for k, v in golden[stage].items() if k not in ("stop_status", "status")}
            found += compare.differences(core[stage], expected, "core." + stage, rtol=rtol)
    web = web_driver.run_scenario(scenario)
    for stage in web_driver.STAGES:
        if stage in golden:
            expected = web_driver.expected_stage(golden, stage)
            found += compare.differences(web[stage], expected, "web." + stage, rtol=rtol)
    return json.dumps(found[:25])
`;

const { pyodide, manifest, bootMs } = await bootEngine();
copyTestFiles(pyodide);
pyodide.runPython(COMPARE);
const names = JSON.parse(pyodide.runPython(`json.dumps(list(SCENARIOS))`));

test(`engine starts (Pyodide ${manifest.pyodide}, ${bootMs} ms)`, () => {
  assert.equal(pyodide.version, manifest.pyodide);
  const forbidden = pyodide.runPython(
    `import sys; str([m for m in sys.modules if m.split(".")[0] in ("dearpygui", "modules")])`,
  );
  assert.equal(forbidden, "[]");
});

for (const name of names) {
  test(`golden scenario ${name}`, () => {
    const found = JSON.parse(pyodide.globals.get("check")(name, RTOL));
    assert.deepEqual(found, [], `${found.length} differences`);
  });
}

test("Excel files are read, with sheet selection", () => {
  const outcome = pyodide.runPython(`
import io, json
import pandas as pd
from msmbg_web import Engine

table = pd.read_csv("/repo/synthetic_bi_gaussian.csv")
book = io.BytesIO()
with pd.ExcelWriter(book, engine="openpyxl") as writer:
    pd.DataFrame({"note": ["not a spectrum"]}).to_excel(writer, sheet_name="notes", index=False)
    table.to_excel(writer, sheet_name="spectrum", index=False)
data = book.getvalue()
engine = Engine()
sheets = engine.excel_sheets(data)
engine.load_table(data, "book.xlsx", "spectrum")
json.dumps({"sheets": sheets, "points": engine.state()["original_points"], "expected": len(table.dropna())})
`);
  const { sheets, points, expected } = JSON.parse(outcome);
  assert.deepEqual(sheets, ["notes", "spectrum"]);
  assert.equal(points, expected);
});

test("a pool worker starts without pandas", async () => {
  const worker = await bootEngine({ imports: false });
  const loaded = worker.pyodide.runPython(`
import sys
import msmbg_web.pool
str(sorted(m for m in sys.modules if m in ("pandas", "openpyxl")))
`);
  assert.equal(loaded, "[]");
});
