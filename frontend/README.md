# frontend

React 19 + TypeScript + Vite single-page app. Replaces the legacy UI in `static/` (served at `/legacy/`).

## Commands

| Command                                          | What it does                                                                                                                                                                                            |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `npm run dev`                                    | Vite dev server on :5173, proxies `/api`, `/v1`, `/legacy` to Flask on :5000 (`BACKEND_URL` to override)                                                                                                |
| `npm run build`                                  | Typecheck, then build to `dist/` (Flask serves it when `FRONTEND=react`)                                                                                                                                |
| `npm run typecheck` / `lint` / `test`            | Strict TS, ESLint, Vitest + Testing Library                                                                                                                                                             |
| `npm run e2e`                                    | Playwright, uses system Chrome at `/opt/google/chrome/chrome`; the `phone` project (390px Chrome with touch) runs `mobile-layout.spec.ts` and `mobile-keyboard.spec.ts`, the `desktop` project the rest |
| `npm run e2e:stack`                              | Playwright against the real backend with a scripted model (needs venv Python, a cached tokenizer and `dist/`; not in `check.sh`)                                                                        |
| `node scripts/gen-icons.cjs`                     | Regenerates `src/components/icons/workspace-icons.generated.ts` from `static/js/icons.js`                                                                                                               |
| `node scripts/gen-tool-labels.cjs`               | Regenerates `src/features/chat/tool-labels.generated.ts` from `static/js/constants.js`                                                                                                                  |

## Layout

| Path              | Contents                                                                                                                                                               |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/api/`        | Typed fetch client (`client.ts`), SSE reader (`sse.ts`), chat/workspace calls (`chats.ts`), server types                                                               |
| `src/app/`        | `UserGate` (loads `/api/me` first), router, root layout, sidebar                                                                                                       |
| `src/components/` | `icons/`, `markdown/`; the controls, `DeadEnd` and the dot sphere come from `@archit342000/console-react` |
| `src/features/`   | Feature folders: `chat/`, `composer/`, `sidebar/`, `artifacts/`, `workspace/`, `settings/`, `tools/`, `logs/`, `home/`, `dev/` (dev-only primitives page at `/dev/ui`) |
| `public/`         | Files copied as-is to the `dist/` root: `theme-init.js` (loaded from `index.html` before the app) and the seven icon files (see "The icon and the mark")                                                                      |
| `src/lib/`        | Pure logic with unit tests: markdown pipeline, chat model, scroll, theme                                                                                    |
| `src/state/`      | Zustand stores (UI state, current user `user-store.ts`)                                                                                                                |
| `src/styles/`     | `fonts.css` and `ds/` (the app's own sheets, one per area); values and the controls' styles come from the packages |

## Conventions

- The look follows the Console at Rest design system (design repository `console-at-rest`); styles use only the shared values from `@archit342000/console-tokens`. Keep the existing `localStorage` keys so existing browsers keep working. Settings keys are per user through `nsKey()` (the admin keeps the existing names, others get `<key>:<userId>`; newer keys: `my_ai_modes`, and `userPreferences` inside `my_ai_chat_defaults`); admin-only controls are hidden with `useIsAdmin()`. See `docs/frontend.md`.
- Server state goes through TanStack Query; UI state through Zustand.
- Markdown HTML is always sanitised by DOMPurify before it reaches the DOM.
- Every modal must close on Escape (use `Modal`, which handles the stack). Layers close newest first (`Modal`, `Window`, `Sheet`, `Popover`); the settings page goes back one step on Escape (a form or the speed test on a phone to its part, a part to the list, then out) once nothing is open on top of it. See `docs/settings.md`.

## The icon and the mark

The seven icon files in `public/` (`favicon.svg`, `favicon.ico`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `site.webmanifest`) are copied unchanged from `icons/myai/` of the design repository, and the icon lines in `index.html` are its `head.html` as generated; fix a wrong file there, never here. The manifest link keeps `crossorigin="use-credentials"`: every route checks the sign-in, and a browser fetches a manifest without it unless the line says so. The name in the navigation panel and the phone's drawer carries the library's `Mark` (`app="myai"`, 26 across, decoration beside the name); pressing it sends the sphere's ripple.

## Design system packages

Values (`@archit342000/console-tokens`), the controls and the layer helpers (`@archit342000/console-react`) and the sphere (`@archit342000/console-sphere`) are the Console at Rest packages, installed from the tarballs in `vendor/` (`vendor/README.md` names the design repository commit they were packed from). `main.tsx` loads `tokens.css` and then `styles.css`; `<html>` carries `console-app` and `data-dim="read"` (how the sphere is told about screens: `docs/frontend.md`, Sphere). Never edit them and never keep a copy of a piece or helper they export: two copies are two layer stacks.

To take a new version: in the design repository run `npm install` and `npm run build`, then `npm pack -w @archit342000/console-tokens -w @archit342000/console-sphere -w @archit342000/console-react`; replace the three tarballs in `vendor/`; run one `npm install --save file:vendor/<tokens>.tgz file:vendor/<sphere>.tgz file:vendor/<react>.tgz` for all three (they depend on each other by exact version); run `npm run typecheck`, `npm run lint`, `npm test` and `npm run e2e`. The Docker build copies `vendor/` before `npm ci`.
