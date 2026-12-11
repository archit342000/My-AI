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
| `public/` | Files copied as-is to the `dist/` root: `theme-init.js` (loaded before the app) and the seven icon files (`frontend/README.md`, "The icon and the mark") |
| `src/state/` | Zustand stores: UI, settings, stream, modal, current user |
| `src/styles/` | `fonts.css`, and `ds/` (the app's own sheets, one per area: frame, home, chat, content, files, workspace, settings, logs, tools, layers, phone, dev). Values and the controls' styles come from the packages |
| `scripts/` | Generators for icon and tool-label data from `static/js/` |
| `vendor/` | The three Console at Rest packages as tarballs (`frontend/README.md` says how to take a new version) |

## State

- **Sidebar:** its width and collapsed state are device preferences (`my_ai_sidebar_width`, `my_ai_sidebar_collapsed`, kept by `ui-store`,
  global on purpose like the theme and `my_ai_artifact_width`, not per user). On a phone the drawer always starts closed and opening it is not
  remembered. On a tablet (600 to 1023) the panel starts as the slim rail until the person chooses (rule book 5.1); a stored choice wins on a tablet and a computer. `useSidebarResize` drives the handle (drag and arrow keys) and keeps `--sidebar-width` at the sidebar's real width. Deliberate
  differences from legacy: the signed-in email row in the footer (multi-user), a Logs link that is an in-app `NavLink`, and a files section on
  the workspace page that is always shown (one "Files" section; the `workspace/` level the server names as the list's `root` is hidden there, and every node keeps its full path).
- **Staged files:** `state/attachment-store.ts` keeps the files staged for sending per chat (the open chat's id, the temporary chat's id,
  or a draft id for the next new chat), so a chip only shows in the chat it was uploaded for. Files staged for a new chat that is never
  sent are deleted when the user presses New Chat, leaves the landing page, discards a temporary chat (the server marks it on its first send, hides it from the lists until saved and removes it after a day) or closes the page
  (`features/composer/draft-cleanup.ts`, `useDraftCleanup`); a draft in an existing chat is kept. Files can be picked, dropped on the
  page area or pasted; `/new` and `/temp` start a new or a temporary chat, `/help` opens a list of commands and skills.
- **Message box:** the composer's box is the library's `MessageBox` (two rows: the words, then Attach, the Tools button, a chip for each tool that is on, a chip for each staged file, and Send, which becomes Stop in the same place while a reply is written). The composer keeps its own logic (uploads, drafts, slash list, drop zone, keyboard offset). Known losses against the old box, both open items for the design repository: a message of staged files with no words cannot be sent (the piece treats empty words as nothing to send), and Stop cannot be switched off or relabelled "Stopping" while the server is stopping (that state is said by the header light). The text area takes no attributes, so the slash list's combobox wiring is put on it by an effect. A temporary chat's note and the offline and no-model notices dock above the box.
- **Theme:** `public/theme-init.js` (loaded from `index.html` before the app) sets the `dark` class, `data-theme` and `data-glass` on `<html>` from `my_ai_theme_mode`, `my_ai_glass_mode`, the OS setting and whether the browser can blur, before first paint; `useThemeSync` keeps them in step after mount. A unit test keeps the script in step with `resolveDark` and `resolveGlass`. It tolerates blocked storage and missing APIs on purpose: it runs before the app and must never stop the page from loading. `data-theme` is always explicit and is what every sheet reads (the `dark` class is still set but no style reads it). Panels: `glassMode` is `auto`, `frosted` or `solid`; `auto` is solid only where blur is unsupported, and solid removes every `backdrop-filter`. Less motion: `tokens.css` removes all CSS animation and the library's sphere draws one still frame. Only `html` carries the page colour: a `body` background would paint above the fixed sphere.
- **Sphere:** the library's `Sphere` is mounted once in `RootLayout` (and beside `RouteError` and the `UserGate` dead end, which replace it). A screen says how strongly it shows with `useSphereDim('open' | 'read')` (`data-dim` on `<html>`, `read` from `index.html` until one says otherwise); `OnSphere` tells it where bare words are so the dots give way (the greeting, dead ends, and the header through `OnOpenSphere` on an open screen). `rippleSphere` and `setSphereBusy` come from `@archit342000/console-sphere`. It rests 2.5 s after the last touch. The end-to-end check counts lit canvas pixels in the box of every bare thing: zero.
- **Server state:** TanStack Query. Query keys live in `api/chats.ts`, `api/settings.ts`, `api/devices.ts` and `api/filesystem.ts`.
- **UI state:** Zustand. Stream state (`state/stream-store.ts`) holds the in-flight turn.
- **Browser state:** `localStorage` keys keep the legacy names and formats (`my_ai_selected_model`,
  `my_ai_sampling_params`, ...). Do not rename them. (`chatWorkspaces`, which remembered which workspaces were folded open in the panel, is retired: the panel no longer folds, so nothing reads it and browsers keep the unused value.) They are per user: every read and write goes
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
- A reply has no label above it (as drawn): which model wrote it, and when, is text for a screen reader only (`.visually-hidden`, the legacy display
  name from `lib/model-options.ts`). Action rows, the Stopped notice and inline errors render inside the answer column. The files button is a plain control (no fill) with muted words while the open chat has no files (still clickable; never dimmed with opacity); links in answers use the accent
  colour in both themes. These last two differ from the legacy UI on purpose.
- **Layers:** `Modal` (small dialogs), `Window` (tool windows: browser, code run history, version history), `Sheet` and
  `Popover` (a menu is a sheet from the bottom on a phone). All handle Escape (top of the stack only), focus trap, focus restore and scroll
  lock. On a phone, Back closes the newest layer first (the package's back-layer helper, one history step shared by every open layer; the settings page
  is left out: a part opened from its list adds one step of its own, and a changed form holds a layer, see `docs/settings.md`). Number inputs hide the native spinner. Log rows are expanded by a stable key (`rowKeys`);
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
`ClarificationPrompt` shows the question and options as a card docked above the message box (not in the thread); answering posts `/api/tools/clarification/response`, the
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
A stopped reply's notice (its **Try again** waits until the store is idle) lives only in the open page: after a reload the reply is gone, as the server rolled it back.
The chat's model is saved as `last_model` with the first send and whenever it changes.

Stop, Try again and delete follow the server's state: `stopTurn` marks the store `stopping`, posts the stop request and aborts the stream; `consume` waits
for the stop request before it refetches the chat, so the screen never shows replies the server has since rolled back, and the composer's Stop stays in its place (the library message box cannot disable it; a second press is ignored by `stopTurn` while the store says stopping) and the stopped row's Try again is disabled until the store is idle. The live row and the Stopped/failed row are never drawn
together. A send or Try again refused as "a response is already in progress" within 3 seconds of a stop is repeated (5 attempts, 400 ms apart), because
the server only signals the old worker; a refusal that remains puts the stopped partial reply back and the composer puts the typed text and files
back (only into an empty box). `reattachTurn` makes the store busy only once a stream came back, so reopening a stopped chat never flashes Stop.
Deleting a chat (or discarding a temporary one) stops its turn first (`stopIfStreaming`). Limit: nothing on the server bounds how long a worker takes
to exit, so a slower exit still ends in the refusal toast with the reply and text kept. A stop request that never answers keeps the chat in "Stopping" until the browser gives up on it; a reload
recovers. A chat whose stop was answered a moment ago (or that has a stopped row) is not reattached to, even if the refetch still says it is running. Each repeated attempt after a stop uses one of the user's turns per minute (the server counts a request refused as "in progress"), so a repeat that fails 5 times costs 5; and a turn another tab starts during that short window is attached when the chat next refetches.

Settings is a full-screen page opened with `?settings=<part>` (or `?settings=list`, the phone's list of parts) over whatever page is underneath, so the chat stays mounted and its own
settings are not reset. How the page is laid out, how a phone moves between the list and a part, what each part holds and how leaving a changed form asks first are in `docs/settings.md`.
A forked chat starts with a notice (`features/chat/ForkOrigin.tsx`, passed to `MessageList` as `lead`, so it scrolls with the conversation) and a button to the original: `GET /api/chats/<id>` returns `forked_from_id`, the original's chat id (null once it is deleted, then no button), because `forked_from` is a sync uuid.

The thought box is a timeline: one box per assistant turn with its entries along a line in the order they happened: thoughts as plain text, each tool call as one row that folds open (status light, plain name, what it was asked; inside, what was sent and what came back), event dividers, and a box per sub-agent run holding that agent's own entries. Built by `lib/thought-timeline.ts` from the turn's steps, drawn inside the library's `ThoughtProcess` (shut to begin with) by `ThoughtBox`, `TimelineEntry` and `ThoughtFullView` (the steps ticked in order). The header says "Thinking…" with the working dots and the newest event or running tool for as long as the turn streams, and "Thought process", how many tools were used and how long the turn took (`Turn.tookSeconds`, from the duration stored on its last row; none while it streams) after. "Open bigger" is a small window on a computer and a full-screen layer on a phone; each step shows how long its call took (`Step.seconds`, from the stored tool row or the live result) and a question put to the person is its first kind of step, "Asked: …" (not counted as a tool). Whether a box is open is kept in `state/thought-store.ts` by `chatId:ordinal` (the number of user turns up to the one it answers), so it stays open when the live reply is replaced by the saved one; deleting a turn forgets the chat's open boxes. A turn with nothing to show has no box. The retry notice is fixed text with a spinner; the server's message is not shown. A failed reply is a red `Notice` where the reply would have been (what happened, **Try again** while the store is idle) with what arrived muted and a line saying it is not saved; a message still being sent is muted words with the working dots. What an answer cited is folded under it as the library's `Sources` (stored `sources` collection; a live reply shows none until it is saved). The assistant's question is a card docked above the message box (`ClarificationPrompt`, rendered by `Composer`), not part of the thread. `src/test/opacity.test.ts` fails on any `opacity` between 0 and 1 in the app's sheets except the listed movements.

## Phones

Phone rules (599px and below) live in `src/styles/ds/phone.css` and beside each screen's own rules, and are checked at 390px by
`e2e/mobile-layout.spec.ts` (the `phone` Playwright project). The navigation panel is the library's `Drawer` (the same content, rendered by `Sidebar` into the drawer instead of the `<aside>`; solid, closed to begin with). Escape, Back and the veil close it, and it closes before anything it opens (a menu, a dialog, Settings): its focus trap would otherwise pull Tab back, and the menu and dialogs of a chat live in `ChatMenuProvider` (mounted in `RootLayout`), not inside the drawer, so they stay when it closes. The same menu opens from the list and from the chat header's `ChatMenuButton` (right-aligned under the button): Rename, Move to a workspace (a submenu; left out while there is no workspace to move to), Move to a new workspace, a rule, Delete last in red, which asks first. The Tools menu is a `Popover` above the box on a computer and the library's `Sheet` on a phone. Menus open as sheets from the bottom; windows,
the files panel and the settings page take the whole screen with opaque backgrounds; every control is at least 48px. Toasts sit above the composer (`--composer-h`).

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

## Design rework (MA-144 part 5)

The screens were put beside the hand-off drawings and brought to them. What is app-owned and what is not: **Frame.** The panel is one flat list (`Sidebar`, `RecentChats`): New chat and Temporary chat rows, Workspaces (a row each with its icon and how many chats it holds; a press opens its page, there is no in-panel folding; "New workspace" is the plus at the end of the label, and an icon row in the rail), then chats by day, each with a chat icon and no time; Logs and Settings at the foot. The place you are in takes the blue tint. The open panel is 237 wide with 40 px between rows; its Workspaces plus shows when the list is hovered or focused (always on a phone). On a phone the top bar is 56 tall with a plain rule, not the dotted one. There is no System row (it is the last part of Settings, where who is signed in is also said) and no e-mail line. The header has the title at the left; the status light, a text Files button (an icon on a phone) and the chat's menu at the right (`PageActions` puts a page's own buttons there). On the greeting the status light stands above the words (`HomePage`), and on a phone's chat top bar it is left out. **Solid layers.** `styles/ds/layers.css` lays `--pop` over the page colour for menus, sheets, the drawer, dialogs, tips and toasts, because the token is nearly but not fully opaque and the page showed through. **Home.** On a computer the greeting and the box stand together in the middle; the greeting is 44 (the rule book's smallest) with a second line of 18; offline the second line reads "Your chats are still here to read." Send is solid blue while the box is empty and goes off only when sending cannot happen (`.input-container--send-off`). **Conversation.** A citation `[[n]]` is a small numbered chip (marked extension in `lib/markdown/renderer.ts`). The question card has an amber light and the label in capitals, the first option picked, the options side by side where there is room, and a custom response box always shown. A chat that opens with little more than a screen of text rests at its start (as drawn) until the person scrolls or sends, a long one opens at its end (`useAutoFollow`). The thought box counts the question put to the person as a tool, and folds behind its "Open bigger" window. A run card prints its output straight on the card under the label Output (an error too), with no language or time line to the eye; the browser window has no hint under the screen. A reply that waits for an answer is a folded "Thought process" (not "Thinking…"); while it runs, the head shows the newest activity with its detail and how long it has been going. "Open bigger" is a small window: the steps ticked in order, the answer last, a note, Close. A temporary chat is a page titled "Temporary chat" with the empty state, not the greeting. The interrupted-chat banner is amber and the first thing in the column; a failed reply's notice says what happened in bold, what to do and that the partial reply is not saved, and no toast repeats it. **Layers.** The Tools menu lists Browsing, Research, Files (then Git and Code where the person has them) with a picture each and no descriptions, a plain rule, then Open browser portal, Code execution history and Commands and skills. Commands and skills is a small pop-up (a sheet on a phone) with the one line first and ruled rows with the command in mono. The browser window and the code run history are small windows with a Close button; a run is a flat card with a light and Passed, Errors or Timed out. **Not done, library or design.** The library's `Modal` carries a close cross (and `ConfirmDialog` an outlined "Cancel", so the app's Stop this reply? is its own `Modal`); `Window` has the cross and the dotted rule, and its steps mark the running one with a dot where the drawing has the working dots; `Notice` offers only an outlined action and a cross, so the interrupted-chat notice holds its own Dismiss and Resume; an unchecked `Toggle` has a darker track; Stop is a filled square where the drawing outlines it. `--pop` should be opaque. These are open items for the design repo. `/new` and `/temp` are slash commands (see Composer). User messages keep Copy, Edit and Delete (the chat pattern lists them; the drawing leaves them out).

## Known gaps

- Per-agent renderers (research, browsing) do not exist; sub-agent steps show as a labelled group of entries.
- The code-execution WebSocket (live runs) is not wired; history is read-only.
- File search matches names, and text only in files opened so far (the server has no content search).
- Workspace page: a chat or file is a row you press (no middle-click open in a new tab). A chat row says its day and message count (`message_count` in the chat list); a file row says the chat it was made from and its size (`source_chat_id`, `file_size` in the file list). A file made on the workspace page, or before the column existed, has no source chat, so its line is the size alone. Logs has no library table piece (it uses `ui-table`), and keeps the App log the hand-off leaves out. Library open items (1.7.1, not patched): the dead end's title is 24 px in the muted text colour where the drawings have 18 px in the ink colour; `SearchBox` is the composer box (56 px, with a shadow) with a magnifier where the Logs drawing has a one-line box with a funnel; the library has no table piece; its `SegmentedControl` keeps its options in a row where the phone drawings stack them.
- Run output reads Timed out from the text of an error (the run service sends text only). Go home is a main button as drawn; rule book 7.13 allows a quiet one. The amber light in the Files list follows the file's type, the go-ahead bar the live question, so after a reload the light can show until the list is read again.
- The previous vanilla UI in `static/` (served at `/legacy/`) keeps its old look until it is removed (`docs/release.md`).
