"""Local, single-writer supervision ledger. No network, credentials or repo writes."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time


LIMIT = 600
STALL = 2 * LIMIT


def progress_deadline(row):
    if row.get("role") == "lead":
        return float("inf")
    return max(row.get("advanced", 0) + STALL, row.get("intervened", 0) + LIMIT)


def fresh(value, now):
    return type(value) is int and 0 <= now - value < LIMIT


def inspect(rows, now, final=False):
    issues = []
    for ticket, row in rows.items():
        state = row.get("state")
        if state == "done" and row.get("evidence"):
            continue
        if not all(str(row.get(k) or "").strip() for k in ("owner", "next", "evidence")):
            reason = "missing owner, action or evidence"
        elif not fresh(row.get("checked"), now):
            reason = "check overdue or invalid clock"
        elif state == "blocked" and row.get("blocker") and row.get("resume"):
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("action", choices=["add", "set", "check", "finish", "watch"])
    p.add_argument("tickets", nargs="*")
    for key in ("state", "owner", "session", "watch", "next", "evidence", "blocker", "resume"):
        p.add_argument("--" + key)
    p.add_argument("--role", choices=["junior", "senior", "lead", "architect", "helper"], default="senior")
    p.add_argument("--outcome")
    p.add_argument("--intervention")
    p.add_argument("--report-id")
    p.add_argument("--reported-at", type=int)
    a = p.parse_args()
    while True:
        rows = json.loads(a.file.read_text()) if a.file.exists() else {}
        if a.action == "add" and a.tickets:
            for key in a.tickets:
                rows.setdefault(key, {"state": "pending"})
            save(a.file, rows)
            return 0
        if not rows:
            p.error("register the full assignment list first")
        if a.action == "set":
            if len(a.tickets) != 1 or a.tickets[0] not in rows:
                p.error("set one registered assignment")
            if a.state not in ("active", "handoff", "idle", "blocked", "done"):
                p.error("state required")
            row = {k: v.strip() for k, v in vars(a).items() if isinstance(v, str) and k not in ("action", "report_id")}
            now = int(time.time())
            row["checked"] = now
            old = rows[a.tickets[0]]
            for field in ("advanced", "outcomes", "intervention", "intervened"):
                if field in old:
                    row[field] = old[field]
            if row.get("session") and row["session"] == old.get("session"):
                for field in ("report_id", "reported"):
                    if field in old:
                        row[field] = old[field]
            if a.report_id is not None or a.reported_at is not None:
                event = (a.report_id or "").strip()
                stamp = a.reported_at
                if not event or stamp is None or not 0 < stamp <= now or not row.get("session"):
                    p.error("supply session, report ID and original event time")
                if stamp < row.get("reported", 0) or (event == row.get("report_id") and stamp != row.get("reported")):
                    p.error("stale or retimed report")
                row.update(report_id=event, reported=stamp)
            if a.state == "active" and not row.get("reported"):
                p.error("first registration needs a dispatch or report event")
            if a.state == "active":
                row.setdefault("advanced", row["reported"])
                if row.get("outcome") and row["outcome"] not in row.get("outcomes", []):
                    row.setdefault("outcomes", []).append(row["outcome"])
                    row["advanced"] = now
                if a.intervention and a.intervention.strip():
                    row["intervened"] = now
            rows[a.tickets[0]] = row
            save(a.file, rows)
            return 0
        problems = inspect(rows, time.time(), a.action == "finish")
        if problems:
            print(*problems, sep="\n", flush=True)
            return 1
        if a.action != "watch" or not any(r["state"] == "active" for r in rows.values()):
            print("All assignments accounted for", flush=True)
            return 0
        deadline = min(r["checked"] if r["state"] == "blocked" else min(r["checked"], r["reported"])
                       for r in rows.values() if r["state"] in ("active", "blocked")) + LIMIT
        deadline = min(deadline, min(progress_deadline(r) for r in rows.values() if r["state"] == "active"))
        time.sleep(max(0, min(5, deadline - time.time())))


if __name__ == "__main__":
    raise SystemExit(main())
