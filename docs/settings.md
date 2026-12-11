# Settings

The settings page (`frontend/src/features/settings/`). Layout and phone rules follow the Console at Rest rule book (5.3, 5.5, 7.7, 7.8).

## The page

- A full-screen page over the content panel (`SettingsPage` wraps `SettingsFrame` in `LeaveGuardProvider`; the navigation and Files panels step aside while it is open). It opens over whatever page is underneath, so a chat stays mounted and keeps its own settings. `/settings[/:section]` redirects to it.
- Nine parts, in order: Chat, Models, Providers, Personas, Skills, Memory, Signed-in devices, Agents, System (`settings-nav.ts`). Models, Providers and Agents are the administrator's: the server refuses process-wide settings from anyone else, and their data is never asked for.
- One line of help sits at the top: "Changes are kept straight away. Only a new or edited list item needs Save."
- A change saves by itself and the light in the header says Saving, then Saved (`lib/save-light.ts`); a failed one reads Not saved, and the message beside it says what happened and what to do (`failedSave`).
- Outside a chat the Chat part edits the store's `defaults` (`setDefaults`), so the next new chat starts from them; in an open chat it edits that chat's values.

## The address

`?settings=<part>` opens a part; `?settings=list` opens the list of parts. On a computer `list` shows the page at Chat. `useOpenSettings('list')` (the sidebar's Settings button, `/settings`) asks for the list on a phone and Chat on a computer.

## A computer

The list of parts sits beside one scrolling column that holds every part, the two centred together as one block. The list follows the scrolling, and a click scrolls to a part.

## A phone

- Settings opens on the list of the parts (rows, no tabs). A row opens that part as a screen of its own: its name in the top bar, Back to the list. Only that part is mounted.
- Opening a part from the list adds one history step (state `settingsFromList`), so Back, the browser's Back and the system's Back return to the list. A part reached by address, by the sidebar's System button or by the composer's skills link goes to the list by replacing the address. Escape goes from a part to the list, and from the list leaves Settings.
- A part's own heading stays for assistive tech but is hidden: the top bar carries the name. On a phone the top bar is the drawn one: an icon-only Back (still named Back), the name beside it, a plain line under it and no dotted rule, and a part carries no lead sentence (the signed-in devices keep theirs, as drawn). A computer keeps the Back word and the dotted rule.
- Inside a part, a small heading (a typewriter label, grey also for Danger zone) has no rule after it, and the rows of a boxed group run together with no hairline between them, as drawn. On a phone a list with filters puts its search box and a short New (the noun stays for assistive tech) on one line, and the two filters hug their text under it.
- On a phone a form or the speed test is a screen of its own inside its part: the top bar names it (Edit persona, New skill, Speed test), Back and Escape close it (asking first when a form holds changes) and the part's list steps aside. A part registers it with `useSubScreen`; the frame owns the title and Back. It is not in the address: a reload returns to the part, and the browser's Back leaves the part (and ends a running speed test, as does turning the device or resizing across the phone width: the layouts are separate trees). A computer keeps the form under the list and the speed test in the column.

## Lists (Personas, Skills, Memory)

- `CrudList` draws boxed rows. A persona or skill row opens its form when pressed (an arrow at its end; no pencil, no bin): in place under the list on a computer, as its own screen on a phone. The form is the one place where a list item is saved with Save (the GitHub token has its own Save token button): Delete apart on the left, Cancel and Save on the right. Delete asks first in a pop-up. A failed save is a red notice above the buttons.
- A memory row is one truncated line with a "Saved <day month>" line under it (the year too when it is not this year), its tag and one bin: its text opens the form (there is no pencil) and the bin turns the row into the question (`ConfirmRow`), with no pop-up. A memory can still be added and edited through the form.
- Reset memory and Delete all chats sit under Danger zone as outline buttons and ask first in a pop-up that says what goes and that it cannot be undone. (The rule book keeps the filled red for the pop-up or the row that became the question.)

## Leaving a changed form

`LeaveGuardProvider` holds whether any form has changes (each form reports through `setDirty`; `CrudList` clears it whenever its form closes) and one question, "Discard your changes?".

- Cancel, New and another row ask through `ask`.
- A computer: the router's `useBlocker` stops every move while a form is changed, including the browser's Back and forward.
- A phone: a sticky back layer (`pushBackLayer`) turns the system's Back into the question; Discard changes lets go of the layer, waits for its history step to settle, then moves. The layout keeps the viewport it had while a form is changed, so a resize cannot unmount the form or switch the mechanism.
- A reload or closed tab gets only the browser's own prompt (`beforeunload`).

## Parts that have their own notes

- Agents: the GitHub token is write-only (sent once, never read back); "Token saved" is a brief message.
- Chat: Temperature and Top P are sliders; until one is moved the model's own setting is used, and "Use the model's own" puts it back.
- Speed test (in Models; on a phone a row opens it as its own screen, `SpeedTestEntry`): a plain number box for how far to fill the model's memory, one main button (Run, then Stop), a bar, three figures and the library's line chart; Run asks first because it unloads the model in use; only models on this server are offered.
- Memory has a text search, a tag filter and a sort; skills have a text search (`lib/list-filter.ts`).
- Signed-in devices (`sections/DevicesSection.tsx`) lists the caller's phones as boxed rows (the device icon, the name, when it signed in and was last used as short times, `lib/format-time.ts` `whenLabel`). Sign out turns that row into the question (`ConfirmRow`), with no pop-up; only one row asks at a time (pressing another row's Sign out moves the question there; while a sign-out runs the others are off). The lead line stays on a phone too; with no devices the empty state stands alone, without it. A signed-out phone keeps its row, muted, with a tag and no button. The part's icon is `device` in the app's icon registry (the library's `phone` drawing; the app's own `phone` is the workspace handset). A phone signs in on the phone itself, so there is no add action and no secret (`docs/standards/security.md`).
- Providers (admin) adds and edits providers, enables or disables them and their models, sets or removes a key, tests, refreshes models and edits each model's window and capabilities; a key is write-only. Every write to an existing provider goes through `useProviderWrite`, which holds the provider until the list is read again. The model picker (`lib/model-options.ts`) groups by provider with window and capabilities; Load and Unload are llama.cpp only.
