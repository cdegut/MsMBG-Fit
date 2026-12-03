import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Relative base: the site works from any path (GitHub Pages serves it under
// /<repository>/). The engine files in public/ are found from the page URL.
export default defineConfig({
  base: "./",
  plugins: [react()],
  worker: { format: "es" },
  build: { target: "es2022" },
});
