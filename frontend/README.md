# ReconLoop frontend

React 19, TypeScript, Vite and Tailwind CSS v4. Setup for the whole project is in the [root README](../README.md).

```bash
npm install
npm run dev      # http://localhost:5173, expects the API on :8000
npm run lint     # oxlint and formatting (fix with `npm run format`)
npm test         # vitest, 25 tests
npm run build    # type-check and bundle
```

Set `VITE_API_BASE` to use an API at another address. It is baked in at build time.

| Path | Contents |
|---|---|
| `src/api.ts` | Typed client for every endpoint, plus job progress (stream with polling fallback) |
| `src/access.ts` | The API's access token, kept for the browser tab |
| `src/pages/` | Landing page and upload flow |
| `src/components/` | Dashboard, open items, matched orders, resolve form, copilot. `SafeMarkdown` renders all AI text, without links or images |
| `src/format.ts` | How amounts, dates, causes and row IDs are shown |
| `src/hooks/` | Theme, hash navigation, voice input |
| `src/index.css` | Colour tokens for light and dark themes |
