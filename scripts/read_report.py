#!/usr/bin/env python3
"""Weekly wiki read counts per page and per session kind, from state/reads.jsonl.

The log is written by the wiki-readlog PostToolUse hook (hooks/wiki-readlog in the kit).

Usage:
  python3 scripts/read_report.py                 # last 4 ISO weeks, markdown
  python3 scripts/read_report.py --weeks 12
  python3 scripts/read_report.py --kind interactive --top 30
  python3 scripts/read_report.py --unread        # content pages under wiki/ with no direct read
  python3 scripts/read_report.py --json

Weeks are local-time ISO weeks. --unread is held back until the log covers 28 days
(override with --force); a shorter log lists pages that simply have not come up yet.

Exit codes: 0 report printed, 1 no reads in the window (no --unread list is printed then).
"""
import argparse
import collections
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.environ.get("WIKI_READS_LOG") or os.path.join(ROOT, "state", "reads.jsonl")
KINDS = ("interactive", "nightly", "scheduled", "pr-review")
NOISE_PREFIXES = ("scratch/", "state/", ".git/")
MIN_UNREAD_DAYS = 28


def iso_week(day):
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def local_day(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date()


def parse_row(line, since, first):
    r = json.loads(line)
    if not isinstance(r, dict):
        raise ValueError("not an object")
    ts, path = r.get("ts"), r.get("path")
    if not isinstance(ts, str) or not isinstance(path, str) or not path:
        raise ValueError("missing ts or path")
    day = local_day(ts)
    if first[0] is None or day < first[0]:
        first[0] = day
    if day < since:
        return None
    kind = r.get("kind")
    r["kind"] = kind if isinstance(kind, str) and kind else "interactive"
    r["_week"] = iso_week(day)
    return r


def load(path, since):
    """Rows in the window, malformed line count, and the first day in the whole log."""
    rows, bad, first = [], 0, [None]
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return None, 0, None
    with fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                r = parse_row(line, since, first)
            except (ValueError, TypeError, AttributeError):
                bad += 1
                continue
            if r is not None:
                rows.append(r)
    return rows, bad, first[0]


def case_insensitive_fs():
    alt = os.path.join(os.path.dirname(ROOT), os.path.basename(ROOT).swapcase())
    try:
        return alt != ROOT and os.path.samefile(ROOT, alt)
    except OSError:
        return False


def content_pages():
    base = os.path.join(ROOT, "wiki")
    pages = []
    for dirpath, _, files in os.walk(base):
        for f in files:
            if f.endswith(".md"):
                pages.append(os.path.relpath(os.path.join(dirpath, f), ROOT))
    return sorted(pages)


def weeks_arg(v):
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=LOG, help="default: $WIKI_READS_LOG or <wiki>/state/reads.jsonl")
    ap.add_argument("--weeks", type=weeks_arg, default=4)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--kind", choices=KINDS, help="count only this session kind")
    ap.add_argument("--unread", action="store_true")
    ap.add_argument("--force", action="store_true", help=f"list --unread even when the log covers under {MIN_UNREAD_DAYS} days")
    ap.add_argument("--include-writes", action="store_true", help="count Bash calls flagged as writes")
    ap.add_argument("--include-noise", action="store_true", help="keep " + ", ".join(NOISE_PREFIXES) + " paths")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    since = monday - dt.timedelta(weeks=a.weeks - 1)
    rows, bad, first_day = load(a.log, since)
    days_logged = (today - first_day).days + 1 if first_day else 0
    missing = rows is None
    rows = [r for r in rows or []
            if (a.include_writes or not r.get("w"))
            and (a.include_noise or not r["path"].startswith(NOISE_PREFIXES))
            and (not a.kind or r["kind"] == a.kind)]

    weeks = [iso_week(since + dt.timedelta(weeks=i)) for i in range(a.weeks)]
    by_week_kind = collections.defaultdict(collections.Counter)
    sessions_week_kind = collections.defaultdict(lambda: collections.defaultdict(set))
    page_kind = collections.defaultdict(collections.Counter)
    page_sessions = collections.defaultdict(set)
    for r in rows:
        by_week_kind[r["_week"]][r["kind"]] += 1
        sessions_week_kind[r["_week"]][r["kind"]].add(r.get("session_id"))
        page_kind[r["path"]][r["kind"]] += 1
        page_sessions[r["path"]].add(r.get("session_id"))

    kinds = (a.kind,) if a.kind else KINDS
    total = {p: sum(c.values()) for p, c in page_kind.items()}
    top = sorted(total, key=lambda p: (-total[p], p))[: a.top]
    unread, unread_held = None, False
    if a.unread and rows:
        if days_logged < MIN_UNREAD_DAYS and not a.force:
            unread_held = True
        else:
            fold = case_insensitive_fs()
            seen = {p.lower() for p in page_kind} if fold else set(page_kind)
            unread = [p for p in content_pages() if (p.lower() if fold else p) not in seen]

    if a.json:
        json.dump(dict(
            since=since.isoformat(), log=a.log, log_found=not missing, kind=a.kind,
            first_day=first_day.isoformat() if first_day else None, days_logged=days_logged,
            rows=len(rows), malformed=bad,
            weeks={w: dict(calls=dict(by_week_kind[w]),
                           sessions={k: len(v) for k, v in sessions_week_kind[w].items()}) for w in weeks},
            top=[dict(path=p, total=total[p], sessions=len(page_sessions[p]), by_kind=dict(page_kind[p])) for p in top],
            unread=unread, unread_held=unread_held,
        ), sys.stdout, indent=1)
        print()
        return 0 if rows else 1

    print(f"# Wiki reads since {since.isoformat()}" + (f" ({a.kind})" if a.kind else ""))
    if missing:
        print(f"\nNo log at `{a.log}`. Check that the wiki-readlog hook is registered in ~/.claude/settings.json.")
        return 1
    print(f"\n{len(rows)} logged reads from `{a.log}`" + (f", {bad} malformed lines skipped" if bad else "") + ".")
    if first_day:
        print(f"The log starts on {first_day.isoformat()} ({days_logged} day{'s' if days_logged != 1 else ''} of data).")
    if not rows:
        print("\nNo reads in this window" + (" for this kind" if a.kind else "") + ".")
        return 1
    print("\n## Per week (calls / sessions)\n")
    print("| Week | " + " | ".join(kinds) + " |")
    print("|---|" + "---|" * len(kinds))
    for w in weeks:
        cells = [f"{by_week_kind[w][k]} / {len(sessions_week_kind[w][k])}" for k in kinds]
        print(f"| {w} | " + " | ".join(cells) + " |")
    print(f"\n## Top {len(top)} paths\n")
    print("| Reads | Sessions | Path | " + " | ".join(kinds) + " |")
    print("|---|---|---|" + "---|" * len(kinds))
    for p in top:
        print(f"| {total[p]} | {len(page_sessions[p])} | `{p}` | " + " | ".join(str(page_kind[p][k]) for k in kinds) + " |")
    if unread_held:
        print(f"\n`--unread` held back: the log covers {days_logged} day{'s' if days_logged != 1 else ''}, under {MIN_UNREAD_DAYS}. Pass `--force` to list anyway.")
    if unread is not None:
        print(f"\n## Pages under wiki/ with no direct read ({len(unread)})\n")
        print("A grep over a directory does not count as a read of the pages in it.\n")
        for p in unread:
            print(f"- `{p}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
