import { resolve } from "node:path";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  // Keep proxy credentials outside the frontend root and the client bundle.
  const { EVAL_WORKBENCH_KEY } = loadEnv(mode, resolve(__dirname, ".."), "EVAL_WORKBENCH_KEY");
  return {
    plugins: [
      react(),
      {
        name: "static-image-requests",
        configureServer(server) {
          server.middlewares.use((req, _res, next) => {
            // A missing image must not fall back to the SPA's index.html.
            const path = req.url?.split("?")[0] ?? "";
            if (!path.startsWith("/api/") && /\.(svg|ico|png|webp|jpe?g)$/i.test(path)) {
              req.headers.accept = "image/*";
            }
            next();
          });
        },
      },
    ],
    server: {
      host: "127.0.0.1",
      port: 6889,
      strictPort: true,
      cors: false,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:9333",
          changeOrigin: true,
          headers: { "X-Eval-Workbench-Key": EVAL_WORKBENCH_KEY || "" },
          bypass(req) {
            const host = req.headers.host;
            if (host !== "localhost:6889" && host !== "127.0.0.1:6889") {
              return false;
            }
          },
        },
        "/healthz": "http://127.0.0.1:9333",
      },
    },
  };
});
