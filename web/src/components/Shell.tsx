// Parts of the application shell: loading screen, job bar with Stop, log panel
// and the message shown when the engine refuses a request.
import { useEffect, useRef } from "react";
import { useStore } from "../state/store";

export function LoadingScreen() {
  const boot = useStore((store) => store.boot);
  if (boot.status === "ready") return null;
  return (
    <div className="loading-screen" role="status">
      <h1>MsMBG-Fit</h1>
      {boot.status === "starting" ? (
        <>
          <div className="spinner" />
          <p>{boot.step}…</p>
          <p className="hint">The first start downloads Python and the numerical libraries (about 22 MB).</p>
        </>
      ) : (
        <>
          <p className="failure">The application could not start.</p>
          <pre>{boot.step}</pre>
        </>
      )}
    </div>
  );
}

export function JobBar() {
  const job = useStore((store) => store.job);
  if (!job) return null;
  return (
    <div className="job-bar" role="status">
      <strong>{job.title}</strong>
      <progress {...(job.fraction === null ? {} : { value: job.fraction })} max={1} />
      <span className="job-text">{job.text}</span>
      {job.stop && (
        <button className="stop" data-testid="stop" onClick={job.stop}>
          Stop
        </button>
      )}
    </div>
  );
}

export function LogPanel() {
  const lines = useStore((store) => store.log);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Not as an expression: scrollIntoView returns a promise in recent browsers
    end.current?.scrollIntoView({ block: "nearest" });
  }, [lines]);
  return (
    <details className="log-panel">
      <summary>
        <span>Messages</span>
        <span className="last-line">{lines[lines.length - 1] ?? ""}</span>
      </summary>
      <pre>
        {lines.join("\n")}
        <div ref={end} />
      </pre>
    </details>
  );
}

export function ErrorMessage() {
  const error = useStore((store) => store.error);
  const set = useStore((store) => store.set);
  if (!error) return null;
  return (
    <div className="error-message" role="alert">
      <span>{error}</span>
      <button onClick={() => set({ error: null })}>Dismiss</button>
    </div>
  );
}
