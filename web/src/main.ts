// Placeholder page of Phase 2: starts the engine and exposes its client as
// window.msmbg, for the browser tests and for trying calls from the console.
// The user interface (Phase 3) replaces this file.
import { EngineClient } from "./engine/client";

const status = document.querySelector<HTMLParagraphElement>("#status")!;
const log = document.querySelector<HTMLPreElement>("#log")!;

const client = new EngineClient(undefined, {
  log: (text) => (log.textContent += text + "\n"),
  bootProgress: (step) => (status.textContent = step + "…"),
});

declare global {
  interface Window {
    msmbg: EngineClient;
  }
}
window.msmbg = client;

client.ready.then(
  ({ bootMs, pyodide }) => (status.textContent = `Engine ready in ${(bootMs / 1000).toFixed(1)} s (Pyodide ${pyodide}).`),
  (error: Error) => (status.textContent = error.message),
);
