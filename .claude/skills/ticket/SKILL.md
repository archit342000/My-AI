---
name: ticket
description: Read and maintain Archit's Jira tickets and epics - create, list, show, start, close, update, link, order - and the record of who holds a ticket, with which tool, and what was already planned or built. Use when a ticket key such as BUR-12 is named, when Archit asks for something in Jira, or as part of team delivery.
argument-hint: "<create|list|show|start|close|update|link|unlink|order|epic> [KEY or text]"
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Tickets

A Jira issue is the record of a piece of work, for every tool and every session. A write to Jira is the save. Many people and tools can read it: no secrets and no private content.

- `ownership.md`: **who holds a ticket. Read it before working on one.**
- `jira.md`: connection, field ids, how a ticket is stored, how to read and write it, links, epics, failed writes.
- `actions.md`: the actions, one by one.

## Rules
- **Looking is only looking.** Reading a ticket changes nothing and starts nothing.
- **Creating.** The team lead creates the stories a handed-over epic needs, after searching for ones that exist, inside its scope. A major or unnecessary change of scope goes to Archit. Outside of that no ticket is created unasked: suggest it in one line.
- Every new story holds: the outcome, criteria a stranger can test, what is not part of it, its parent, and real dependencies as links.
- Read the whole ticket, comments and long fields in parts included, before relying on it.
- One write at a time. Fields are replaced whole: read, change, send everything back. Read back what matters.
- Add, do not rewrite history. Only your own claim, a finding's state and the Log are edited in place. Dates as YYYY-MM-DD.
- Tick a criterion only when evidence covers it. Close a ticket only when its work is merged and checked.
- Statuses are To Do, In Progress and Done. In Review exists and is set only when Archit asks.

## What goes where
| What | Where | Who writes it |
|---|---|---|
| Who holds it, stage, limits used | `## Claim` comment | the holder's lead or senior |
| Design of an epic | the epic's Description | architect |
| Plan, its version and validation log | Plan | senior |
| Progress, baseline, deviations | Implementation Notes | junior, or the lead for one without Jira |
| Scenarios and results | `## Verification` comments | junior; the senior for the emulator |
| Rounds, findings, what became of them | `## Review history` comments | junior |
| Approval with its exact commit | `## Approval` comment | senior |
| Events in one line each | `## Log` comment | whoever caused them |

**A session that cannot reach Jira** (try it at the start; some cloud sessions have no access) gets the ticket's full text and the plan in its brief. It writes what belongs in the ticket into its pull request, under the same headings, at every stage end. The senior copies it into Jira before approving; for an architect the lead does. Without a pull request yet, it opens a draft one.

When Jira is only down for a while: on the laptop keep the text in a private file outside the repo, in the cloud in the draft pull request. Go on, write it later, and say what is still missing.

## Figures
At the end of a ticket the lead notes in the Log what is at hand: time, validation and review rounds, findings confirmed and dismissed, returns, escalations, faults found after the merge, and tokens or cost only when the tool reports them for this work. Write `unknown` for the rest. Measure nothing extra, and change no model or limit because of it.
