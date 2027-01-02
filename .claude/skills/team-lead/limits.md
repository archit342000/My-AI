# Limits, and what happens after them

| What | At most | Then |
|---|---|---|
| Plan validation rounds | 5 | senior goes to the architect; on a standalone story to the lead, who may bring one in |
| Plan amendments per ticket | 3 | architect or lead |
| Junior's review rounds | 5 | open findings and unreviewed fixes go to the senior for a direct look |
| Verification fix rounds | 5 | senior |
| The same failure twice in a row | 2 | senior, at once |
| Senior returns the work | 2 | lead |
| Lead returns the approval | 2 | another senior, who did not work on it, assesses it once and may take over |
| Exchanges between senior and architect | 2 | a second architect with fresh context |
| Complete architecture attempts | 2 | a second architect with their own scout and panel |
| Independent assessment per problem | 1 | Archit |
| Minutes a hand-over waits for somebody to begin | 10 | the lead gives it to another senior |
| Tickets one senior has to approve at the same time | 2 | the next one goes to another senior |
| Minutes a check machine takes to confirm an order | 5 | ask once, then another machine |
| Minutes of one job on the laptop | 15 | the cloud, or the lead's recorded reason |

**How to count**
- A counter belongs to the ticket. It stays when the session, the person or the tool changes. Write it down at every hand-over.
- Junior reviews, senior returns and lead returns are counted apart. A return is one bundled request for corrections; looking again, discussing with evidence and approving cost nothing. Do not split findings to win a round.
- A used-up limit never opens a gate. Failing checks, blockers and missing required evidence still stop the merge.
- Count review and verification rounds once per consolidated ticket round across all workers. Preserve historical per-piece usage for existing work. Carry the highest used count into consolidation and escalate exhausted limits. Never multiply allowances by worker count.
- A brief plan uses zero independent validation rounds. Both modes count amendments and preserve all prior limits. Full plan validation is counted per version: the first plan has five rounds, and each of the three amendments has five of its own for what it changes. Write them down apart (`plan 2/5, amendment 1: 1/5`).
- An unfinished round, for example because a helper did not start, is not counted. For a technical failure try the helper once more unless authorization was denied, then say which check is missing.

**The junior's work still fails after two senior returns.** The senior checks the third hand-in. A major or blocking fault goes to the lead with the evidence and what was tried. The lead finds out why it keeps failing, then gives a bounded correction to another junior or asks one other senior to assess it. No new round of returns.

**The plan does not hold.** The senior brings the draft, the assumptions that failed, the alternatives and the evidence. The architect proposes, the senior objects or accepts with evidence, twice at most. Then a second architect looks at it once. The lead decides only inside the agreed approach. The corrected plan is validated once more before anybody builds it.

**The architecture does not come together.** After the first attempt name what stands in the way: missing knowledge of the repo, constraints that contradict each other, a claim nobody proved, or a missing product decision. Close that gap (a targeted look, or a small experiment inside the scope) before the second attempt.

**Nothing worked.** The affected work stays blocked, and Archit gets what was tried, what it means and what they have to decide. A change of approach always goes to Archit, also when everybody on the team agrees.

## The weekly limit
The tool's own limit stops everybody at once, until it resets.
- The lead reads it at the start of a delivery and every hour while people work, and writes time and figure into the log. Where the tool shows none, say so once.
- From two readings comes how long it lasts at this pace. **Every date the lead gives includes that.**
- **It will not last:** tell Archit at once with a 🟠 notice: when it ends, when it resets, what is done by then, and what would help. From then on the longest chain goes first, people on other tickets finish their current piece, and nothing new starts beside the chain, also when it is ready. Say which ready tickets are held for this reason.
- Saving comes from less repetition: fewer full runs on parts, fewer messages, no second person on the same question. Never from a skipped check, a thinner plan or a weaker review.
- Shortly before the end everybody pushes and writes a hand-over, so that the work can go on after the reset or with another tool.

## Running out of room
A session that fills up in the middle of a ticket costs a second person who has to learn everything again.
- **At pickup** the junior says how full the session is, in the tool's own figure or as an honest estimate. The lead starts somebody fresh when it will probably not hold the whole ticket.
- **While building** the junior reports it as soon as the rest looks too big, and before the session shortens itself.
- **One change of owner per ticket,** at a clean point: a pushed commit that builds, with what is done, what is left, decisions, limits used and the next step written down. The old owner finishes that piece, takes nothing new and stops. The new one is the only owner from the moment they confirm the hand-over.
- Counters and approvals go over unchanged. A second change is a sign that the ticket is too big: the lead finds out why first.
