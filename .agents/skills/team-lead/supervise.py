"""Local, single-writer supervision ledger. No network, credentials or repo writes."""
import argparse
import json
import os
import re
import sys
from pathlib import Path
import tempfile
import time


LIMIT = 600
STALL = LIMIT
RECOVERY = 300
WAITING = 3600  # a blocked ticket whose producers are moving
STAGES = ("pickup", "integrate", "verify", "merge", "close")
WAIT_FLAGS = {"waitingOnApproval", "waitingOnUserInput"}


def progress_deadline(row):
    if row.get("role") == "lead":
        return float("inf")
    return max(row.get("advanced", 0) + STALL, row.get("intervened", 0) + LIMIT)


def fresh(value, now, limit=LIMIT):
    return type(value) is int and 0 <= now - value < limit


def escalation_issue(row):
    external = row.get("external")
    if not external:
        return None
    if external not in ("vendor", "environment", "safety", "scope", "archit"):
        return "classify external dependency and identify the actual decision maker"
    if external == "archit":
        if row.get("decision") not in ("product", "design", "reserved", "access", "irreversible", "host-user-required"):
            return "lead owns routine decisions, including emulator scheduling and approval"
        if not all(str(row.get(k) or "").strip() for k in ("reservation", "authority_gap", "parallel")):
            return "record decision source, gap in prior authority and parallel work before asking Archit"
    return None


def dependency_changes(rows, row):
    seen = row.get("reviewed_outcomes", {})
    return {key: rows[key]["outcomes"][-1] for key in row.get("depends", [])
            if rows.get(key, {}).get("outcomes") and
            seen.get(key) != rows[key]["outcomes"][-1]}


def host_status(row, flags, now):
    if flags:
        if not row.get("host_wait"):
            row["wait_since"] = int(now)
        else:
            row.setdefault("wait_since", row.get("observed", row.get("checked", int(now))))
    else:
        row.pop("wait_since", None)
    row["host_wait"] = sorted(flags)


def recovery_due(row):
    if row.get("state") != "active":
        return None
    if row.get("host_wait"):
        return row.get("wait_since", row.get("observed", row.get("checked", 0))) + RECOVERY
    if row.get("role") == "lead":
        return None
    return min(progress_deadline(row), row.get("reported", 0) + LIMIT) + RECOVERY


TICKET = re.compile(r"[A-Z][A-Z0-9_]*-[1-9][0-9]*")


def ticket_of(key):
    match = re.match(TICKET.pattern + r"(?=-|$)", key)
    return match and match[0]


def stage_index(row):
    return STAGES.index(row["at"]) if row.get("at") in STAGES else 0


def waits_on(rows, key):
    """Producers that cannot deliver what this row needs. One held only at a later step still can."""
    row = rows[key]
    for dep in row.get("depends", []):
        producer = rows.get(dep, {})
        release = row.get("releases", {}).get(dep, "close")
        if producer.get("state") == "blocked" and stage_index(producer) <= STAGES.index(release):
            yield dep


def from_plan(plan, rows, ticket):
    """The next step of a ticket that is held, and by what, as the checked group plan says."""
    record = plan["tickets"][ticket]
    open_inputs = [i for i in record["inputs"].values() if i["state"] != "available"
                   and not (i["state"] == "internal" and rows.get(i["producer"], {}).get("state") == "done")]
    if not open_inputs:
        raise ValueError("the plan names nothing that holds it: dispatch it")
    at = min((i["at"] for i in open_inputs), key=STAGES.index)
    held = [i for i in open_inputs if i["at"] == at]
    if any(i["state"] == "blocked" for i in held):
        raise ValueError(f"held at {at} by an outside input: use --external")
    releases = {}
    for i in held:
        old = releases.get(i["producer"])
        if i["producer"] not in rows:
            raise ValueError("register " + i["producer"] + " first")
        if old is None or STAGES.index(i["release"]) > STAGES.index(old):
            releases[i["producer"]] = i["release"]
    return at, releases


def moving(rows, key, now, path=()):
    """Does work really go on behind this row? A circle of waiting rows never moves."""
    row = rows.get(key)
    if not row or key in path:
        return False
    if row.get("state") == "active":
        due = recovery_due(row)
        return not row.get("blind") and not row.get("host_wait") and (due is None or now < due)
    return (row.get("state") == "blocked" and not row.get("external") and bool(row.get("depends"))
            and all(moving(rows, d, now, (*path, key)) for d in row["depends"]))


def circle(rows, key):
    """Is this row waiting for itself through other blocked rows?"""
    seen, todo = set(), list(waits_on(rows, key))
    while todo:
        dep = todo.pop()
        if dep == key:
            return True
        if dep not in seen:
            seen.add(dep)
            todo.extend(waits_on(rows, dep))
    return False


def check_limit(rows, key, now):
    """Hourly only for a row that says what can start, behind producers that are moving."""
    row = rows[key]
    if row.get("state") == "blocked" and row.get("reconcile") and moving(rows, key, now):
        return WAITING
    return LIMIT


def separate_ok(rows, key, row):
    other = row.get("unblocks")
    return bool(row.get("separate") and other in rows and ticket_of(other) not in (None, ticket_of(key)))


def structure_issue(rows, key, row):
    """One owning junior and one pull request per ticket and repository."""
    ticket = ticket_of(key)
    if not ticket or separate_ok(rows, key, row):
        return None
    for name, other in rows.items():
        if name == key or ticket_of(name) != ticket or separate_ok(rows, name, other):
            continue
        if (row.get("role") == other.get("role") == "junior" and "done" not in (row.get("state"), other.get("state"))
                and row.get("session") != other.get("session")):
            return f"second junior beside {name}: one owner per ticket, or --separate REASON --unblocks TICKET"
        mine, theirs = row.get("pr"), other.get("pr")
        if mine and theirs and mine != theirs and mine.split("#")[0] == theirs.split("#")[0]:
            return f"second pull request beside {theirs}: one per ticket, or --separate REASON --unblocks TICKET"
    return None


def completion_issue(key, row, rows):
    parent = key.split("-", 2)
    if len(parent) == 3 and TICKET.fullmatch("-".join(parent[:2])):
        if "-".join(parent[:2]) not in rows:
            return "register the parent ticket before closing its assignment"
    if TICKET.fullmatch(key):
        if not row.get("closure") or not row.get("evidence"):
            return "ticket requires --closure Jira-resolution-reference and separate delivery evidence"
        if row["closure"] == row["evidence"]:
            return "cite Jira resolution separately from delivery evidence"
        if any(k.startswith(key + "-") and v.get("state") != "done" for k, v in rows.items()):
            return "resolve open child assignments first"


def report_issues(rows, record, now):
    problems = inspect(rows, now)
    tickets = {k for k in rows if TICKET.fullmatch(k)}
    if not isinstance(record, dict) or not fresh(record.get("at"), now):
        return problems + ["fresh Jira reconciliation required"]
    actual = record.get("tickets")
    if not isinstance(actual, dict) or set(actual) != tickets:
        return problems + ["reconcile full Jira roster with ticket rows"]
    for key in tickets:
        expected = "done" if rows[key].get("state") == "done" else "open"
        if actual[key] != expected:
            problems.append(f"{key}: Jira status mismatch")
    for key, row in rows.items():
        if row.get("external") == "archit" or row.get("brief"):
            problems.append(f"{key}: unresolved decision or handoff")
        if row.get("state") == "active" and row.get("role") != "lead" and not fresh(row.get("observed"), now):
            problems.append(f"{key}: refresh live session")
    if record.get("decisions") != []:
        problems.append("reconcile outstanding decisions")
    return problems


def inspect(rows, now, final=False):
    issues = []
    for ticket, row in rows.items():
        state = row.get("state")
        if row.get("brief") and (final or state != "active" or
                                 not fresh(row.get("brief_at"), now)):
            issues.append(f"{ticket}: missing receipt for {row['brief']}")
        if state == "done" and row.get("evidence"):
            if problem := completion_issue(ticket, row, rows):
                issues.append(f"{ticket}: {problem}")
            continue
        if not all(str(row.get(k) or "").strip() for k in ("owner", "next", "evidence")):
            reason = "missing owner, action or evidence"
        elif state == "blocked" and row.get("depends") and any(
                dep not in rows or rows[dep].get("state") == "done"
                for dep in row["depends"]):
            reason = "dependency changed or missing: reconcile now"
        elif state in ("blocked", "active") and (changes := dependency_changes(rows, row)):
            reason = "verified input changed, reassess runnable work: " + str(changes)
        elif (due := recovery_due(row)) is not None and now >= due:
            reason = "delivery stalled: recovery overdue — verify stop or transfer before reassignment"
            if row.get("host_wait"):
                reason += " (host wait: " + ", ".join(row["host_wait"]) + ")"
        elif state == "active" and row.get("host_wait"):
            reason = "host wait: " + ", ".join(row["host_wait"]) + " — inspect pending operation now"
        elif row.get("blind"):
            reason = "live observation missing or stale: inspect session now"
        elif state == "blocked" and circle(rows, ticket):
            reason = "waits in a circle: nobody works on what it waits for"
        elif state == "active" and row.get("role") == "junior" and ticket_of(ticket) and not row.get("pickup"):
            reason = "junior started without a recorded pickup gate"
        elif state == "active" and (problem := structure_issue(rows, ticket, row)):
            reason = problem
        elif not fresh(row.get("checked"), now, check_limit(rows, ticket, now)):
            reason = "check overdue or invalid clock"
        elif state == "blocked" and row.get("blocker") and row.get("resume"):
            if not row.get("depends") and not row.get("external"):
                reason = "register a producer with --depends or identify an external dependency with --external"
            elif escalation_issue(row):
                reason = escalation_issue(row)
            elif final:
                reason = "blocked assignment requires supervision"
            else:
                continue
        elif state != "active":
            reason = "unhandled " + str(state)
        elif not row.get("session") or not row.get("watch"):
            reason = "missing session or watch"
        elif not row.get("report_id") or not fresh(row.get("reported"), now):
            reason = "report missing, overdue or invalid clock"
        elif now >= progress_deadline(row):
            reason = "delivery stalled: inspect evidence and intervene"
        elif final:
            reason = "live assignment requires supervision"
        else:
            continue
        issues.append(f"{ticket}: {reason}")
    return issues


def save(path, rows):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(rows, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def snapshot(rows, now):
    deadlines = []
    targets = {}
    for key, row in rows.items():
        state = row.get("state")
        if state in ("active", "blocked"):
            deadlines.append(row.get("checked", 0) + check_limit(rows, key, now))
        if state == "active":
            if row.get("brief"):
                deadlines.append(row["brief_at"] + LIMIT)
            deadlines.extend([row.get("reported", 0) + LIMIT, progress_deadline(row)])
            if row.get("role") != "lead" and row.get("session"):
                targets[key] = {"session": row["session"], "cursor": row.get("cursor")}
    issues = inspect(rows, now)
    recovery = {k: due for k, r in rows.items()
                if (due := recovery_due(r)) is not None and (r.get("host_wait") or now >= due - RECOVERY)}
    return {"action_required": sorted(k for k, r in rows.items() if r.get("external") == "archit" and r.get("state") == "blocked"),
            "recovery_due": recovery, "pending": {k: r["brief"] for k, r in rows.items() if r.get("brief")}, "active": targets, "issues": issues,
            "wait_seconds": 0 if issues or not deadlines else max(0, int(min(deadlines) - now))}


def reconcile_live(rows, observations, now):
    """Consume current host metadata without treating a poll as delivery progress."""
    if not isinstance(observations, dict):
        raise ValueError("expected session observations")
    for key, target in snapshot(rows, now)["active"].items():
        row = rows[key]
        obs = observations.get(target["session"])
        if not isinstance(obs, dict):
            row["blind"] = True
            continue
        at, flags, turn = obs.get("at"), obs.get("activeFlags"), obs.get("turn")
        status = obs.get("status")
        if (not fresh(at, now) or now - at >= RECOVERY or at < row.get("checked", 0)
                or not isinstance(turn, str) or not turn.strip()
                or not isinstance(flags, list) or not all(isinstance(f, str) for f in flags)
                or status not in ("inProgress", "running", "completed", "failed", "interrupted", "idle")):
            row["blind"] = True
            continue
        row.pop("blind", None)
        row.update(checked=at, observed=at, live_turn=turn, event=status)
        host_status(row, WAIT_FLAGS.intersection(flags), at)
        if status not in ("running", "inProgress") and not row["host_wait"]:
            row["state"] = "handoff"


def ingest(rows, events, now):
    # One batch per wake. Cursor comparison prevents stale or duplicated dispatch.
    if not isinstance(events, list):
        raise ValueError("expected an event array")
    for event in events:
        row = rows[event["key"]]
        cursor = event["cursor"]
        if not isinstance(cursor, str) or not cursor or event["session"] != row.get("session"):
            raise ValueError("invalid cursor or wrong owner")
        if cursor == row.get("cursor"):
            continue
        if event.get("after") != row.get("cursor") or row["state"] != "active":
            raise ValueError("stale event, reconcile assignment")
        status = event["status"]
        flags = event.get("activeFlags", [])
        if not isinstance(flags, list) or any(not isinstance(f, str) for f in flags):
            raise ValueError("expected activeFlags list")
        if status in WAIT_FLAGS:
            flags = [status]
            status = "running"
        if status not in ("running", "completed", "failed", "idle", "interrupted", "blind"):
            raise ValueError("unknown status")
        if status == "running" and ("activeFlags" in event or event["status"] in WAIT_FLAGS):
            host_status(row, WAIT_FLAGS.intersection(flags), now)
        row.update(cursor=cursor, event=status, observed=now)
        if status != "running":
            row["state"] = "handoff"


def closure_groups(plan, base):
    """Check every proposed group against the frozen roster and stage prerequisites."""
    from graphlib import TopologicalSorter, CycleError

    def require(ok, message):
        if not ok:
            raise ValueError(message)

    def ref(x):
        return isinstance(x, str) and x.strip().lower() not in ("", "unknown", "none", "pending", "n/a")

    def ids(xs):
        return isinstance(xs, list) and xs and all(ref(x) for x in xs) and len(xs) == len(set(xs))

    require(isinstance(plan, dict) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base or "")
            and plan.get("base") == base, "missing or stale group base")
    scope, tickets, groups = (plan.get(k) for k in ("scope", "tickets", "groups"))
    require(ids(scope) and isinstance(tickets, dict) and set(scope) == set(tickets)
            and ref(plan.get("source")), "reconcile the entire sourced roster")
    require(isinstance(groups, list) and groups and all(ids(g) for g in groups), "invalid group list")
    flat = [k for group in groups for k in group]
    require(set(flat) == set(scope) and len(flat) == len(scope), "group every ticket exactly once")
    rank = {key: i for i, group in enumerate(groups, 1) for key in group}
    graph, problems = {}, {i: set() for i in range(1, len(groups) + 1)}
    for key, ticket in tickets.items():
        require(isinstance(ticket, dict) and ref(ticket.get("source")), f"{key}: cite approved criteria")
        criteria, coverage, inputs = (ticket.get(k) for k in ("criteria", "coverage", "inputs"))
        require(ids(criteria) and isinstance(coverage, dict) and set(criteria) == set(coverage)
                and isinstance(inputs, dict), f"{key}: incomplete criterion coverage")
        used = set()
        for ac, row in coverage.items():
            require(isinstance(row, dict) and ref(row.get("evidence")) and
                    (row.get("needs") == [] or ids(row.get("needs"))), f"{key}/{ac}: missing analysis")
            used.update(row["needs"])
        require(used == set(inputs), f"{key}: reconcile every named input with the criteria")
        for j, stage in enumerate(STAGES):
            graph[key, stage] = {(key, STAGES[j-1])} if j else set()
        for name, edge in inputs.items():
            require(isinstance(edge, dict) and ref(edge.get("evidence")) and
                    edge.get("at") in STAGES, f"{key}/{name}: cite stage and evidence")
            at, kind = edge["at"], edge.get("state")
            if kind == "available":
                require(ref(edge.get("revision")), f"{key}/{name}: verify the released input")
            elif kind == "blocked":
                require(ref(edge.get("owner")) and ref(edge.get("resume")), f"{key}/{name}: name owner and trigger")
                problems[rank[key]].add(f"{key}.{at} awaits {name}: {edge['resume']}")
            else:
                producer, stage = edge.get("producer"), edge.get("release")
                require(kind == "internal" and ref(producer) and producer in tickets and stage in STAGES,
                        f"{key}/{name}: missing producer or release stage")
                if rank[producer] > rank[key]:
                    problems[rank[key]].add(f"forward dependency {key}.{at} needs {producer}.{stage}")
                graph[key, at].add((producer, stage))
    # Check each group in isolation. Earlier groups can supply only what they can actually finish.
    blocked = set()
    results = []
    for i, group in enumerate(groups, 1):
        local = {}
        for node, deps in graph.items():
            if rank[node[0]] != i:
                continue
            local[node] = {d for d in deps if rank[d[0]] == i}
            for dep in deps:
                if dep[0] in blocked:
                    problems[i].add(f"{node[0]} needs held {dep[0]}.{dep[1]}")
        try:
            order = [k for k, stage in TopologicalSorter(local).static_order() if stage == "close"]
        except CycleError as err:
            problems[i].add("cycle " + " -> ".join(".".join(node) for node in err.args[1]))
            order = []
        if problems[i]:
            blocked.update(group)
        results.append(dict(group=i, tickets=group, issues=sorted(problems[i]),
                            closure_order=[] if problems[i] else order))
    return results


def check_commitment(plan, base, ticket, proof):
    results = closure_groups(plan, base)
    group = next((r for r in results if ticket in r["tickets"]), None)
    if not group or group["issues"]:
        raise ValueError("ticket missing or group held: " + str(group and group["issues"]))
    record = plan["tickets"][ticket]
    if set(record["criteria"]) != set(proof["criteria"]):
        raise ValueError("pickup does not cover the full ticket")
    for ac, row in proof["coverage"].items():
        if set(row["requires"]) != set(record["coverage"][ac]["needs"]):
            raise ValueError(f"{ticket}/{ac}: pickup and group prerequisites differ")
        for name, first in row["requires"].items():
            edge = record["inputs"][name]
            expected = {"integrate": "pickup", "close": "landed"}.get(edge["at"], edge["at"])
            if first != expected or (edge["state"] == "available" and proof["dependencies"][name] != "landed"):
                raise ValueError(f"{ticket}/{ac}: reconcile input {name}")


def delivery_gate(proof, stage, head, base):
    """Check supplied records. The caller independently verifies their sources."""
    if not isinstance(proof, dict) or not all(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", x or "") for x in (head, base)):
        raise ValueError("provide a proof object and full live head and base IDs")
    if (proof.get("head"), proof.get("base")) != (head, base):
        raise ValueError("stale head or base")
    def reference(value):
        return isinstance(value, str) and value.strip().lower() not in ("", "none", "pending", "unknown", "n/a")
    deps = proof.get("dependencies")
    if not isinstance(deps, dict) or not reference(proof.get("dependency_evidence")):
        raise ValueError("record the dependency check, including when independent")
    criteria, coverage = proof.get("criteria"), proof.get("coverage")
    def valid_ids(ids):
        return (isinstance(ids, list) and ids and all(reference(i) for i in ids)
                and len(set(ids)) == len(ids))
    if (not valid_ids(criteria) or not reference(proof.get("criteria_source"))
            or not isinstance(coverage, dict) or set(coverage) != set(criteria)):
        raise ValueError("map every approved criterion and cite its source")
    selected = proof.get("dispatch") if stage in ("pickup", "verify") else criteria
    if not valid_ids(selected) or not set(selected) <= set(criteria):
        raise ValueError("select known criteria for the proposed work")
    levels = {"pickup": 0, "verify": 1, "approve": 1, "merge": 2, "landed": 3}
    producers = set()
    for criterion, item in coverage.items():
        if not isinstance(item, dict) or not reference(item.get("evidence")) or not isinstance(item.get("requires"), dict):
            raise ValueError(f"missing dependency analysis for {criterion}")
        for name, first in item["requires"].items():
            producers.add(name)
            if not reference(name) or first not in ("pickup", "verify", "merge", "landed") or deps.get(name) not in ("landed", "stacked", "blocked"):
                raise ValueError(f"invalid or missing producer for {criterion}")
            if criterion in selected and ((levels[stage] >= 2 and deps[name] != "landed")
                    or (levels[first] <= levels[stage] and deps[name] == "blocked")):
                raise ValueError(f"unresolved dependency: {criterion} needs {name}")
    if producers != set(deps):
        raise ValueError("map each declared dependency to a criterion")
    if stage in ("pickup", "verify"):
        return
    for key in ("branch", "functional"):
        record = proof.get(key)
        if (not isinstance(record, dict) or record.get("head") != head
                or record.get("status") != "passed" or not reference(record.get("evidence"))):
            raise ValueError(f"missing passing {key} evidence for this head")
    branch = proof["branch"]
    if (branch.get("tested") != head or branch.get("base") != base
            or not reference(branch.get("command"))):
        raise ValueError("require repository checks on the PR itself against the named base")
    if not reference(proof["functional"].get("tested")):
        raise ValueError("identify the actual functional build")
    if stage in ("merge", "landed"):
        approval = proof.get("approval")
        if (not isinstance(approval, dict) or approval.get("head") != head
                or approval.get("base") != base or not reference(approval.get("evidence"))):
            raise ValueError("missing exact senior approval")
        if any(state != "landed" for state in deps.values()):
            raise ValueError("predecessor still open")
    if stage == "landed":
        if (not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", str(proof.get("merge", "")))
                or not reference(proof.get("post_merge"))):
            raise ValueError("missing landed revision or post-merge evidence")


LEAD_KINDS = ("product", "design", "approach", "scope")
PREPARE_KINDS = ("sync", "security", "storage", "erase")
HELD_KINDS = ("deletion", "dns", "access", "money", "message", "release", "irreversible", "reserved")


def away_open(away, now):
    window = away.get("window")
    return bool(window) and (window.get("until") is None or now < window["until"])


def unattended(a, rows, now):
    """Window and decisions live beside the ledger. Only Archit's own words open or close it."""
    path = a.file.with_name(a.file.name + ".away")
    away = json.loads(path.read_text()) if path.exists() else {}
    window = away.get("window")
    def text(name):
        value = (getattr(a, name) or "").strip()
        if not value:
            raise ValueError(f"--{name} required")
        return value
    if a.action == "away":
        if window:
            raise ValueError("a window is already recorded: close it with back first")
        if a.until is not None and a.until <= now:
            raise ValueError("the end lies in the past")
        allowed = [x.strip() for x in a.allow or []]
        if not all(allowed):
            raise ValueError("name each allowed item")
        away["window"] = {"since": now, "until": a.until, "source": text("source"), "wake": text("wake"),
                          "allowed": allowed, "decisions": []}
    elif a.action == "decide":
        if not window or not away_open(away, now):
            raise ValueError("no unattended window is open: this decision is Archit's, or already within your authority")
        if len(a.tickets) != 1 or a.tickets[0] not in rows:
            raise ValueError("name one registered ticket")
        if a.kind not in LEAD_KINDS:
            if a.kind not in PREPARE_KINDS + HELD_KINDS:
                raise ValueError("--kind: " + ", ".join(LEAD_KINDS + PREPARE_KINDS + HELD_KINDS))
            if not a.allowed or a.allowed not in window["allowed"]:
                raise ValueError("prepare it on a branch, do not merge it, and keep it for Archit" if a.kind in PREPARE_KINDS
                                 else "waits for Archit: record a blocked row with --external archit")
        window["decisions"].append({"ticket": a.tickets[0], "kind": a.kind, "allowed": a.allowed, "at": now,
                                    **{k: text(k) for k in ("question", "options", "choice", "basis", "undo")}})
    else:
        if not window:
            raise ValueError("no unattended window is recorded")
        window.update(ended=now, ended_by=text("source"))
        away.setdefault("past", []).append(away.pop("window"))
        print(json.dumps({"decided": window["decisions"], "waits_for_archit": {
            k: r.get("blocker") for k, r in rows.items() if r.get("external") == "archit" and r.get("state") == "blocked"}}, indent=2))
    save(path, away)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("action", choices=["report", "groups", "gate", "add", "set", "check", "finish", "watch", "snapshot", "events", "live", "brief", "ack", "withdraw", "away", "decide", "back"])
    p.add_argument("tickets", nargs="*")
    for key in ("state", "owner", "session", "watch", "next", "evidence", "blocker", "resume"):
        p.add_argument("--" + key)
    p.add_argument("--role", choices=["junior", "senior", "lead", "architect", "helper"], default="senior")
    p.add_argument("--checked-at", type=int)
    dependency = p.add_mutually_exclusive_group()
    dependency.add_argument("--depends", action="append")
    dependency.add_argument("--external")
    p.add_argument("--decision")
    p.add_argument("--reservation")
    p.add_argument("--authority-gap")
    p.add_argument("--parallel")
    p.add_argument("--reconcile")
    p.add_argument("--outcome")
    p.add_argument("--intervention")
    p.add_argument("--handoff-proof")
    p.add_argument("--host-status", choices=sorted(WAIT_FLAGS | {"clear"}))
    p.add_argument("--report-id")
    p.add_argument("--reported-at", type=int)
    p.add_argument("--brief")
    p.add_argument("--receipt")
    p.add_argument("--stage", choices=["pickup", "verify", "approve", "merge", "landed"])
    p.add_argument("--head")
    p.add_argument("--base")
    p.add_argument("--groups", type=Path)
    p.add_argument("--ticket")
    p.add_argument("--closure")
    p.add_argument("--work-only", action="store_true")
    p.add_argument("--at", choices=STAGES, help="the step of this ticket that waits")
    p.add_argument("--pickup", type=Path, help="proof file that passes the pickup gate")
    p.add_argument("--pr", help="repo#number")
    p.add_argument("--separate", help="why a second junior or pull request is an independent release")
    p.add_argument("--unblocks", help="the other registered ticket it releases")
    for key in ("source", "wake", "kind", "question", "options", "choice", "basis", "undo", "allowed"):
        p.add_argument("--" + key)
    p.add_argument("--until", type=int)
    p.add_argument("--allow", action="append")
    a = p.parse_args()
    if a.action == "groups":
        try:
            results = closure_groups(json.loads(a.file.read_text()), a.base)
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        print(json.dumps(results, indent=2))
        return int(any(r["issues"] for r in results))
    if a.action == "gate":
        if not a.stage or a.tickets:
            p.error("gate needs --stage, --head and --base with a separate proof file")
        try:
            proof = json.loads(a.file.read_text())
            delivery_gate(proof, a.stage, a.head, a.base)
            if a.stage == "pickup":
                if a.work_only and not (a.groups or a.ticket):
                    print("Independent work only. No group closure commitment.")
                elif a.groups and a.ticket and not a.work_only:
                    check_commitment(json.loads(a.groups.read_text()), a.base, a.ticket, proof)
                else:
                    p.error("pickup requires --groups FILE --ticket KEY or explicit --work-only")
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        print(a.stage, a.head, a.base, "evidence complete")
        return 0
    previous = None
    while True:
        rows = json.loads(a.file.read_text()) if a.file.exists() else {}
        if a.action == "add" and a.tickets:
            for key in a.tickets:
                rows.setdefault(key, {"state": "pending"})
            save(a.file, rows)
            return 0
        if not rows:
            p.error("register the full assignment list first")
        if a.action in ("away", "decide", "back"):
            try:
                unattended(a, rows, int(time.time()))
            except ValueError as e:
                p.error(str(e))
            return 0
        if a.action in ("snapshot", "events", "live"):
            if a.action == "live":
                try:
                    reconcile_live(rows, json.load(sys.stdin), int(time.time()))
                except (ValueError, TypeError, KeyError) as e:
                    p.error(str(e))
                save(a.file, rows)
            if a.action == "events":
                try:
                    ingest(rows, json.load(sys.stdin), int(time.time()))
                except (ValueError, TypeError, KeyError) as e:
                    p.error(str(e))
                save(a.file, rows)
            path = a.file.with_name(a.file.name + ".away")
            away = json.loads(path.read_text()) if path.exists() else {}
            print(json.dumps(snapshot(rows, time.time()) | {"unattended": away_open(away, time.time())}))
            return 0
        if a.action in ("brief", "ack", "withdraw"):
            if len(a.tickets) != 1 or a.tickets[0] not in rows or not (a.brief or "").strip():
                p.error("registered key and nonempty brief required")
            row = rows[a.tickets[0]]
            if a.action != "withdraw" and (not a.session or a.session != row.get("session")):
                p.error("wrong recipient")
            if a.action == "brief":
                if row.get("state") != "active" or row.get("brief") or a.brief in row.get("brief_log", {}):
                    p.error("use a fresh revision on an active assignment with no pending brief")
                row.update(brief=a.brief, brief_at=int(time.time()), recipient=a.session)
            else:
                if row.get("brief") != a.brief:
                    p.error("wrong brief")
                log = row.setdefault("brief_log", {})
                if a.action == "ack":
                    if (row.get("recipient") != a.session or not (a.receipt or "").strip()
                            or any(v.get("receipt") == a.receipt for v in log.values())):
                        p.error("new receipt from the intended recipient required")
                    try:
                        reply = json.load(sys.stdin)
                    except ValueError:
                        p.error("pipe recipient reply metadata on stdin")
                    receipt = a.receipt.strip()
                    comment = re.fullmatch(r"https://github\.com/[\w.-]+/([\w.-]+)/pull/(\d+)#issuecomment-\d+", receipt)
                    if comment and f"{comment[1]}#{comment[2]}" != row.get("pr"):
                        p.error("the comment must stand on this assignment's own pull request: record it with --pr")
                    if (not isinstance(reply, dict) or receipt != a.receipt
                            or reply.get("role") != ("comment" if comment else "assistant") or reply.get("session") != a.session
                            or reply.get("id") != receipt or reply.get("brief") != a.brief
                            or type(reply.get("at")) is not int
                            or not row["brief_at"] <= reply["at"] <= int(time.time())
                            or receipt in (a.session, row.get("live_turn"), row.get("report_id"))
                            or re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", receipt)):
                        p.error("require a matching recipient reply after dispatch, not a turn ID")
                    log[a.brief] = dict(session=a.session, receipt=receipt, at=reply["at"])
                elif (a.evidence or "").strip():
                    log[a.brief] = dict(withdrawn=a.evidence)
                else:
                    p.error("withdrawal requires cancellation evidence")
                for field in ("brief", "brief_at", "recipient"):
                    del row[field]
            save(a.file, rows)
            return 0
        if a.action == "set":
            if len(a.tickets) != 1 or a.tickets[0] not in rows:
                p.error("set one registered assignment")
            if a.state not in ("active", "handoff", "idle", "blocked", "done"):
                p.error("state required")
            row = {k: v.strip() for k, v in vars(a).items() if isinstance(v, str) and k not in ("action", "report_id", "brief", "receipt")}
            now = int(time.time())
            old = rows[a.tickets[0]]
            if a.state == "done" and (problem := completion_issue(a.tickets[0], row, rows)):
                p.error(problem)
            if a.state == "blocked" and TICKET.fullmatch(a.tickets[0]) and (
                    a.checked_at is None or not fresh(a.checked_at, now) or
                    not all(row.get(k) for k in ("owner", "next", "blocker", "resume", "evidence")) or
                    not (a.external or a.depends or old.get("depends"))):
                p.error("blocked ticket needs owner, action, evidence, dependency, trigger and current checkpoint")
            due = recovery_due(old)
            if old.get("host_wait") and "wait_since" not in old:
                old["wait_since"] = old.get("observed", old.get("checked", now))
            if (old.get("host_wait") or (due is not None and now >= due)) and (
                    a.state != "active" or old.get("session") != a.session):
                if not (a.handoff_proof or "").strip():
                    p.error("record confirmed stop or explicit scope transfer with --handoff-proof")
            if old.get("handoff_log"):
                row["handoff_log"] = old["handoff_log"]
            if (a.handoff_proof or "").strip():
                row.setdefault("handoff_log", []).append(
                    dict(session=old.get("session"), proof=a.handoff_proof.strip(), at=now))
            if a.checked_at is not None and not old.get("checked", 0) <= a.checked_at <= now:
                p.error("invalid inspection time")
            row["checked"] = a.checked_at if a.checked_at is not None else old.get("checked", 0)
            if (row.get("owner") or "").casefold() in ("archit", "user"):
                p.error("keep a team owner responsible for the next action")
            if any((a.decision, a.reservation, a.authority_gap, a.parallel)) and row.get("external") != "archit":
                p.error("only use escalation fields with --external archit")
            if escalation_issue(row):
                p.error(escalation_issue(row))
            if a.external is not None:
                if a.state != "blocked" or not a.external.strip():
                    p.error("external dependency requires a blocked row and reason")
            elif a.groups:
                if a.state != "blocked" or a.depends:
                    p.error("--groups fills the waits of one blocked ticket, without --depends")
                try:
                    row["at"], row["releases"] = from_plan(json.loads(a.groups.read_text()), rows, a.tickets[0])
                except (ValueError, KeyError, OSError) as exc:
                    p.error("group plan: " + str(exc))
                row["depends"] = sorted(row["releases"])
            elif a.depends:
                named = dict(d.split("@", 1) if "@" in d else (d, "close") for d in a.depends)
                if not set(named.values()) <= set(STAGES):
                    p.error("--depends KEY or KEY@STEP with one of " + ", ".join(STAGES))
                a.depends, row["releases"] = list(named), named
                if a.state not in ("active", "blocked") or any(d not in rows or d == a.tickets[0] for d in a.depends):
                    p.error("register each dependency first")
                row["depends"] = a.depends
            elif a.state in ("active", "blocked") and old.get("depends") and not a.external:
                row["depends"] = old["depends"]
                for field in ("releases", "at"):
                    if field in old:
                        row.setdefault(field, old[field])
            if a.reconcile is not None and (a.state not in ("active", "blocked") or not a.reconcile.strip()
                                            or a.checked_at is None or not row.get("evidence")):
                p.error("reconciliation requires an active or blocked row, current inspection, evidence and disposition")
            if a.state in ("active", "blocked"):
                if a.reconcile is not None:
                    row["reviewed_outcomes"] = {
                        key: rows[key]["outcomes"][-1] for key in row.get("depends", [])
                        if rows.get(key, {}).get("outcomes")}
                else:
                    # A poll or a rewritten blocker cannot silently acknowledge new work.
                    if old.get("state") in ("active", "blocked") and set(old.get("depends", [])) - set(row.get("depends", [])):
                        p.error("record --reconcile when removing a dependency from a continuing hold")
                    for field in ("reviewed_outcomes", "reconcile"):
                        if field in old:
                            row[field] = old[field]
            if a.outcome and (a.state not in ("active", "blocked") or not a.evidence or
                              not re.fullmatch(r"(criterion|merge|dependency):[A-Za-z0-9._/-]+@[a-f0-9]{7,40}", a.outcome)):
                p.error("expected criterion, merge or dependency with ID@revision and evidence")
            if old.get("brief") and (a.state in ("done", "blocked") or old["recipient"] != a.session):
                p.error("resolve pending brief before closing or changing recipient")
            for field in ("brief", "brief_at", "recipient", "brief_log", "advanced", "outcomes", "intervention", "intervened"):
                if field in old:
                    row[field] = old[field]
            if bool(a.separate) != bool(a.unblocks):
                p.error("--separate and --unblocks belong together")
            if a.pr and not re.fullmatch(r"[\w.-]+#[1-9][0-9]*", a.pr):
                p.error("--pr as repo#number")
            if a.pr and old.get("pr") and a.pr != old["pr"] and a.pr.split("#")[0] == old["pr"].split("#")[0] and not separate_ok(rows, a.tickets[0], row):
                p.error("second pull request of this ticket: keep to " + old["pr"] + ", or --separate REASON --unblocks TICKET")
            for field in ("pickup", "pr", "separate", "unblocks"):
                if field in old:
                    row.setdefault(field, old[field])
            if a.pickup:
                try:
                    proof = json.loads(a.pickup.read_text())
                    delivery_gate(proof, "pickup", proof.get("head"), proof.get("base"))
                except (ValueError, OSError, AttributeError) as exc:
                    p.error("pickup gate: " + str(exc))
                row["pickup"] = {"head": proof["head"], "base": proof["base"], "criteria": proof["dispatch"], "at": now}
            if a.state == "active" and ticket_of(a.tickets[0]) and a.session != old.get("session"):
                if a.role == "junior" and not row.get("pickup"):
                    p.error("no junior starts on a ticket without --pickup PROOF that passes the gate")
                if problem := structure_issue(rows, a.tickets[0], row):
                    p.error(problem)
            if a.state == "active" and a.pr and a.pr != old.get("pr") and (problem := structure_issue(rows, a.tickets[0], row)):
                p.error(problem)
            if row.get("session") and row["session"] == old.get("session"):
                for field in ("report_id", "reported", "cursor", "host_wait", "wait_since"):
                    if field in old:
                        row[field] = old[field]
            if a.host_status is not None:
                if (a.state != "active" or a.checked_at is None or not a.session
                        or old.get("session") != a.session):
                    p.error("direct host status requires an inspected active session")
                host_status(row, [] if a.host_status == "clear" else [a.host_status], now)
            if a.report_id is not None or a.reported_at is not None:
                event = (a.report_id or "").strip()
                stamp = a.reported_at
                if not event or stamp is None or not 0 < stamp <= now or not row.get("session"):
                    p.error("supply session, report ID and original event time")
                if stamp < row.get("reported", 0) or (event == row.get("report_id") and stamp != row.get("reported")):
                    p.error("stale or retimed report")
                row.update(report_id=event, reported=stamp)
            if a.state == "active" and old.get("state") == "handoff" and a.report_id == old.get("report_id"):
                p.error("new dispatch required after handoff")
            if a.state == "active" and old.get("state") == "handoff" and not a.report_id:
                p.error("missing dispatch")
            if a.state == "active" and not row.get("reported"):
                p.error("first registration needs a dispatch or report event")
            if a.state == "active":
                row.setdefault("advanced", row["reported"])
                if a.intervention and a.intervention.strip():
                    row["intervened"] = now
            if a.outcome and a.outcome not in row.get("outcomes", []):
                row.setdefault("outcomes", []).append(a.outcome)
                row["advanced"] = now
            rows[a.tickets[0]] = row
            save(a.file, rows)
            return 0
        if a.action == "report":
            try:
                problems = report_issues(rows, json.load(sys.stdin), int(time.time()))
            except ValueError as exc:
                p.error(str(exc))
            print("\n".join(problems) or "Reconciliation passed")
            return int(bool(problems))
        problems = inspect(rows, time.time(), a.action == "finish")
        if a.action != "watch":
            print("\n".join(problems) or "All assignments accounted for", flush=True)
            return int(bool(problems))
        if problems != previous:
            if problems or previous:
                print("\n".join(problems) or "Supervision restored", flush=True)
            previous = problems
        if not problems and all(r["state"] == "done" for r in rows.values()):
            print("All assignments accounted for", flush=True)
            return 0
        time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
