import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // 演播台输出单音轨、内嵌字幕的 HLS，使用官方轻量播放器。
  resolve: { alias: [{ find: /^hls\.js$/, replacement: "hls.js/light" }] },
  build: {
    rollupOptions: { output: { manualChunks: { react: ["react", "react-dom/client"] } } },
    outDir: "../filmkit/serve/web_dist",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/health": "http://127.0.0.1:8765",
    },
  },
});
