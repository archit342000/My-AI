# The reviewers

Two `code-reviewer` helpers per round, fresh, together. Give each: the repo, base and head, the diff as a file or as text, the changed files, the requirement and the reviewer brief, the paths of the repo's rules, tests that failed before, their lens and the answer form. From round 2 also the list of places a fix touched and the open findings as plain claims, and nothing else about earlier rounds.

**Lens 1: does it work**
Run the changed code in your head: the normal way, then errors, empty and broken input, slow and failed calls, repeats, wrong order, something torn down in the middle, two at once. Look for logic faults, crashes, state left behind, things never released, changed behaviour for callers elsewhere, compatibility of interfaces and stored data. Describe each finding as a sequence with its result.

**Lens 2: is it what was asked, done the repo's way**
- Each part of the requirement is there; nothing is added beside it; anything visible that nobody asked for is a finding.
- The written rules are followed. Quote the rule that is broken.
- Tests cover the new behaviour and its failures, would fail without the change, and none was weakened.
- Docs and comments are still true. No leftovers, secrets or local paths.

**The answer**
```text
FINDINGS:
1. [BLOCKER|MAJOR|MINOR|NIT] <file>:<line> - <what is wrong> | Case: <what triggers it, and the result> | Evidence: <quote or rule> | Suggestion: <fix, and what it could break>
CHECKED: <what was covered, and what could not be judged>
```
Look at the lines the change adds or alters and what they touch. Report older problems only when the change makes them reachable or worse. With nothing to report write `FINDINGS: none` and say what you checked.
