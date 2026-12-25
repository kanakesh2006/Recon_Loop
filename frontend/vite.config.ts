import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { loadEnv, type Plugin } from "vite";
import { defineConfig } from "vitest/config";

/** Production only: the dev server relies on inline scripts that this would block. */
function contentSecurityPolicy(apiBase: string): Plugin {
  const policy = [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self' https://fonts.googleapis.com",
    "font-src https://fonts.gstatic.com",
    "img-src 'self' data:",
    `connect-src 'self' ${new URL(apiBase).origin}`,
    "base-uri 'none'",
    "form-action 'self'",
  ].join("; ");
  return {
    name: "content-security-policy",
    apply: "build",
    transformIndexHtml: () => [
      {
        tag: "meta",
        attrs: { "http-equiv": "Content-Security-Policy", content: policy },
        injectTo: "head-prepend",
      },
    ],
  };
}

export default defineConfig(({ mode }) => {
  const apiBase = loadEnv(mode, process.cwd()).VITE_API_BASE || "http://localhost:8000";
  return {
    plugins: [react(), tailwindcss(), contentSecurityPolicy(apiBase)],
    test: { environment: "jsdom", restoreMocks: true, unstubGlobals: true },
  };
});
