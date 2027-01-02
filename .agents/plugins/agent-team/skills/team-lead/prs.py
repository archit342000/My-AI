#!/usr/bin/env python3
"""Every open pull request of the repositories, without a list kept by hand. Reads only (REST, so it works in cloud sessions).

  prs.py look OWNER/REPO...                          what waits right now, then ends
  prs.py wait OWNER/REPO... --state FILE [--minutes 10] ends at the first new one of these, or after the time (10 at most):
    QUESTION   somebody waits for an answer ("Status: needs a decision" or "blocked", or a question in a note)
    MERGE      approved at the present head
    STALE      approved, but the head has moved since
    TAKE       handed over and nobody has begun after 10 minutes: another senior takes it
    QUIET      nothing pushed or written for 12 minutes, and it waits for nobody
  --ignore REPO#NUMBER leaves one out (a page, a pull request of somebody else).

What the comments have to look like (handbook.md): a question begins with "Status: needs a decision", an answer with who gives
it ("From the senior", "Lead:"), a senior who begins a check writes "checking since HH:MM". Exit 4: GitHub cannot be read.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime

TAKE, QUIET = 600, 720
HEADLINE = re.compile(r"(?im)^\W*status:\W*(needs a decision|blocked)")
ASKS = re.compile(r"(?i)(waiting (?:on|for) your (?:word|answer|yes)|\bmay i\b|\bquestion:|\bquestion\*\*|still open: .{0,80}\?)")
ANSWER = re.compile(r"(?i)^\W*(?:\*\*)?\W*(?:from (?:your|the|ac|brag|cour)|(?:the )?(?:senior|lead|architect)\b|to the junior|decided|answer)")
HANDED = re.compile(r"(?i)(hand-?(?:over|off)\b(?! comment)|ready for the senior|^\W*status:\W*done)", re.M)
APPROVED = re.compile(r"(?i)(^\W*#+ *approval|status:\W*approved|approved at)", re.M)
NOT_APPROVED = re.compile(r"(?i)(not an approval|no approval|is not approved)")
BEGUN = re.compile(r"(?i)checking since")
RETURNED = re.compile(r"(?i)(^\W*(?:\*\*)?(?:senior\W+)?(?:first |second )?return\b|return \d of)", re.M)
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def plain(body):
    """A comment without quotes and code, which belong to somebody else."""
    body = re.sub(r"```.*?(```|\Z)", "", body or "", flags=re.S)
    return "\n".join(line for line in body.splitlines() if not line.lstrip().startswith(">"))


def top(body):
    """The first three written lines: a hand-over says so at the top, further down it is only mentioned."""
    return "\n".join([x for x in body.splitlines() if x.strip()][:3])


def line(body, pattern):
    found = pattern.search(body)
    start = body.rfind("\n", 0, found.start()) + 1 if found else 0
    return re.sub(r"\s+", " ", body[start:start + 220]).strip(" *#_")[:160]


def judge(pr, comments, now):
    """What one pull request waits for: (kind, text, since) or None. `pr`: head, body, moved (last push seen)."""
    notes = [(when(c["created_at"]), plain(c["body"])) for c in comments]
    for i in range(len(notes) - 1, -1, -1):
        at, body = notes[i]
        later = [b for _, b in notes[i + 1:]]
        if APPROVED.search(body) and not NOT_APPROVED.search(body[:400]) and not HEADLINE.search(body):
            shas = SHA.findall(body)
            if any(pr["head"].startswith(s) for s in shas):
                return "MERGE", "approved at " + pr["head"][:10], at
            if shas:
                return "STALE", "approved at " + shas[0][:10] + ", head is " + pr["head"][:10], at
        if any(ANSWER.match(b) for b in later):
            break
        if HEADLINE.search(body):
            return "QUESTION", line(body, HEADLINE), at
        if not ANSWER.match(body) and ASKS.search(body):
            return "QUESTION", line(body, ASKS), at
        if HANDED.search(top(body)) and not ANSWER.match(body):
            if any(BEGUN.search(b) or RETURNED.search(b) for b in later):
                break
            return ("TAKE" if now - at >= TAKE else "HANDED"), line(body, HANDED), at
        if BEGUN.search(body) or RETURNED.search(body) or ANSWER.match(body):
            break
    if HEADLINE.search("\n".join((pr.get("body") or "").splitlines()[:12])):
        return "QUESTION", "in the description: " + line(pr["body"], HEADLINE), pr["moved"]
    last = max([pr["moved"]] + [at for at, _ in notes])
    if now - last >= QUIET:
        return "QUIET", "nothing pushed or written", last
    return None


def api(path):
    out = subprocess.run(["gh", "api", "--method", "GET", "--paginate", path], text=True, capture_output=True, timeout=60)
    if out.returncode:
        raise OSError(out.stderr.strip()[:200])
    text, rows, at = out.stdout.strip(), [], 0
    while at < len(text):  # --paginate prints one array after the other
        part, end = json.JSONDecoder().raw_decode(text, at)
        rows += part
        at = end
        while at < len(text) and text[at].isspace():
            at += 1
    return rows


def read(repos, ignore, state, now):
    """All open pull requests with what they wait for. Comments are fetched only for what has moved."""
    found = {}
    for repo in repos:
        for p in api(f"repos/{repo}/pulls?state=open&per_page=100"):
            key = f"{repo.split('/')[1]}#{p['number']}"
            if key in ignore or f"{repo}#{p['number']}" in ignore:
                continue
            old = state.get(key, {})
            head = p["head"]["sha"]
            row = {"head": head, "updated": p["updated_at"], "title": p["title"], "branch": p["head"]["ref"], "body": p["body"] or "",
                   "moved": old["moved"] if old.get("head") == head else (now if old else when(p["updated_at"])), "told": old.get("told")}
            if old.get("updated") == p["updated_at"] and "comments" in old:
                row["comments"] = old["comments"]
            else:
                row["comments"] = [{"created_at": c["created_at"], "body": c["body"]}
                                   for c in api(f"repos/{repo}/issues/{p['number']}/comments?per_page=100")]
            row["waits"] = judge(row, row["comments"], now)
            found[key] = row
    return found


def show(key, row, now):
    kind, text, since = row["waits"]
    return f"{kind} {key} {row['branch']} ({int((now - since) / 60)} min, {row['title'][:50]}): {text}"


def news(rows):
    """What was not told yet. The same wait is told once; a new comment or head makes it new."""
    return [k for k, r in rows.items() if r["waits"] and r["waits"][0] not in ("HANDED", "QUIET")
            and r["told"] != [r["waits"][0], r["head"], r["waits"][2]]]


def save(path, rows):
    with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(os.path.abspath(path)), delete=False) as f:
        json.dump(rows, f)
    os.replace(f.name, path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("look", "wait"))
    p.add_argument("repos", nargs="+")
    p.add_argument("--state")
    p.add_argument("--minutes", type=float, default=10)
    p.add_argument("--ignore", action="append", default=[])
    a = p.parse_args()
    if a.what == "wait" and not a.state:
        p.error("wait needs --state")
    if any(r.count("/") != 1 for r in a.repos):
        p.error("repositories as OWNER/REPO")
    rows = {}
    if a.state and os.path.exists(a.state):
        with open(a.state) as f:
            rows = json.load(f)
    end, failed = time.time() + min(a.minutes, 10) * 60, 0
    while True:
        now = time.time()
        try:
            rows = read(a.repos, set(a.ignore), rows, now)
            failed = 0
        except (OSError, subprocess.TimeoutExpired, ValueError) as error:
            failed += 1
            if failed >= 5 or a.what == "look":
                print(f"BLIND: GitHub cannot be read: {error}")
                return 4
        else:
            order = ("QUESTION", "MERGE", "STALE", "TAKE", "HANDED", "QUIET")
            waiting = sorted((k for k, r in rows.items() if r["waits"]), key=lambda k: (order.index(rows[k]["waits"][0]), k))
            if a.what == "look":
                print("\n".join(show(k, rows[k], now) for k in waiting) or "nothing waits")
                return 0
            fresh = set(news(rows))
            over = now >= end
            if fresh or over:
                print("\n".join(show(k, rows[k], now) for k in waiting if k in fresh or over) or "nothing waits")
                for k in fresh:
                    rows[k]["told"] = [rows[k]["waits"][0], rows[k]["head"], rows[k]["waits"][2]]
                save(a.state, rows)
                return 0
            save(a.state, rows)
        time.sleep(max(0, min(float(os.environ.get("PRS_EVERY", 60)), end - time.time())))


if __name__ == "__main__":
    sys.exit(main())
