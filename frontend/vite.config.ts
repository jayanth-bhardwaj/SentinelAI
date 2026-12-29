import { defineConfig } from "vite"
import { version } from "./package.json"

export default defineConfig({
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8100",
      "/v1": "http://127.0.0.1:8100",
    },
  },
  plugins: [
    {
      name: "sentinel-build-info",
      apply: "build",
      generateBundle() {
        this.emitFile({
          type: "asset",
          fileName: "sentinel-build.json",
          source: JSON.stringify({
            version,
            revision: process.env.SENTINEL_REVISION || "local",
          }),
        })
      },
    },
  ],
})
