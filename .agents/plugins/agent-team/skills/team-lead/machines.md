# Where things run

## Cloud or laptop
What does not need the laptop does not run on it.

| Cloud | Laptop only |
|---|---|
| reading, designing, writing code | emulators |
| builds, unit tests, tests with Robolectric | signing with Archit's keys, releases |
| browser tests in a headless browser | installs, and checks of services that run on the laptop |
| reviews, simulations, long test runs | tests that need this computer's kernel, files or hardware |

Architect and junior always work in the cloud. Lead and senior work on the laptop, and in the cloud when the laptop is not available. Several cloud sessions at once are fine: one junior per ticket, with borders and contracts settled in the plan first, so that they do not edit the same files.

**Measurements and long checks never share a machine**, in the cloud or on the laptop: a busy machine spoils the numbers, and one would wait for the other. In the cloud each gets a session of its own.

**A cloud session**
- starts from a clone. Push the base first. It has no laptop files, no personal settings and no notes: the brief and the repo must hold everything.
- cannot run an emulator (no KVM). Do not try. Say in the hand-off what stays unproven because of it.
- reads its environment's status file or set-up notes first. When a package server refuses (429), use the mirror the environment has set up.
- never contacts Archit's live services and never gets their keys.
- saves its work by pushing its branch. Unpushed work is lost with the session.

**Check machines**
Cloud sessions that only run commands. They have no role: they write no code, push nothing, review nothing and approve nothing.
- **The lead starts two for each repository before the first hand-over,** and another when orders wait. `tool.md` says how with this tool, on the junior's model. When the tool allows no more sessions, sessions that are done are stopped first.
- **Their first message:** what they are, what they never do, and to prepare at once: clone what the build needs beside the repository, compile everything with its tests so that all downloads are there, then wait.
- **An order names** the pull request, the exact commits, what to merge with them locally, the commands, and where to write. Every command runs once in a new worktree, without a retry or a patch.
- **They confirm within five minutes** with one line on the pull request: since when it runs, on which commits. No line: ask once, and give the order to another one.
- **The result is raw:** commits and tree, each command with exit code and time, tests run, failed and skipped by module, the names of all failures. It is evidence for the senior, never an approval.
- **Split a long run** into parts that do not need each other (the app with lint, the other modules, a simulation), each on a machine of its own. Nobody runs a suite again on a tree where it is green, and nobody waits for a second run of it. A change that no other module uses needs its own modules' checks, a configured build and the document check, not everything.

**On the laptop: only through the lane,** for every tool and every session:
```bash
bash ~/.gemini/config/plugins/agent-team/skills/team-lead/lane.sh --needs emulator|kernel|data|install|hardware|signing [--chain | --small] -- COMMAND
```
- The script refuses a job that names no need for the laptop, and one of more than 15 minutes without the lead's reason (`--minutes N --lead "why"`). A refused build or test goes to a check machine. Do not go round it by starting the command directly.
- One heavy job at a time; the longest chain (`--chain`) goes before the others. Two small test runs may run side by side, and beside the heavy job while there is room: `--small`, under 4 cores and 4 GB, a few minutes. They do not queue. Never beside a measurement.
- Around one heavy step, never around a script that also waits. `lane.sh show` says who has the lane and who waits.
- One headless browser at a time.
- Own worktree, own ports, own containers with names of their own, own throwaway data. Note who holds what: device, port, graphics card, container. Give it back at the hand-over.
- When work waits for a machine for more than ten minutes, tell the lead with a proposal.

## Emulators
1. **Nobody starts or uses one without the lead's approval**, also not one that is already running. When Archit says emulators are off limits, that holds for everybody until they lift it.
2. **Only the senior tests on one.** The junior does everything else, Robolectric included.
3. **One combined test for a group of dependent tickets,** on one emulator, when the group is ready. Not one each. Independent tickets share one when that fits. Testing the version Archit has now may come first, while the code is being built.
4. The lead checks the requested scope, device list, memory, load, locks and host permission before launch. Reserve the slot for the named senior and ticket.
5. Start it when the exact code to test is there, not before: an idle emulator holds the one heavy slot. Scenarios, test build and device choice are prepared earlier. Look at the free disk space first. A test that fills a disk never runs while a backup is due or running, and only when what it can write fits beside everything else. Stop the emulator as soon as the run is done.
   The lead starts one dedicated headless read-only emulator on a free port, holds the lock, confirms boot and gives the senior its serial, build, scope and expiry. The senior verifies that identity and tests only that instance with explicit adb -s targeting. Never use an unrelated device or Archit's phone.
6. Use invented data. A copy of real data needs Archit's yes and is removed afterwards.
7. The senior cleans up test state and reports completion. The lead stops only that verified instance on completion, timeout or abandonment, confirms shutdown and releases the lock. A senior already running an authorized session finishes its original cleanup. Never change operators to retry a denial.
8. **No emulator to be had:** the check is pending, the merge waits, other work goes on. A required check is never waived.

**What an app must pass before it reaches Archit**
- Installed as an **update over the version they have**, with data in it, not only as a fresh install.
- Paired and in the middle of a sync, where the app syncs.
- Every page and every settings row opened; the log has no crash and no "isn't responding".
- The changed screens looked at, not only tested: is each thing on them asked for, and is it right?
- A trial build installs beside their app: its own package suffix and its own label. It is an arm64 build under 30 MiB, not marked test-only. Say which kind of build a file is.
- A release is signed with the app's own key, checked by its certificate.
- Never ask Archit for logs, a cable or a diagnosis. Reproduce the fault yourself.
