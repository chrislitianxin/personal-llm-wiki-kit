#!/usr/bin/env python3
"""Weekly wiki read counts per page and per session kind, from state/reads.jsonl.

The log is written by the PostToolUse hook in hooks/wiki-readlog (see INSTALL.md).

Usage:
  python3 scripts/read_report.py                 # last 4 ISO weeks, markdown
  python3 scripts/read_report.py --weeks 12
  python3 scripts/read_report.py --kind interactive --top 30
  python3 scripts/read_report.py --unread        # content pages with no read in the window
  python3 scripts/read_report.py --json
"""
import argparse
import collections
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "state", "reads.jsonl")
KINDS = ("interactive", "nightly", "scheduled")
CONTENT_DIRS = ("wiki/projects", "wiki/repos", "wiki/concepts", "wiki/decisions", "wiki/people", "wiki/meta")
NOISE_PREFIXES = ("scratch/", "state/", ".git/", "Users/")


def iso_week(ts):
    d = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).date()
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def load(path, since):
    rows, bad = [], 0
    try:
        fh = open(path, encoding="utf-8")
    except FileNotFoundError:
        return rows, bad
    with fh:
        for line in fh:
            try:
                r = json.loads(line)
                if r["ts"][:10] < since:
                    continue
                rows.append(r)
            except (ValueError, KeyError):
                bad += 1
    return rows, bad


def content_pages():
    pages = []
    for d in CONTENT_DIRS:
        base = os.path.join(ROOT, d)
        for dirpath, _, files in os.walk(base):
            for f in files:
                if f.endswith(".md"):
                    pages.append(os.path.relpath(os.path.join(dirpath, f), ROOT))
    return sorted(pages)


def covered(page, read_paths):
    """A page counts as read if it was read directly, not via a directory listing or grep."""
    return page in read_paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=LOG)
    ap.add_argument("--weeks", type=int, default=4)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--kind", choices=KINDS)
    ap.add_argument("--unread", action="store_true")
    ap.add_argument("--include-writes", action="store_true", help="count Bash calls flagged as writes")
    ap.add_argument("--include-noise", action="store_true", help="keep scratch/ and state/ paths")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    since = (monday - dt.timedelta(weeks=a.weeks - 1)).isoformat()
    rows, bad = load(a.log, since)
    rows = [r for r in rows
            if (a.include_writes or not r.get("w"))
            and (a.include_noise or not r.get("path", "").startswith(NOISE_PREFIXES))]

    weeks = sorted({iso_week(r["ts"]) for r in rows})
    by_week_kind = collections.defaultdict(collections.Counter)
    sessions_week_kind = collections.defaultdict(lambda: collections.defaultdict(set))
    page_kind = collections.defaultdict(collections.Counter)
    page_sessions = collections.defaultdict(set)
    for r in rows:
        k = r.get("kind", "interactive")
        w = iso_week(r["ts"])
        by_week_kind[w][k] += 1
        sessions_week_kind[w][k].add(r.get("session_id"))
        page_kind[r["path"]][k] += 1
        if k == (a.kind or k):
            page_sessions[r["path"]].add(r.get("session_id"))

    def total(p):
        return page_kind[p][a.kind] if a.kind else sum(page_kind[p].values())

    top = sorted((p for p in page_kind if total(p)), key=lambda p: (-total(p), p))[: a.top]
    read_by_kind = {p for p in page_kind if (page_kind[p][a.kind] if a.kind else True)}
    unread = [p for p in content_pages() if not covered(p, read_by_kind)] if a.unread else []

    if a.json:
        json.dump(dict(
            since=since, log=a.log, rows=len(rows), malformed=bad,
            weeks={w: dict(calls=dict(by_week_kind[w]),
                           sessions={k: len(v) for k, v in sessions_week_kind[w].items()}) for w in weeks},
            top=[dict(path=p, total=total(p), sessions=len(page_sessions[p]), by_kind=dict(page_kind[p])) for p in top],
            unread=unread,
        ), sys.stdout, indent=1)
        print()
        return

    print(f"# Wiki reads since {since}" + (f" ({a.kind})" if a.kind else ""))
    print(f"\n{len(rows)} logged reads from `{os.path.relpath(a.log, ROOT)}`" + (f", {bad} malformed lines skipped" if bad else "") + ".")
    if not rows:
        print("\nNo reads logged in this window. Check that the hook is registered in ~/.claude/settings.json.")
        return
    print("\n## Per week (calls / sessions)\n")
    print("| Week | " + " | ".join(KINDS) + " |")
    print("|---|" + "---|" * len(KINDS))
    for w in weeks:
        cells = [f"{by_week_kind[w][k]} / {len(sessions_week_kind[w][k])}" for k in KINDS]
        print(f"| {w} | " + " | ".join(cells) + " |")
    print(f"\n## Top {len(top)} paths\n")
    print("| Reads | Sessions | Path | " + " | ".join(KINDS) + " |")
    print("|---|---|---|" + "---|" * len(KINDS))
    for p in top:
        print(f"| {total(p)} | {len(page_sessions[p])} | `{p}` | " + " | ".join(str(page_kind[p][k]) for k in KINDS) + " |")
    if a.unread:
        print(f"\n## Content pages with no direct read ({len(unread)})\n")
        for p in unread:
            print(f"- `{p}`")


if __name__ == "__main__":
    main()
