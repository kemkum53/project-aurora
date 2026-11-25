// One Vite project, one build per interface: `vite build --mode <app>` builds apps/<app> into dist/<app>.
// The output is plain HTML/JS/CSS; the Python servers (Aurora PC, the hub) only serve it.
//   pc        Aurora PC's page, at / on 127.0.0.1:8790
//   hud       the hub's home screen, at /aurora
//   settings  the hub's settings and first-start setup, at /settings and /setup
// Each app's files go in assets/<app>/, so the hub serves two apps without their names meeting.
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const HERE = dirname(fileURLToPath(import.meta.url));
// `npm run dev:hud` / `dev:settings`: the API from a running hub (AURORA_HUB, e.g. https://192.168.1.20:8443)
const HUB = process.env.AURORA_HUB || "http://127.0.0.1:8090";

const APPS: Record<string, { dev: string }> = {
  pc: { dev: "http://127.0.0.1:8790" },
  hud: { dev: HUB },
  settings: { dev: HUB },
};

export default defineConfig(({ mode }) => {
  const app = APPS[mode];
  if (!app) throw new Error(`unknown app "${mode}": one of ${Object.keys(APPS).join(", ")}`);
  return {
    root: resolve(HERE, "apps", mode),
    base: "/",
    publicDir: resolve(HERE, "public"),
    plugins: [react()],
    resolve: { alias: { "@ui": resolve(HERE, "ui") } },
    build: {
      outDir: resolve(HERE, "dist", mode), emptyOutDir: true, sourcemap: false,
      assetsDir: mode === "pc" ? "assets" : `assets/${mode}`,
    },
    // hot reload; the API (and the hub's own files) from the running backend
    server: { proxy: Object.fromEntries(["/api", "/static", "/sw.js", "/aurora.webmanifest"].map((p) =>
      [p, { target: app.dev, changeOrigin: true, secure: false }])) },
  };
});
