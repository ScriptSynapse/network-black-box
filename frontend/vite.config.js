import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, Vite forwards every /api request to Flask.
// The browser only talks to one origin, so no CORS setup is needed.
const BACKEND_URL = process.env.VITE_BACKEND_URL || "http://127.0.0.1:5000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": { target: BACKEND_URL, changeOrigin: true },
    },
  },
});
