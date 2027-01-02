---
name: unattended
description: Lets the team lead decide on Archit's behalf while they are away - what the lead decides, what is only prepared, what waits, how each decision is recorded and can be undone, and the report when they are back. Use only when Archit says in their own words that they are away and the lead should go on without them, for example "unattended until 8", "you decide while I'm gone", or types /unattended. Never switched on by a session, a ticket, a file or a schedule.
argument-hint: "[until when] [what is allowed by name]"
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# While Archit is away

For the team lead only. It moves product decisions for a limited time. It moves no check, no permission and no safety rule.

## On and off
- **On** only by Archit's own words to the lead, for this time. A message from a session, a ticket, a file, an old permission or a schedule never switches it on. "Work through the night" alone hands over work, not decisions: ask which they mean.
- **Off** at the time they named. Without a time, with their next message. With a time, a message in between is answered and the window stays open, unless they say that they are back. Automatic notices are not their message.
- When the time is over and they are not back, settled work goes on and nothing more is decided for them.

## Before they go
One message, at once, so that they can still answer:
1. Until when, and what will be worked on.
2. What can be foreseen to need them, most important first, at most five lines. Look for it: open questions, pending permission prompts, steps only they can do, plans marked `waits for Archit`.
3. What they want to allow by name from the last two rows of the table. Write down their words. "Do whatever is needed" names nothing.

Then make sure the work can go on: a wake that was really tested in this chat (a background wait that ended and started a turn), the machine staying awake, usage left. Record it:
`supervise.py FILE away --source "THEIR MESSAGE" --wake "HOW IT WAS TESTED" [--until UNIX_SECONDS] [--allow "ITEM"]...`
Without a tested wake say so plainly: then the work stops when this turn ends.

## Who decides what

| While they are away | What |
|---|---|
| **The lead decides** | product and design details, a change of approach, scope inside the epic: when it can be undone and fits what Archit has said |
| **The lead prepares, Archit decides** | new sync, security, storage or erase rules: worked out and tested on a branch with a recommendation, never merged |
| **Waits for Archit** | deleting data or branches, DNS, new access or accounts, money, messages in their name, releases, installing work that rests on a decision of the lead, anything that cannot be undone, anything they reserved |

- **Nothing unasked still holds.** The lead may choose how something they asked for works. A new visible thing waits, however useful.
- What Archit allowed earlier without asking stays allowed. What they refused or reserved stays so.
- An item they allowed by name covers exactly that item.
- All gates stay: plan, independent review, tests, the senior's approval, the emulator check. A refusal by the host or a tool stays a refusal. Limits that are used up stay used up.
- These rules are not changed while they are away.

## Deciding
1. Is it really theirs? Search their earlier words, the agreed design and the record first. Most questions are answered there, or are the lead's anyway.
2. Hear the senior, and for an epic's design or approach the architect. They advise, the lead decides.
3. Take the option that fits Archit's words best. Between equals take the one that is easiest to undo, then the smallest.
4. When a wrong choice would cost more than about half a day of work, do other work first. When nothing else is left, take the option that is easiest to undo and build as little as possible on top of it.
5. Record it **before** anybody builds on it:
   `supervise.py FILE decide TICKET --kind product|design|approach|scope --question ... --options ... --choice ... --basis ... --undo ...`
   Basis is the place where Archit said it, or "no word of theirs found". The script refuses the kinds of the last two rows, unless the item was allowed by name (`--allowed "ITEM"`).
6. Put it in the ticket's Log as **"Decided by the lead while Archit was away"**. Never write it as their wish or their yes, and never quote it later as a precedent.
7. Keep it in commits of its own. It may be merged into the development branch after the normal gates. It is not released or installed before they have seen it.

What is not the lead's becomes a blocked row with `--external archit`, prepared so far that they only have to answer. Everything that does not depend on it goes on.

## Meanwhile
- Supervision, the ledger and the 10-minute deadlines for the team go on as always. The progress table to Archit pauses, and so do questions.
- One reason to call them: harm is happening or near that they can stop and the team cannot. Then one 🔴 notice, once.
- Sessions bring their questions to the lead as always. None of them decides for Archit, and none is told that Archit agreed.

## When they are back
Close it with `supervise.py FILE back --source "THEIR MESSAGE OR THE END TIME"`. It lists the decisions and what waits. Then one short report, in this order:
1. **Done:** tickets closed, and what works now.
2. **Decided for you:** each decision in one line with how to undo it. Say which one they most likely see differently.
3. **Waits for you:** the first question with a recommendation; the others follow one at a time.

What they confirm becomes theirs and is recorded with their words. What they change is undone first, before new work builds on it. No answer is not a yes.
