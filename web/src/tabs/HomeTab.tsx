// Home: open a data file or a saved session, save the session.
import { useRef, useState } from "react";
import { Panel } from "../components/controls";
import { act, download, engine, log, useStore } from "../state/store";

interface SheetChoice {
  data: ArrayBuffer;
  fileName: string;
  sheets: string[];
}

export function HomeTab() {
  const state = useStore((store) => store.state);
  const busy = useStore((store) => store.job !== null);
  const set = useStore((store) => store.set);
  const dataInput = useRef<HTMLInputElement>(null);
  const sessionInput = useRef<HTMLInputElement>(null);
  const [choice, setChoice] = useState<SheetChoice | null>(null);
  const [loading, setLoading] = useState(false);

  const loadTable = async (data: ArrayBuffer, fileName: string, sheet: string | null) => {
    setLoading(true);
    const change = await act(() => engine.loadTable(data, fileName, sheet));
    setLoading(false);
    if (change) {
      log(`Opened ${fileName}${sheet ? ` [${sheet}]` : ""}`);
      set({ tab: "finding" });
    }
  };

  const openData = async (file: File) => {
    const data = await file.arrayBuffer();
    if (/\.xlsx?$/i.test(file.name)) {
      const sheets = await act(() => engine.excelSheets(data));
      if (!sheets) return;
      if (sheets.length > 1) return setChoice({ data, fileName: file.name, sheets });
    }
    await loadTable(data, file.name, null);
  };

  const openSession = async (file: File) => {
    setLoading(true);
    const change = await act(async () => engine.loadSession(await file.arrayBuffer(), file.name));
    setLoading(false);
    if (change) {
      log(`Opened session ${file.name}`);
      set({ tab: "finding" });
    }
  };

  const saveSession = async () => {
    const data = await act(() => engine.saveSession());
    if (!data) return;
    const base = (state?.file_name || "session").replace(/\.[^.]+$/, "");
    download(data, `${base}.msmbg`);
    log(`Saved ${base}.msmbg`);
  };

  return (
    <div className="home">
      <Panel title="Data">
        <p>Open a spectrum: a CSV or Excel file with two columns, m/z and intensity.</p>
        <div className="row">
          <button className="primary" disabled={busy || loading} onClick={() => dataInput.current?.click()}>
            Open data file
          </button>
          <button disabled={busy || loading} onClick={() => sessionInput.current?.click()}>
            Open saved session
          </button>
          <button disabled={busy || !state?.has_data} onClick={saveSession}>
            Save processed data
          </button>
          {loading && <span className="spinner small" />}
        </div>
        <input
          ref={dataInput}
          data-testid="data-file"
          type="file"
          accept=".csv,.txt,.xlsx,.xls"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void openData(file);
          }}
        />
        <input
          ref={sessionInput}
          data-testid="session-file"
          type="file"
          accept=".msmbg,.pkl"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void openSession(file);
          }}
        />
        {state?.has_data ? (
          <p className="dataset">
            <strong>{state.file_name || "Unnamed data"}</strong>: {state.original_points.toLocaleString()} points, m/z{" "}
            {state.range?.[0].toFixed(1)} to {state.range?.[1].toFixed(1)}
          </p>
        ) : (
          <p className="hint">No data loaded.</p>
        )}
      </Panel>

      {choice && (
        <Panel title="Excel Sheet Selector" className="sheet-picker">
          <p>Select a sheet of {choice.fileName}:</p>
          <div className="row">
            {choice.sheets.map((sheet) => (
              <button
                key={sheet}
                onClick={() => {
                  setChoice(null);
                  void loadTable(choice.data.slice(0), choice.fileName, sheet);
                }}
              >
                {sheet}
              </button>
            ))}
            <button onClick={() => setChoice(null)}>Cancel</button>
          </div>
        </Panel>
      )}

      <Panel title="How it works">
        <ol>
          <li>
            <strong>Peak Finding</strong>: clip the data, adjust smoothing and baseline, find peaks or add them by hand.
          </li>
          <li>
            <strong>Fitting and deconvolution</strong>: fit the multi bi-Gaussian model, then run the error analysis.
          </li>
          <li>
            <strong>Matching</strong>: match the fitted peaks with charge-state series of given molecular weights.
          </li>
        </ol>
        <p className="hint">
          Everything is computed in this browser tab: your data are not sent anywhere. Sessions are saved as
          <code> .msmbg</code> files; <code>.pkl</code> sessions of the desktop application can be opened.
        </p>
      </Panel>
    </div>
  );
}
