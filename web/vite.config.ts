import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 后端地址：默认本机 8000。换端口或连别人的电脑时，用环境变量 XIAOLE_API 覆盖。
const API = process.env.XIAOLE_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // 把接口转发给后端：浏览器只和 5173 打交道，不存在跨域问题
    proxy: {
      "/v1": { target: API, changeOrigin: true },
      "/dev": { target: API, changeOrigin: true },
      "/healthz": { target: API, changeOrigin: true },
    },
  },
});
