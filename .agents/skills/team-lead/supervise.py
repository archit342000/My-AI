"""Local, single-writer supervision ledger. No network, credentials or repo writes."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time


def inspect(rows, now, final=False):
    issues = []
    for ticket, row in rows.items():
        state = row.get("state")
        if state == "done" and row.get("evidence"):
            continue
        if not all(str(row.get(k) or "").strip() for k in ("owner", "next", "evidence")):
            reason = "missing owner, action or evidence"
        elif state == "blocked" and row.get("blocker") and row.get("resume"):
            continue
        elif state != "active":
            reason = "unhandled " + str(state)
        elif not row.get("session") or not row.get("watch"):
            reason = "missing session or watch"
        elif not 0 <= now - row["checked"] < row["limit"]:
            reason = "check overdue or invalid clock"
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
    p.add_argument("--role", choices=["junior", "senior"], default="senior")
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
            row = {k: v.strip() for k, v in vars(a).items() if isinstance(v, str) and k != "action"}
            row.update(checked=int(time.time()), limit=600 if a.role == "junior" else 900)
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
        time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
