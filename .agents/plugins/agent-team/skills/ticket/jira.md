# Jira: connection, fields, reading and writing

## Connection

- Site `archit342000.atlassian.net`, `cloudId` `82756d93-5299-404a-a104-d620b72d43bd`. Pass it as `cloudId` on every call.
- Tools (load their schemas with ToolSearch first if they are not available): `getJiraIssue`, `searchJiraIssuesUsingJql`, `createJiraIssue`, `editJiraIssue`, `addOrEditJiraIssueComment`, `transitionJiraIssue`, `listJiraIssueComments`. Through `executeRead` / `executeWrite` (`name` + `inputs`; use `discover` to look an operation up): `createJiraIssueLink`, `listJiraIssueTransitions`, and `searchJiraIssuesUsingJql` / `listJiraIssueComments` with `responseFields` to keep output small.
- The connector cannot delete issues, comments or links, and cannot create projects or custom fields. When one of those is needed, say so and tell the user what to do in Jira.

## Projects and fields

One project per repo; the repo is the name in the `origin` address without `.git`, found from the git common directory so that worktrees count too. Always use the field ids: every project has fields with the same names. Reads return them under `fields.customFields`.

| Repo | Project | Acceptance Criteria | Plan | Implementation Notes | Branch |
|---|---|---|---|---|---|
| `My-AI` | `MA` | `customfield_10062` | `customfield_10061` | `customfield_10060` | `customfield_10063` |

A repo that is not in the table: say so and ask for its key. Never guess one, and never put its tickets in another project. A project without the text fields keeps the same content in the Description under clear headings.

## How a ticket is stored

| Old section | Jira |
|---|---|
| title | Summary |
| Description | Description (markdown) |
| Acceptance criteria | `Acceptance Criteria` field. Items as `- ☐ text` / `- ☑ text` (Jira has no task-list syntax). |
| Plan | `Plan` field |
| Implementation notes, branch, PR | `Implementation Notes` field; the working branch name also in the `Branch` field |
| Verification | comments whose first line is `## Verification` |
| Review history | comments whose first line is `## Review history` |
| Log | one comment whose first line is `## Log`, a bullet list `- YYYY-MM-DD: <event>` |
| status | Jira status |
| `epic`, `links` | Jira `parent` and issue links |

A section made of comments is all comments with that first-line heading, in creation order. Append to it by adding a new comment with the same heading (`## Verification`, then `### Re-run 2 (YYYY-MM-DD)` underneath, and so on). Changing something already recorded (resolving a review finding, ticking a scenario) edits that comment in place (`addOrEditJiraIssueComment` with `commentId`). The Log is edited in place: read the Log comment, add the new line at the end, send the whole text back; create the comment if there is none. Jira already records status changes, so log only notable events (plan validated, implementation done, verification result, review round, PR opened, links).

Headings inside the Description, the fields and comments use `###` or deeper; `##` is for the comment section headings and the epic description sections.

### Writing rules

- `contentFormat: "markdown"` for descriptions and comments you write. If you read a body that came back as HTML (the response says `appliedContentFormat: html`, which happens when it holds panels, mentions or media), edit it in HTML, never in markdown, or those parts are lost. The four text fields are plain-text fields shown by Jira's older wiki renderer, so their markdown needs these workarounds:
  - A brace or bracket inside a code span is written as an entity: `&#123;` `&#125;` `&#91;` `&#93;` (for example `` `lib/&#123;a,b&#125;.ts` ``). Braces and brackets outside code spans may be left as they are. Write the entities literally; never decode them.
  - A space at the start or end of a code span is `&#160;`. An underscore pair that Jira would turn into emphasis (`__init__`) is written `&#95;&#95;init&#95;&#95;`, and `--` in a code span is `&#45;&#45;`, `*` is `&#42;`, and `+`, `^` and `~` are `&#43;`, `&#94;` and `&#126;`, or a human reading the ticket in Jira sees the wrong text (stray bold, strike-through or dashes). A checkbox written `[x]` outside a code span renders as an error mark; use `☑` / `☐`.
  - A `!` inside a code span next to other characters that could form Jira image syntax is `&#33;`.
  - Do not put a letter directly after a closing backtick (`` `id`s ``): fold it into the span or add a space.
  - Do not put a table inside a list item (Jira refuses it); dedent the table.
  - Plain Jira-incompatible constructs (`{{ }}`, `{code}`) are not used.
- Jira fields hold at most 32,767 characters; keep each field and each comment under 29,000. Field text that would be longer (a plan, the implementation notes) is split the same way: the field holds a short pointer (`The full plan is in the comments "Plan (part 1 of N)" ... "Plan (part N of N)".`) and each part is a comment whose first line is `## <Field name> (part k of N)` (`## Plan (part 1 of 2)`, `## Implementation Notes (part 2 of 2)`). Cut parts at section boundaries. The field may also keep its current content beside the pointer, with the parts holding the earlier material ; read the parts first, then the field. When a part is added later, renumber the earlier parts' headings (`of N`) and update the pointer. Readers collect the part comments together with the field. A comment section (Verification, Review history) that would pass the limit continues in a new comment with the same heading.
- Jira escapes some characters when it stores markdown (`*`, `_`, `[`, a blank line before `---`); that is expected. Relative links lose their target: write full URLs.
- Read-modify-write for fields: `editJiraIssue` replaces a whole field, so read the current value first and send the complete new value. Never send an empty string for a field that has content.

## Reading a ticket

- One issue: `getJiraIssue` with `fields: ["summary","status","issuetype","parent","labels","issuelinks","description", <Acceptance Criteria>, <Plan>, <Implementation Notes>, <Branch>]`, `view: "full"`, `responseContentFormat: "markdown"`. Comments: `listJiraIssueComments` (all of them, paging with `startAt` until `isLast`; pass `view: "full"` or read through `executeRead` with `responseFields: ["total","appliedContentFormat","comments.id","comments.created","comments.body"]`). `getJiraIssue` reports only how many comments there are. A search with `view: "full"` returns whole comment bodies; a compact search truncates them. Besides the sections of "How a ticket is stored", read the `## <Field name> (part k of N)` comments as part of their field. Migrated tickets carry placeholder comments (`## Verification` / `Not run yet.`, `## Review history` / `None yet.`): treat them as empty. Review history written before the migration may hold its rounds newest first; count `### Round N` headings, not comments.
- Many issues (list, order, epic children): `searchJiraIssuesUsingJql` (`maxResults` up to 100, page with `nextPageToken`). For links and statuses use `executeRead` with `name: "searchJiraIssuesUsingJql"`, `fields: ["summary","status","parent","issuelinks"]` and `responseFields: ["issues.key","issues.fields.summary","issues.fields.status.name","issues.fields.parent.key","issues.fields.issuelinks.type.name","issues.fields.issuelinks.outwardIssue.key","issues.fields.issuelinks.inwardIssue.key","issues.fields.issuelinks.outwardIssue.fields.status.name","issues.fields.issuelinks.inwardIssue.fields.status.name"]` to keep the output small. Never fetch comments for a whole project in one call.

## Ticket keys

- Jira assigns the key (`MA-12`): never choose a number. A bare number in the arguments (`12`) means `<KEY>-12` for the current repo's project.
- Migrated tickets carry a label `legacy-<OLDID>` (for example `legacy-MYAI-12`), and their text still mentions the old ID. The old prefixes were `MYAI` (My-AI), `BRAINRAG` (BrainRAG), `ARCHITANANDDEV` (architanand.dev) and `ANDROIDEDGEAICORE` (android_edge_ai_core); the old number equals the Jira number (`MYAI-12` is `MA-12`). A key whose prefix is not the project key is an old ID: resolve it with JQL `labels = "legacy-MYAI-12"` and use the Jira key from then on. A key that does not resolve: say so and run `list`.
- Branch names and PR text may carry the Jira key (`MA-12`).

## Links

Links use Jira's issue links. Only two link types are used:

| Link | Meaning | Jira |
|---|---|---|
| `blocks` / `blocked_by` | A hard dependency: the blocker's code or decision must exist first. The dependent ticket may be built on the blocker's branch, and is merged after it. | type `Blocks` |
| `conflicts_with`, `relates_to`, `split_from`, `split_into` | Same files (expect a merge conflict: land one, rebase the other), background only, carved out of / moved to another ticket. | type `Relates` |

- Create with `executeWrite` `createJiraIssueLink`: `inputs: {"linkType": "Blocks", "inwardIssue": "<blocker>", "outwardIssue": "<blocked>"}` (the inward issue blocks the outward one). `Relates` takes either order.
- Reading `issuelinks` on issue X: a `Blocks` entry with `outwardIssue: Y` means X blocks Y; with `inwardIssue: Y` means X is blocked by Y.
- Jira cannot tell the `Relates` kinds apart, so every non-blocking link adds a Log line on both issues that names the kind: `- YYYY-MM-DD: linked conflicts_with MA-5 (<reason>)`. A `Relates` link with no such Log line is `relates_to`. In Log lines written before the migration the other ticket is named by its old ID (same number): `linked conflicts_with MYAI-5` on MA-3 is the `Relates` link to MA-5. Blocking links also get a Log line with the reason, on both issues.
- Only link keys that exist in the same project. No self-links, no duplicates (read the issue's links first; the connector cannot delete a link made by mistake). A pair may have links of different kinds when each adds meaning, but not `blocks` plus `conflicts_with`.
- `blocked_by` must stay acyclic. Before adding one, follow the blockers of the target; if that path reaches the ticket being linked, refuse and show the cycle.
- A blocker counts as satisfied when its status is `Done`. Links stay after close, as history.
- `blocks` is only for a real hard dependency. Shared files are `conflicts_with`, background is `relates_to`.
- `unlink`: the connector cannot delete links. Say so, name the link, and tell the user to remove it in Jira.

## Epics

- An epic is an issue of type `Epic` (`createJiraIssue` with `issueType: "Epic"`). A child names its parent with Jira's `parent` field (`createJiraIssue` `parent`, or `editJiraIssue` `fields: {"parent": {"key": "MA-20"}}`; `null` removes it). A ticket belongs to at most one epic; epics cannot be nested.
- An epic's Description holds its sections: the goal, then `## Scope` (in / out), `## Acceptance criteria` (`- ☐` / `- ☑` items), `## Breakdown` (how the work splits into children, and why; research or decisions that span children) and `## Notes` (dated). Epics have no Plan, Implementation Notes or Branch fields; those live in the children.
- Children of an epic: JQL `parent = <EPIC>`. Progress is `<Done children>/<all children> done`.
- Tickets without a parent are valid and the default. Never assign an epic on your own; suggest it in one line.
- An epic may be linked only with `Relates` (`relates_to`, `split_from`, `split_into`). `link` refuses `blocks`, `blocked_by` and `conflicts_with` when either side is an epic: dependencies are between the children.
- Wherever an action expects an epic (`create ... epic:<KEY>`, `list epic`, `order epic`, `epic`, `batch-autopilot epic <KEY>`) and the key is not an epic (check `issuetype`), say so and stop.
- An epic's status is set by hand. Starting a child of a `To Do` epic (via `start`, or by the team) moves the epic to `In Progress`. Closing an epic warns about children that are not `Done` and asks first.
- An epic's acceptance criteria are ticked by hand with `update`, when the children's results show them met.

## Failed writes

- HTTP 429 (rate limited): nothing was written. Wait about 30 to 60 seconds (honour a `Retry-After` header if one is shown), then repeat the same call once. If it fails again, stop writing to that issue for now: keep the content in the conversation, carry on with the rest of the work, try again at the next write point, and list what is missing in the final report. "Stop" never means stop the skill that is calling.
- A call that times out may or may not have been applied. Read the issue (or its comments) before repeating it, so a comment is never posted twice and a link is never created twice.
- A write's response does not echo custom text fields. After a long or important write (a plan, the implementation notes), read the field back with `getJiraIssue` (`fields: [<field id>]`) when exact text matters, and always when a call failed or its outcome is unknown. An agent copying long text can drop or change words, so compare what was stored with the source.
- A write that cannot be completed is listed in the final report of the skill that made it (what is missing and why). Keep the content in the conversation so the user can retry.
