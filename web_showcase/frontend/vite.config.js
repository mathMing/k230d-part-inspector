import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import path from "path";

export default defineConfig({
  plugins: [vue()],
  base: "/",
  build: {
    outDir: path.resolve(__dirname, "../dist"),
    emptyOutDir: true,
    chunkSizeWarningLimit: 1800
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8090",
      "/qc_images": "http://127.0.0.1:8090"
    }
  }
});
