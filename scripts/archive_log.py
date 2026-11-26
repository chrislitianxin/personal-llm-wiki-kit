#!/usr/bin/env python3
"""Move log.md entries older than N days into log-archive/.

  archive_log.py [--wiki-root R] [--days 90] [--today YYYY-MM-DD] [--dry-run]

The default of 90 days matches the nightly's dedup window, so the nightly's
log fallback still finds every id it needs in log.md.

Entries go to log-archive/<first-date>_to_<last-date>.md, in log order. An
entry whose full text is already in an archive file is dropped from log.md
without being written twice, so a re-run moves nothing.

Refuses to run while any "Processed ..." id in the entries to be moved is
missing from state/processed.json: the nightly's dedup must not lose ids.
"""
import argparse, datetime, glob, os, re, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import processed_state as ps  # noqa: E402

ENTRY = re.compile(r"(?m)^(?=## \[\d{4}-\d{2}-\d{2}\])")
POINTER = re.compile(r"(?m)^Entries dated before \d{4}-\d{2}-\d{2} are in \[log-archive/\]\(log-archive/\)\.$")


def atomic_write(path, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp.", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wiki-root")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--today", type=ps.iso_date)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    root = ps.wiki_root(a.wiki_root)
    today = datetime.date.fromisoformat(a.today) if a.today else datetime.date.today()
    cutoff = (today - datetime.timedelta(days=a.days)).isoformat()

    log_path = os.path.join(root, "log.md")
    if not os.path.isfile(log_path):
        print(f"archive_log: no log.md in {root}", file=sys.stderr)
        return 1
    text = open(log_path, encoding="utf-8").read()
    parts = ENTRY.split(text)
    preamble, entries = parts[0], parts[1:]
    old = [e for e in entries if e[4:14] < cutoff]
    keep = [e for e in entries if e[4:14] >= cutoff]
    if not old:
        print(f"archive_log: nothing older than {cutoff}")
        return 0

    state = ps.load(root)
    missing = []
    for e in old:
        for line in e.splitlines():
            for key, kind in ps.LINE_KEYS.items():
                if line.startswith(key):
                    missing += [(kind, i) for i in ps.parse_ids(kind, line[len(key):]) if i not in state[kind]]
    if missing:
        print(f"archive_log: refusing, {len(missing)} processed ids in old entries are not in state/processed.json "
              f"(run processed_state.py migrate first): {missing[:3]}", file=sys.stderr)
        return 1

    archive_dir = os.path.join(root, "log-archive")
    archived = set()
    for p in glob.glob(os.path.join(archive_dir, "*.md")):
        for e in ENTRY.split(open(p, encoding="utf-8", errors="replace").read())[1:]:
            archived.add(e.strip())
    to_write = [e for e in old if e.strip() not in archived]
    dates = sorted(e[4:14] for e in old)
    new_cut = min(e[4:14] for e in keep) if keep else today.isoformat()

    if POINTER.search(preamble):
        preamble = POINTER.sub(f"Entries dated before {new_cut} are in [log-archive/](log-archive/).", preamble)
    else:
        preamble = preamble.rstrip("\n") + f"\n\nEntries dated before {new_cut} are in [log-archive/](log-archive/).\n\n"

    old_chars = sum(map(len, old))
    print(f"archive_log: {len(old)} entries ({old_chars} chars) dated {dates[0]}..{dates[-1]} older than {cutoff}; "
          f"{len(to_write)} to write, {len(old) - len(to_write)} already archived; log.md {len(text)} -> "
          f"{len(preamble) + sum(map(len, keep))} chars")
    if a.dry_run:
        return 0

    if to_write:
        os.makedirs(archive_dir, exist_ok=True)
        wd = sorted(e[4:14] for e in to_write)
        dest = os.path.join(archive_dir, f"{wd[0]}_to_{wd[-1]}.md")
        body = "".join(e if e.endswith("\n") else e + "\n" for e in to_write)
        if os.path.exists(dest):
            body = open(dest, encoding="utf-8").read().rstrip("\n") + "\n\n" + body
        else:
            body = f"# Wiki ops log archive, {wd[0]} to {wd[-1]}\n\nMoved out of log.md on {today.isoformat()}.\n\n" + body
        atomic_write(dest, body)
        print("archive_log: wrote", os.path.relpath(dest, root))
    atomic_write(log_path, preamble + "".join(keep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
