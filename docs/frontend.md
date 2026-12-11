# Frontend

The UI is a React 19 + TypeScript single-page app in `frontend/`, built with Vite.
Flask serves the built app from `frontend/dist/` when `FRONTEND=react`, which is the default.
The previous vanilla UI stays at `/legacy/` for one release and then gets removed.

## Run, build, test

| Task | Command (from `frontend/`) |
|------|----------------------------|
| Install | `npm ci` (Node 22+) |
| Dev server | `npm run dev` (http://localhost:5173, proxies `/api`, `/v1`, `/legacy` to Flask on :5000) |
| Build | `npm run build` (typecheck, then `dist/`) |
| Typecheck, lint | `npm run typecheck`, `npm run lint` |
| Unit tests | `npm run test` (Vitest + Testing Library) |
| End to end | `npm run e2e` (Playwright, system Chrome at `/opt/google/chrome/chrome`) |
| Full-stack end to end | `npm run e2e:stack` (real backend and scripted model; not in `check.sh`; see `docs/standards/testing.md`) |

Backend: `FRONTEND=react|legacy` selects which UI Flask serves at `/`. `/legacy/` always serves the old UI.
A React build missing from `dist/` returns 503 with the build command.

## Layout

| Path | Contents |
|------|----------|
| `src/api/` | Typed `fetch` client, SSE reader, endpoint modules per area |
| `src/app/` | User gate, router, root layout (holds the one composer for `/` and `/chat/:chatId`), sidebar |
| `src/components/` | `icons/`, `markdown/`. The controls (Button, Field, Select, Modal, Window, Toast, DeadEnd and the rest) and the dot sphere come from `@archit342000/console-react` |
| `src/features/` | `chat/`, `composer/`, `sidebar/`, `artifacts/`, `workspace/`, `settings/`, `tools/`, `logs/`, `home/`, `dev/` |
| `src/lib/` | Pure logic with unit tests: markdown pipeline, chat model, scroll, theme |
| `public/` | Files copied as-is to the `dist/` root: `theme-init.js`, loaded from `index.html` before the app |
| `src/state/` | Zustand stores: UI, settings, stream, modal, current user |
| `src/styles/` | `fonts.css`, and `ds/` (the app's own sheets, one per area: frame, home, chat, content, files, workspace, settings, logs, tools, phone, dev). Values and the controls' styles come from the packages |
| `scripts/` | Generators for icon and tool-label data from `static/js/` |
| `vendor/` | The three Console at Rest packages as tarballs (`frontend/README.md` says how to take a new version) |

## State

- **Sidebar:** its width and collapsed state are device preferences (`my_ai_sidebar_width`, `my_ai_sidebar_collapsed`, kept by `ui-store`,
  global on purpose like the theme and `my_ai_artifact_width`, not per user). On a phone the drawer always starts closed and opening it is not
  remembered. `useSidebarResize` drives the handle (drag and arrow keys) and keeps `--sidebar-width` at the sidebar's real width. Deliberate
  differences from legacy: the signed-in email row in the footer (multi-user), a Logs link that is an in-app `NavLink`, and a files section on
  the workspace page that is always shown (one "Files" section; the `workspace/` level the server names as the list's `root` is hidden there, and every node keeps its full path).
- **Staged files:** `state/attachment-store.ts` keeps the files staged for sending per chat (the open chat's id, the temporary chat's id,
  or a draft id for the next new chat), so a chip only shows in the chat it was uploaded for. Files staged for a new chat that is never
  sent are deleted when the user presses New Chat, leaves the landing page, discards a temporary chat (the server marks it on its first send, hides it from the lists until saved and removes it after a day) or closes the page
  (`features/composer/draft-cleanup.ts`, `useDraftCleanup`); a draft in an existing chat is kept. Files can be picked, dropped on the
  page area or pasted; `/help` opens a list of commands and skills.
- **Theme:** `public/theme-init.js` (loaded from `index.html` before the app) sets the `dark` class, `data-theme` and `data-glass` on `<html>` from `my_ai_theme_mode`, `my_ai_glass_mode`, the OS setting and whether the browser can blur, before first paint; `useThemeSync` keeps them in step after mount. A unit test keeps the script in step with `resolveDark` and `resolveGlass`. It tolerates blocked storage and missing APIs on purpose: it runs before the app and must never stop the page from loading. `data-theme` is always explicit and is what every sheet reads (the `dark` class is still set but no style reads it). Panels: `glassMode` is `auto`, `frosted` or `solid`; `auto` is solid only where blur is unsupported, and solid removes every `backdrop-filter`. Less motion: `tokens.css` removes all CSS animation and the library's sphere draws one still frame. Only `html` carries the page colour: a `body` background would paint above the fixed sphere.
- **Sphere:** the library's `Sphere` is mounted once in `RootLayout` (and beside `RouteError` and the `UserGate` dead end, which replace it). A screen says how strongly it shows with `useSphereDim('open' | 'read')` (`data-dim` on `<html>`, `read` from `index.html` until one says otherwise); `OnSphere` tells it where bare words are so the dots give way (the greeting, dead ends, and the header through `OnOpenSphere` on an open screen). `rippleSphere` and `setSphereBusy` come from `@archit342000/console-sphere`. It rests 2.5 s after the last touch. The end-to-end check counts lit canvas pixels in the box of every bare thing: zero.
- **Server state:** TanStack Query. Query keys live in `api/chats.ts`, `api/settings.ts`, `api/devices.ts` and `api/filesystem.ts`.
- **UI state:** Zustand. Stream state (`state/stream-store.ts`) holds the in-flight turn.
- **Browser state:** `localStorage` keys keep the legacy names and formats (`my_ai_selected_model`,
  `my_ai_sampling_params`, `chatWorkspaces`, ...). Do not rename them. They are per user: every read and write goes
  through `nsKey()` (`lib/user-storage.ts`), which keeps these exact names for the admin (who owns all existing
  browser data) and uses `<key>:<userId>` for any other user. The theme, panel mode (`my_ai_glass_mode`) and artifact-drawer width stay global (device
  preferences).
- **Per-chat settings:** `state/settings-store.ts` holds the active values (what the next send uses) and a `defaults` snapshot
  (what a new chat starts from, mirrored in storage). Opening a chat (`features/chat/useChatSettings.ts`, once per chat when the
  chat has loaded and the model list has loaded or failed) copies the chat's saved model, modes, persona, preferences and sampling values over the
  active ones (`applyChat`); leaving the chat puts the defaults back (`resetToDefaults`). While a chat's values are active the
  setters change the active values only, so one chat's settings never become the defaults; a toggle changed in an open chat is
  sent with the next message and lasts for that visit. The file-system, browsing and code-execution toggles persist in
  `my_ai_modes`, user preferences in the `userPreferences` field of `my_ai_chat_defaults`. `enable_thinking` always follows the
  thinking profile (`lib/thinking.ts`: "none" is off). "Reset to model default" on temperature or top p lasts for the visit: the server keeps the
  saved value when a request omits it, so reopening the chat brings it back.
- **Current user:** `app/UserGate.tsx` loads `GET /api/me` before anything user-dependent renders (no retry on 401), records
  the user in `state/user-store.ts`, calls `initUserStorage` and `settings-store.hydrate()` (the only place that reads
  storage), then renders the app. A 401 shows "Your session has ended." with a Sign in again button (from the gate); a later 401 makes `RootLayout` show the "Your session has expired." dead end with a Reload button in place of the navigation and the page (the sphere, dialogs and toasts stay); a 403 shows a toast and still throws `ApiError`.
- **Logs and workspace pages:** which log is a segmented control, the app log's levels are filter chips, and the entries are a table on the computer (`ui-table` in its own scroll box, so a wide table scrolls sideways there and never the page) and ruled rows on the phone (both are in the page; `logs.css` shows one). A level is a light and a word. An entry opens with its disclosure button on the computer and by pressing the row on the phone (no chevron, no entry count). The filter is one 40 px line (the library's search box with a magnifier; the icon set has no funnel). On a phone Version history is a screen of its own: Back, not an X, closes it. A user who is not the administrator gets the "Not available" dead end. In Logs the levels (Info, Warning and Error on, Debug off) are chips on the Events and App logs; an entry that names no level always shows; Info has a word and no light; the table's From is the entry's source (its event, method or first value) and its chat is a link in the row. The workspace page is one reading column: a tile with the icon, the name, `N chats · M files`, New chat here and a More menu (Rename, Change icon and Delete workspace; delete says its files go, its chats stay and that it cannot be undone), then Chats and Files as boxed rows. A file row opens the file in a window that holds the shared file browser. The header has New chat here only while the workspace has anything in it, and an empty workspace is the empty state alone, with its one action.
- **Admin gating:** the UI hides what the server refuses for a user (`useIsAdmin()`): the Logs link and page, the System link, the
  admin-only parts of Settings (model loading, providers, agents, runner, git agent: GitHub token and allowed git commands), the Git agent toggle
  (a user's `gitMode` stays off) and the browser portal button. This is convenience only; the server enforces it.

## Conventions

- **Look:** the app follows the Console at Rest design system (rule book, shared values and reference demo in the design repository
  `console-at-rest`). Colours, lettering, corners, shadows, layers and speeds come only from `@archit342000/console-tokens` (the vendored package); spacing uses the named steps where one fits (the reference page's in-between sizes such as 6, 10 and 14px are not named yet and are written out). Load order in `main.tsx`:
  fonts, the package tokens, the package `styles.css` (the controls), then `ds/*` with `phone.css` after the screens; `<html>` carries `console-app`. Guards: `lib/design-tokens.test.ts` (no raw colours, corners, shadows, layers or
  speeds, in the app's sheets and the package's; `styles/` holds only `ds/` and `fonts.css`), `test/css-coverage.test.ts`, `test/inline-style.test.ts` and `test/wording.test.ts`
  (plain wording, one-character ellipsis). The typefaces (Sora, Instrument Sans, JetBrains Mono) are served by the app from `@fontsource-variable/*`.
- **Icons:** the app's icons draw the design system's starting set (rule book 2.6) from `components/icons/icon-paths.ts`; the workspace registry only adds the icons a workspace can be given.
- **Sizes:** phone up to 599px, tablet 600 to 1023px, computer from 1024px. Touch targets are 48px on a phone, 44px elsewhere.
- Every model's HTML goes through `renderMarkdown` (DOMPurify). Do not inject unsanitised HTML.
- The attachment `[System Note: ...]` the router appends to a user message is for the model: `src/lib/chat-model.ts` strips it from
  user bubbles and the edit box and shows its files as chips. The stored message keeps it.
- A reply's model label shows the legacy display name (`General Text (<model>)`, built from `/api/models/config` by
  `lib/model-options.ts`; the raw id until the config is loaded). Action rows, the Stopped notice and inline errors render inside the
  answer column. The files button is dimmed (still clickable) while the open chat has no files; links in answers use the accent
  colour in both themes. These last two differ from the legacy UI on purpose.
- **Layers:** `Modal` (small dialogs), `Window` (tool windows: browser, code run history, version history, thought process), `Sheet` and
  `Popover` (a menu is a sheet from the bottom on a phone). All handle Escape (top of the stack only), focus trap, focus restore and scroll
  lock. On a phone, Back closes the newest layer first (the package's back-layer helper, one history step shared by every open layer; the settings page
  is left out because it navigates with `replace`). Number inputs hide the native spinner. Log rows are expanded by a stable key (`rowKeys`);
  identical id-less rows are told apart by their order from the end, so when the oldest falls off the row limit the rest shift (known limit).
- **Awkward states:** loading shows `Skeleton` placeholders in the shape of what is coming; an empty list shows `EmptyState` (a dotted
  drawing, one line, one action); not found, gone, signed out, no access and a crash show the package's `DeadEnd` (`app/DeadEnds.tsx`, `app/UserGate.tsx`,
  `app/ErrorBoundary.tsx`; the session-ended screen and `BrokeScreen`, which `RouteError` also shows, draw their own sphere, the layout's being gone); offline is said in the composer.
- Generated files (`*.generated.ts`) come from `scripts/`. Do not edit them by hand.

## Streaming

`features/chat/stream-reducer.ts` mirrors the legacy read loop in `static/script.js`:
content and reasoning deltas, tool-call fragments merged by id, tool results attached to calls,
`event` deltas (activity labels, not answer text) and `__redact__` rolling back to the last snapshot.
Recorded fixtures live in `src/test/fixtures/stream/`.

A reply is one assistant turn: everything between two user messages is an ordered list of steps
(reasoning, text, tool call with its result, event; `Step` in `src/lib/chat-model.ts`). The live reducer and
`toTurns` (stored messages) build the same list, so the live row and the saved row have the same structure.
Sub-agent steps carry the agent name and sit after the tool call that started them. While a chat streams,
the live row replaces the persisted rows of the turn being generated. Retry and Delete act on the whole turn
(they delete its first stored message; the server removes the rest). Text steps are joined with a blank line.

A turn can wait for the user: the server repeats a `request_clarification` tool call (same id) once its callback is registered, and the
reducer keeps that as `LiveTurn.pendingRequest` without touching the step it repeats (a code-runner approval repeats the run's id).
`ClarificationPrompt` shows the question and options under the live reply; answering posts `/api/tools/clarification/response`, the
`tool_result` closes the request, Cancel stops the turn. A reload reattaches to the running turn and the replayed stream brings the
prompt back.
Starting a chat: `sendTurn` puts the new chat in the detail and list caches, starts the stream store and only then
calls the `navigate` callback, so the chat page mounts with data (no loading, error or not-found state) and the
sidebar lists the chat at once. The composer clears its text and files only when `sendTurn` accepts the turn
(`onAccepted`). One turn runs at a time: Stop shows only in the chat that is generating, and a send or Retry in
another chat is refused with a toast that says why. A chat page shows not-found for a 404 unless its own turn is
starting (the server creates the chat a moment after the page opens); other load errors show only when the chat
has no data. If creating a new chat fails, the typed text is lost and the page shows not-found with a way back.

After a turn: when a file-changing tool finishes (`lib/fs-tools.ts`), the stream consumer invalidates the files list
of the chat and, the first time in a turn and only in file-system mode, opens the files drawer. A chat the server marks
`resume_needed` shows a Resume/Dismiss banner (replacing the Retry button under the last message). A stopped reply is
not saved by the server, and its notice says so. While a reply streams it is rendered block by block
(`StreamingMarkdown`), so finished blocks keep their DOM; saved replies render in one pass. Blocks end at blank lines
outside code and math fences, so a loose list or a table with blank lines is drawn per block until the reply is saved. File links in a reply open
the file in the files drawer (`ui-store.openArtifact`), and the mermaid pop-out opens the diagram in a dialog.
The resume banner is per chat: while another chat generates, its Resume is refused with the busy toast. While a reply streams, each block is
rendered on its own, so a JSON-escaped `\n` in a one-line block can look different until the reply is saved.
A stopped reply's notice lives only in the open page: after a reload the reply is gone, as the server rolled it back.
The chat's model is saved as `last_model` with the first send and whenever it changes.

Stop, Retry and delete follow the server's state: `stopTurn` marks the store `stopping`, posts the stop request and aborts the stream; `consume` waits
for the stop request before it refetches the chat, so the screen never shows replies the server has since rolled back, and the composer shows a
disabled "Stopping" button and the stopped row's Retry is disabled until the store is idle. The live row and the Stopped/failed row are never drawn
together. A send or Retry refused as "a response is already in progress" within 3 seconds of a stop is repeated (5 attempts, 400 ms apart), because
the server only signals the old worker; a refusal that remains puts the stopped partial reply back and the composer puts the typed text and files
back (only into an empty box). `reattachTurn` makes the store busy only once a stream came back, so reopening a stopped chat never flashes Stop.
Deleting a chat (or discarding a temporary one) stops its turn first (`stopIfStreaming`). Limit: nothing on the server bounds how long a worker takes
to exit, so a slower exit still ends in the refusal toast with the reply and text kept. A stop request that never answers keeps the chat in "Stopping" until the browser gives up on it; a reload
recovers. A chat whose stop was answered a moment ago (or that has a stopped row) is not reattached to, even if the refetch still says it is running. Each repeated attempt after a stop uses one of the user's turns per minute (the server counts a request refused as "in progress"), so a repeat that fails 5 times costs 5; and a turn another tab starts during that short window is attached when the chat next refetches.

Settings is a full-screen page (`features/settings/SettingsPage.tsx`; the navigation and Files panels step aside while it is open), opened with `?settings=<part>` on whatever page is
underneath, so the chat stays mounted and its own settings are not reset (`/settings[/:section]` redirects there). Parts: Chat, Models, Providers,
Personas, Skills, Memory, Signed-in devices, Agents, System. A change saves by itself and the header's light says "Saved" (`lib/save-light.ts`); only list
items (personas, skills, memory, agents) and the GitHub token have a Save button. Outside a chat the Chat part edits the store's `defaults`
(`setDefaults`), so the next new chat starts from them; in an open chat it edits that chat's values. "Delete all chats" (any user, behind a
confirmation) stops a turn that is generating, deletes the caller's chats, discards a temporary chat and returns to the empty home page. The
GitHub token is write-only: sent once, never read back, shown only as "Configured" or "Not configured". Memory has a text search, a tag
filter and a sort; skills have a text search (client-side, `lib/list-filter.ts`).
Signed-in devices (`sections/DevicesSection.tsx`, section id `devices`) lists the caller's phones ("Signed in <date>", last used) with Sign out (after a confirmation); a phone signs in
on the phone itself, so the page has no add action and holds no secret (`docs/standards/security.md`). A forked chat's header links to its
original (`features/chat/ForkOrigin.tsx`): `GET /api/chats/<id>` returns `forked_from_id`, the original's chat id, because `forked_from` is a sync uuid.
Providers (admin) adds and edits providers, enables or disables them and their models, sets or removes a key, tests, refreshes models and edits each model's window and capabilities; a key is
write-only: held only in the form's state and sent in the key request. Every write to an existing provider goes through `useProviderWrite`, which holds the provider until the
list is read again. The model picker (`lib/model-options.ts`) groups by provider with window and capabilities; Load and Unload are llama.cpp only.

The thought box is a timeline: one box per assistant turn with its entries along a line in the order they happened: thoughts as plain text, each tool call as one row that folds open (status light, plain name, what it was asked; inside, what was sent and what came back), event dividers, and a box per sub-agent run holding that agent's own entries. Built by `lib/thought-timeline.ts` from the turn's steps, drawn by `ThoughtBox`, `TimelineEntry` and `ThoughtFullView` ("Open bigger": a window with every entry open). The header says "Thinking…" with the newest event or running tool for as long as the turn streams, and "Thought process" after. Whether a box is open is kept in `state/thought-store.ts` by `chatId:ordinal` (the number of user turns up to the one it answers), so it stays open when the live reply is replaced by the saved one; deleting a turn forgets the chat's open boxes. A turn with nothing to show has no box. The retry notice is fixed text with a spinner; the server's message is not shown.

## Phones

Phone rules (599px and below) live in `src/styles/ds/phone.css` and beside each screen's own rules, and are checked at 390px by
`e2e/mobile-layout.spec.ts` (the `phone` Playwright project). The side panel becomes an opaque drawer that starts closed and closes when
a layer opens; menus open as sheets from the bottom; windows, the files panel and the settings page take the whole screen with opaque
backgrounds; every control is at least 48px. Toasts sit above the composer (`--composer-h`).

The viewport meta (`index.html`) is `interactive-widget=resizes-content` (the layout resizes with the on-screen keyboard
where the browser supports it), `maximum-scale=1.0, user-scalable=no` and `viewport-fit=cover`. Where the keyboard only overlays the page
(iOS Safari), `useKeyboardOffset` raises the composer by the covered height and publishes it as `--keyboard-offset` on `<html>`; the
transcript pads its bottom by it and `useAutoFollow` scrolls a pinned reader to the end again when the window or visual viewport
resizes. `usePlatformClass` (called by `RootLayout`) adds `is-ios` to `<html>` on iOS and iPadOS and blocks
touches that start outside a scroll area (`SCROLL_AREAS` in the package's scroll-lock helper) so the page cannot rubber-band. The phone Playwright
project simulates the keyboard by shrinking `visualViewport.height` (`e2e/mobile-keyboard.spec.ts`).

## Files panel

One browser (`features/artifacts/FileBrowser.tsx`: heads, tree, search, editor, preview, run output) is used beside a chat
(`ArtifactDrawer`, an `<aside aria-label="Files">`), on the workspace page and full screen. `ArtifactPanel` moves the same DOM box between
those places, so the open file, undo history, scroll positions and width survive. From 1024px the drawer is a third panel of the frame beside the chat
(its width is `--artifact-width`), so `main` narrows; on a tablet it overlays; on a phone it takes the screen. Edits save by themselves after a short
pause (`useAutoSave`); switching file or closing saves first and stays put if that fails, so there is no "discard changes?" prompt. File
actions: Rename, Move (a place picker), Download, Copy, New file or folder, Delete (the server only removes an empty folder; a file read
from disk cannot be renamed or moved). Version history is a two-pane window: pick a version, see it or its difference from the current one,
restore after a confirmation (Restore is the main button, in the window's foot with Compare with current; the versions are the library's `Rows`, newest first, the newest earlier one picked at first; on a phone the list comes first and the picked version opens on a press of it or of Compare). The browser draws its own heads: the list's (Files, +, close) and the file's (back, name, close); Code / Preview is offered for every file (the preview of code is the text in a code block); a row shows only its name and a light for a file that waits, and its More menu appears on hover, focus or when it is the open file (it is also on a right-click). A file the research agent has put up for a go-ahead carries an amber light in the list; its go-ahead bar sits at the foot of the file (a light, one sentence, Approve as the one main button, Suggest changes beside it). Run output sits under the editor: a light and a word (Running, Passed, Errors, Timed out), how long the run took and the output in mono. The run service answers with text only, so Errors is an answer that starts with `Error:` (or a failed request) and Timed out one of those that says it timed out. Run and version history need a chat: for a file opened in a workspace they are shown switched off, with the reason.

## Known gaps

- Per-agent renderers (research, browsing) do not exist; sub-agent steps show as a labelled group of entries.
- The code-execution WebSocket (live runs) is not wired; history is read-only.
- File search matches names, and text only in files opened so far (the server has no content search).
- Workspace page: a chat or file is a row you press (no middle-click open in a new tab). A chat row says its day and message count (`message_count` in the chat list); a file row says the chat it was made from and its size (`source_chat_id`, `file_size` in the file list). A file made on the workspace page, or before the column existed, has no source chat, so its line is the size alone. Logs has no library table piece (it uses `ui-table`), and keeps the App log the hand-off leaves out. Library open items (1.7.1, not patched): the dead end's title is 24 px in the muted text colour where the drawings have 18 px in the ink colour; `SearchBox` is the composer box (56 px, with a shadow) with a magnifier where the Logs drawing has a one-line box with a funnel; the library has no table piece; its `SegmentedControl` keeps its options in a row where the phone drawings stack them.
- Run output reads Timed out from the text of an error (the run service sends text only). Go home is a main button as drawn; rule book 7.13 allows a quiet one. The amber light in the Files list follows the file's type, the go-ahead bar the live question, so after a reload the light can show until the list is read again.
- The previous vanilla UI in `static/` (served at `/legacy/`) keeps its old look until it is removed (`docs/release.md`).
