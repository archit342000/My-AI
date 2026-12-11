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
- A part's own heading stays for assistive tech but is hidden: the top bar carries the name. On a phone the top bar is the drawn one: an icon-only Back (still named Back), the name beside it, a plain line under it and no dotted rule, and a part carries no lead sentence (Providers keeps its own on the list, as drawn). The Saving/Saved light is left out of the top bar while it carries a part's icon action (a provider's Edit). A computer keeps the Back word and the dotted rule.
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
- A phone: a sticky back layer (`pushBackLayer`) turns the system's Back into the question; Discard changes lets go of the layer, waits for its history step to settle, then moves.
- A form that closes itself (Save, or Cancel after Discard) moves through `guard.proceed(source, move)`: its changes are cleared first (the router's blocker reads a ref, so the move is not held back), on a phone the layer is released and settles before the move, and `guard.moving` keeps other moves out and the form's controls off until it has run. Only the provider forms use it. The layout keeps the viewport it had while a form is changed, so a resize cannot unmount the form or switch the mechanism.
- A reload or closed tab gets only the browser's own prompt (`beforeunload`).

## Parts that have their own notes

- Agents: the GitHub token is write-only (sent once, never read back); "Token saved" is a brief message.
- Chat: Temperature and Top P are sliders; until one is moved the model's own setting is used, and "Use the model's own" puts it back.
- Speed test (in Models; the Speed test button beside the search opens it: in the column on a computer, as its own screen on a phone, `SpeedTestScreen`): a plain number box for how far to fill the model's memory, one main button (Run, then Stop), a bar, three figures and the library's line chart; Run asks first because it unloads the model in use; only models on this server are offered.
- Memory has a text search, a tag filter and a sort; skills have a text search (`lib/list-filter.ts`).
- Signed-in devices (`sections/DevicesSection.tsx`) lists the caller's phones with Sign out (after a confirmation); a phone signs in on the phone itself, so there is no add action and no secret (`docs/standards/security.md`).
- Models (admin, `sections/ModelsSection.tsx`) is grouped by provider, the server's own models first, each group under a typewriter label (`groupModels` in `lib/model-options.ts`). A model on this server keeps Load and Unload (full-size buttons on a phone); a provider's model has a light, Available, and a second line of what is known. Search matches a model or a provider; the last row opens Providers. Search is always there (the drawing shows it on every list), and the context window of a model is a text box with a numeric keyboard (`parseContextWindow` accepts a whole number or nothing). The Speed test is a button beside the search: on a computer it opens the panel under the search row, on a phone it opens the Speed test screen (`SpeedTestScreen`, the drawing's set-speed). Groups follow the server's listing order, a group's note sits at the right of its heading line, and the heading has no tick rule (`SubHead` takes `end` and `rule`).
- Providers (admin) is a list of rows (`ProviderList`) that opens a provider's page (`ProviderPage`); New provider and Edit provider (`ProviderForm`) open the same way. Which one is open is in the address: `?settings=providers&provider=<id>` (a page), `&form=edit` (its edit form), `?settings=providers&form=new` (the new form; `settings-nav.ts`, `useProviderRoute`). On a computer each replaces the list inside the Providers part under a trail (`Crumbs`, `ProviderTrail`) and the address is replaced (Back and Escape there leave Settings, as on every part; the trail goes up); on a phone each is a screen of its own, one history step deeper, with its name and, on a page, Edit provider as an icon in the top bar (`usePartHead`), and Back and Escape go up one level before they go to the list of parts. The help line ("Where models come from...") is the list's only: a provider's page and the forms open without it. A provider's page shows Enabled, Address and Key as facts in one box (on a phone the address sits under its label; the server's own provider says "Set by the server") (a stored key is never shown: Set, or the plain word None, which is not a warning), Test connection and Refresh models with their result as a notice (the server's own fixed sentence, Try again on a failure), and each model as a fold-open box whose changes apply at once. A model that a refresh just added (the `added` ids of the refresh answer) carries a New tag until the page is left. The server's own llama.cpp provider has no Key and no Refresh models, its address is not shown, and its form holds the name only. Every write to an existing provider goes through `useProviderWrite`, which holds the provider until the list is read again. The model picker (`lib/model-options.ts`) groups by provider with window and capabilities; Load and Unload are llama.cpp only. The test and refresh results say "The address looks wrong. Check it and try again." and "The key is missing or cannot be read. Set it again." (this page is the administrator's); a chat that fails for the same reasons still says "Ask an admin".
- Context window is a text box with a numeric keyboard, not a number box, on purpose: a number box cannot hold a wrong entry for the message under it and keep the old value. Open items: the library has no secret box with a show-what-I-type eye (the key box is a password box), its `Notice` puts Try again beside the text where the drawing puts it under the text on a phone, and its `ConfirmDialog` is a dialog where the drawing has a bottom sheet with the red button full width; the lock on Kind (edit form) is drawn by the app around a disabled box.
