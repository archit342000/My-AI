# The form of a plan

In a ticket the sections are `###` and the steps `####` (Jira's writing rules are in `jira.md` of the `ticket` skill).

```markdown
Version: 1   Status: draft | approved   Made against: <commit>   Date: <YYYY-MM-DD>

## Objective
What and why, in a few sentences.

## Context
Requirement and assumptions. The rules and docs that apply. How the code works today, with paths and symbols.

## Approach
The design and its main decisions. What was rejected, with one line why. What must always hold true.

## Not part of this
What is deliberately left alone.

## Steps
### Step 1: <name>
- Depends on: none   Piece: A
- Files: `path` (change | new), with the symbols
- Change: what to do, clear enough to act on
- Check: the test, command or result that proves it

## Pieces
| Piece | Steps | Files it owns | Needs first |
For each material feasibility risk, cite existing proof or the smallest probe, observed result, remaining gap and owner. Separate what can be proven now from what requires the integrated build.

For shared paths list the writer, next owner and exact handoff condition. Include generated files and their inputs. For each risky integration name the earliest usable pieces, owner, environment, representative input, expected result and work that continues alongside it. For UI include real styles and fonts, relevant viewports, interactions and load. Distinguish required thresholds from tuning goals. State the final combined checks separately.

One owning junior. Identify disjoint worker assignments, shared files retained by the junior and the integration check. Explain any independently releasable exception.

## Tests
What to add or change, and the commands. Tests go where a fault would be silent or costly.

## Live checks
| Scenario | Proves | Where: cloud | emulator (senior) | laptop | Critical: yes | no |

## Risks and way back
What can go wrong, what it would do, how to undo it.

## For Archit
Only unresolved product choices or reserved decisions, with the source of the reservation and a recommendation. Write none if there are no such decisions. Put visual and interaction checks in the team's verification steps with the design revision, senior, expected result and required evidence. Personal testing needs an explicit request.

## Done when
- [ ] checkable outcomes

## Reviewer brief
Objective, main decisions, limits of the scope, done when. No reasoning and no history. "These decisions are intended. Report a problem with one only when it breaks a requirement or a written rule."

## Validation log
Per round: what you checked yourself, each verdict, each issue with your decision and why, cause and siblings of valid ones, what changed.
```

The status `approved` is set by the senior after a round without valid blocking issues, never by whoever builds it.
