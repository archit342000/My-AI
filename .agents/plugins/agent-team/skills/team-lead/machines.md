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

**On the laptop**
- One heavy job at a time (a whole build, a full test run, a load test, an emulator). Look at the load and the memory first. Wait instead of adding to a busy machine.
- Two small test runs may run side by side: each a single module, a few minutes, with few workers, and only while the machine is not busy and no heavy job or measurement runs.
- One headless browser at a time.
- Own worktree, own ports, own containers with names of their own, own throwaway data. Note who holds what: device, port, graphics card, container. Give it back at the hand-over.
- When work waits for a machine for more than about half an hour, tell the lead with a proposal.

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
