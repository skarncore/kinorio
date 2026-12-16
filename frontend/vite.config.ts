import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Локальный бэкенд по умолчанию; для просмотра на данных NAS:
      // VITE_API_PROXY=http://localhost:8088 npm run dev
      "/api": {
        target: process.env.VITE_API_PROXY || "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("hls.js")) return "hls";
          if (id.includes("dashjs")) return "dash";
          // Остальные зависимости отдаём Rollup: принудительный общий vendor
          // заставлял загрузить Motion/Embla из ленивых дизайн-модулей на каждом
          // маршруте и создавал circular chunk vendor ↔ react.
          return undefined;
        },
      },
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
