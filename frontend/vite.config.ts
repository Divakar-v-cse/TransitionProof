import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev proxy so the browser talks to /api on the same origin and CORS never enters the
// picture locally. In production nginx serves the built files and proxies /api.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.VITE_PROXY_TARGET ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
