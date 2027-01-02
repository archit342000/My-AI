# Ticket actions

Read `jira.md` first for fields, formats and failed writes.

Arguments may give the action and a key (`MA-12` or just `12`). With no arguments, run `list`. Resolve the repo and project first ("Projects and fields").

### create `[epic] <title or description> [epic:<KEY>]`
1. Fill the Description (and the Acceptance Criteria field if the user gave or implied criteria) from what the user said. Ask only if the title is missing.
2. `create epic <title>` creates an `Epic`; it cannot take `epic:<KEY>`, so refuse that combination. `epic:<KEY>` (or "under/in epic <KEY>") sets `parent`; the key must be an existing epic. If that epic is `Done`, ask before adding to it. Otherwise create a normal issue (`issueType: "Story"`) with no parent.
3. `createJiraIssue` with `projectKey`, `issueType`, `summary`, `description`, `contentFormat: "markdown"`, `parent` if any, and the text fields in `additional_fields`. It starts in `To Do`. Add a `## Log` comment (`- YYYY-MM-DD: created`; for a child also a line on the epic: `- YYYY-MM-DD: added MA-21`). Report the key and the issue URL (`https://archit342000.atlassian.net/browse/<KEY>`).

### list `[status]`
JQL over the current project: `project = <KEY> AND statusCategory != Done ORDER BY key ASC` (`list all` / `list done` drop or invert the `statusCategory` clause; `list epics` adds `issuetype = Epic`; `list epic <KEY>` uses `parent = <KEY>`). Print one line each: `KEY  status  summary`, with a `[blocked by X, Y]` suffix when a blocker is not `Done` (the linked issue's status is in the search result), an `[epic 3/12 done]` suffix on epics, and an `(epic X)` suffix on tickets that have one. Order: `In Progress` first, then `To Do`, then `Done`, lowest number first within each group (numeric). Hide `Done` unless asked. If there are no tickets, say so in one line.

### show `<KEY>`
Read the whole issue and its comments ("Reading a ticket") and print it, section by section in the old order (Description, Acceptance criteria, Plan including any `## Plan (part k of N)` comments, Implementation notes including any part comments, Verification, Review history, Log). Under the title list its links with each linked issue's status and summary, and its parent epic. For an epic also list its children (`KEY  status  summary`, same order as `list`, including `Done`), the progress count, and the `blocks` links between them.

### start `<KEY>`
Read the claims first (`ownership.md`): a ticket another tool or a working team holds is not started. If a blocker is not `Done`, name it. With a branch of its own the ticket can be built on that; without one ask before starting. The team's lead decides this by `batch-autopilot`. Mention `conflicts_with` tickets that are `In Progress`. Then transition to `In Progress` (`transitionJiraIssue`, transition id `21`), add a Log line, and read the whole ticket so its context (plan, notes, review history) drives the work. Summarise where the work stands and what is next. If the ticket's epic is `To Do`, move the epic to `In Progress` with a Log line. For an epic, set its status and summarise progress and the next wave of children (as `order epic`); do not change the children's statuses. Do not start implementing unless asked.

### update `<KEY> <what>`
Edit the relevant part: add criteria, record a plan or decision, append verification results, or log a review round ("How a ticket is stored"). Append to history sections rather than rewriting them. Epics use their Description sections (Scope, Acceptance criteria, Breakdown, Notes) and the Log; implementation, verification and review content belongs in a child, so ask which one.

### close `<KEY>`
Check the acceptance criteria and mention any that are not ticked. Transition to `Done` (transition id `41`) and add a Log line. Then list the tickets this one blocks that have no remaining unfinished blockers; they are now unblocked. If it has an epic, report the epic's progress and, when every child is `Done`, suggest closing the epic. For an epic, list children that are not `Done` and unchecked epic criteria, and ask before closing if there are any.

Transition ids in these projects are `11` To Do, `21` In Progress, `41` Done; `31` In Review only when Archit asks. If a transition fails, read the valid ones with `listJiraIssueTransitions`.

### link `<KEY> <type> <KEY> [reason]`
Add a link of `<type>` (`blocks`, `blocked-by`, `conflicts-with`, `relates-to`, `split-from`, `split-into`; underscores accepted) following "Links". `<KEY> blocks <KEY2>` reads left to right: the first blocks the second. Several targets may be given (`link 24 blocked-by 10 6`). Report what was written.

### unlink `<KEY> <type> <KEY>`
The connector cannot delete links (see "Links"). Say whether the link exists and tell the user how to remove it in Jira.

### order `[KEYS | all | epic <KEY>]`
Plan the order of work for the given tickets, or all tickets that are not `Done` (the default). `epic <KEY>` uses that epic's unfinished children. Epics themselves are never placed in waves; an epic key in the given keys is reported and skipped (suggest `order epic <KEY>`). Blockers outside the set are kept only when they are not `Done`, and are shown as external.
1. Build the `Blocks` graph among unfinished tickets (one search for the set, reading `issuelinks`). If there is a cycle, report it and stop.
2. Group the tickets into waves (topological layers). Wave 1 is every ticket whose blockers are all `Done`. Wave N is every ticket whose blockers are all in earlier waves or `Done`.
3. Print each wave as one line: `Wave N: KEY summary, KEY summary, ...`. Tickets in the same wave can be developed in parallel.
4. Under each wave, list the `conflicts_with` pairs inside it (from the Log lines): `MA-5 / MA-11 conflict: develop in parallel, merge one then rebase the other`. Suggest the merge order (fewer conflicts first, then lower number).
5. End with the tickets that are `In Progress` and any blocked by tickets outside the set.
`order` only reads; it never changes tickets.

### epic `<EPIC> add|remove <KEYS>`
Add tickets to an epic or remove them. `<EPIC>` must be an epic. For each key:
- `add`: an epic key is refused (no nesting). A ticket already in `<EPIC>` is a no-op. A ticket in a different epic is moved only after the user confirms. Otherwise set `parent`.
- `remove`: a ticket whose parent is not `<EPIC>` is skipped and reported. Otherwise clear `parent`. If Jira refuses to clear it, say so and tell the user to do it in Jira.
Add a Log line on both the ticket and the epic (`- YYYY-MM-DD: added to epic MA-20` / `- YYYY-MM-DD: added MA-21`; `removed from epic` / `removed`). Report what changed and what was skipped. `epic <EPIC>` with no subaction runs `show <EPIC>`.
