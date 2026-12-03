import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import type { EngineClient } from "./engine/client";
import { engine } from "./state/store";
import "./styles.css";

declare global {
  interface Window {
    /** The engine client, for the browser tests and for the console */
    msmbg: EngineClient;
  }
}
window.msmbg = engine;

createRoot(document.getElementById("app")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
