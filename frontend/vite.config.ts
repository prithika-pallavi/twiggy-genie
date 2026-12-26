import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the site runs on port 5173 and passes API calls to the Python backend on port 8000.
// To the browser it all looks like one address, exactly like the deployed version.
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
const proxied = ["/api", "/mcp", "/authorize", "/token", "/register", "/revoke", "/.well-known", "/docs", "/openapi.json"];

export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0 }, // embedded files would need a weaker Content-Security-Policy
  server: {
    port: 5173,
    proxy: Object.fromEntries(proxied.map((path) => [path, { target: backend }])),
  },
});
