import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on :5173. Requests to /api/* are forwarded to FastAPI on :8000 with the
// "/api" prefix removed (e.g. /api/leads -> http://127.0.0.1:8000/leads).
// Same origin for the browser = no CORS setup needed in FastAPI.
export default defineConfig({
  plugins: [react()], // lets Vite understand JSX and enables instant hot reload
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000", // 127.0.0.1, not localhost: avoids the Windows IPv6 delay
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
