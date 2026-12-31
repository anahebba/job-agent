import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// /api/* is proxied to FastAPI, so the browser only ever talks to one origin in dev.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5175, // the salary app uses 5173
    strictPort: true,
    proxy: { "/api": "http://localhost:8000" },
  },
});
