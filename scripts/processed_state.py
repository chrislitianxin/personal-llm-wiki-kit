#!/usr/bin/env python3
"""Nightly dedup state: the Slack thread timestamps, PR ids and Drive note ids
that wiki runs have already processed.

The state lives in state/processed.json. Before it existed, the ids were kept
as "Processed ..." lines inside log.md entries; `migrate` copies those lines
into the state file and `strip-log` removes them from the log afterwards.

  processed_state.py migrate     [--wiki-root R] [--dry-run] [--add-only]
  processed_state.py headers     [--days 90]   print nightly entry headers, newest last
  processed_state.py seen        [--days 90] [--nightly-only] [--out-dir DIR]
  processed_state.py add         --date YYYY-MM-DD [--slack a,b] [--pr r#1,r#2]
                                 [--drive id,id] [--drive-skipped id,id] [--kind nightly]
  processed_state.py check-log   [--allow-unparsed N]
  processed_state.py strip-log   [--dry-run] [--backup PATH] [--allow-unparsed N]
  processed_state.py export-lines --since YYYY-MM-DD

Each state entry is [latest date seen, "n" if any nightly run processed it else "o"].

`migrate` rebuilds the state from the log, so an id removed from the log leaves
the seen sets. Once `add` or `strip-log` has run, the state holds ids the log
does not (flag `records_outside_log`), and a rebuild would drop them: `migrate`
then refuses unless given `--add-only`, which only adds ids from the log.
The Drive kinds fill only when the nightly's Drive pass is on.

check-log and strip-log refuse when a field in a Processed line is neither
"none" nor parseable. After reviewing the fields they print, pass
--allow-unparsed with their exact count.

Every command is idempotent: a run that changes no id leaves the file untouched.
Writes are atomic (temp file + rename).
"""
import argparse, datetime, glob, json, os, re, sys, tempfile

KINDS = ("slack", "pr", "drive", "drive_skipped")
LINE_KEYS = {
    "Processed Slack thread timestamps:": "slack",
    "Processed PR numbers:": "pr",
    "Processed Drive note IDs:": "drive",
    "Skipped Drive IDs:": "drive_skipped",
}
STRIP_PREFIXES = tuple(LINE_KEYS)
ID_RX = {
    "slack": re.compile(r"^\d{10}\.\d+"),
    "pr": re.compile(r"^[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)?#\d+"),
    "drive": re.compile(r"^[A-Za-z0-9_\-]{20,}"),
    "drive_skipped": re.compile(r"^[A-Za-z0-9_\-]{20,}"),
}
EMBEDDED_RX = {
    "slack": re.compile(r"(?<![\d.])\d{10}\.\d{6}(?!\d)"),
    "pr": re.compile(r"(?<![A-Za-z0-9_.\-/#])[A-Za-z][A-Za-z0-9_.\-]*(?:/[A-Za-z0-9_.\-]+)?#\d+"),
    "drive": re.compile(r"(?<![A-Za-z0-9_\-])(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Z])[A-Za-z0-9_\-]{25,}(?![A-Za-z0-9_\-])"),
}
EMBEDDED_RX["drive_skipped"] = EMBEDDED_RX["drive"]
BARE_PR_RX = re.compile(r"^#(\d+)\b")
ENTRY_RX = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] ([^\n]*)")


def is_wiki_root(path):
    return os.path.isdir(os.path.join(path, "wiki")) and os.path.isfile(os.path.join(path, "index.md"))


def wiki_root(arg):
    if arg:
        root = os.path.abspath(arg)
        if not is_wiki_root(root):
            sys.exit(f"processed_state: not a wiki root (needs wiki/ and index.md): {root}")
        return root
    for origin in (os.getcwd(), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        cur = os.path.abspath(origin)
        while True:
            if is_wiki_root(cur):
                return cur
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    sys.exit("processed_state: wiki root not found; pass --wiki-root")


def iso_date(v):
    try:
        return datetime.date.fromisoformat(v).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {v!r}")


def state_path(root):
    return os.path.join(root, "state", "processed.json")


def empty_state():
    return {"version": 1, "updated": None, **{k: {} for k in KINDS}}


def load(root):
    p = state_path(root)
    if not os.path.exists(p):
        return empty_state()
    with open(p, encoding="utf-8") as f:
        s = json.load(f)
    for k in KINDS:
        s.setdefault(k, {})
    return s


def save(root, s):
    p = state_path(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    s["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".processed.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


def record(s, kind, ident, date, entry_kind):
    """Return (new, changed). The date only moves forward; the nightly mark never goes away."""
    cur = s[kind].get(ident)
    if cur is None:
        s[kind][ident] = [date, entry_kind]
        return True, True
    new = [max(cur[0], date), "n" if "n" in (cur[1], entry_kind) else "o"]
    if new != cur:
        s[kind][ident] = new
        return False, True
    return False, False


def split_fields(rest):
    """Split on commas outside parentheses, so an annotation like "(a, b)" stays with its id."""
    fields, depth, cur = [], 0, []
    for ch in rest:
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        if ch == "," and depth == 0:
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


def parse_fields(kind, rest):
    """Return (ids, unparsed fields) for one comma-separated id list.

    A field contributes its leading id token. A PR field that starts with a
    bare "#N" takes the repo of the previous PR field in the same line. A
    field with no leading id contributes any id-shaped tokens found inside it;
    one with none is returned as unparsed unless it reads "none".
    """
    ids, unparsed = [], []
    last_repo = None
    for field in split_fields(rest):
        f = field.strip()
        if not f or f.lower().startswith("none"):
            continue
        m = ID_RX[kind].match(f)
        if m:
            ids.append(m.group(0))
            if kind == "pr":
                last_repo = m.group(0).split("#")[0]
            continue
        bare = BARE_PR_RX.match(f) if kind == "pr" else None
        if bare and last_repo:
            ids.append(f"{last_repo}#{bare.group(1)}")
            continue
        found = EMBEDDED_RX[kind].findall(f)
        if found:
            ids.extend(found)
        else:
            unparsed.append(f)
    return ids, unparsed


def parse_ids(kind, rest):
    return parse_fields(kind, rest)[0]


def log_files(root):
    return sorted(glob.glob(os.path.join(root, "log-archive", "*.md"))) + [os.path.join(root, "log.md")]


def iter_log_lines(root):
    """Yield (path, date, entry_kind, kind, rest) for every id line in log.md and log-archive/."""
    for path in log_files(root):
        date = entry_kind = None
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = ENTRY_RX.match(line)
                if m:
                    date = m.group(1)
                    entry_kind = "n" if re.match(r"distill \| nightly\b", m.group(2)) else "o"
                    continue
                if date is None:
                    continue
                for key, kind in LINE_KEYS.items():
                    if line.startswith(key):
                        yield path, date, entry_kind, kind, line[len(key):].rstrip("\n")


def iter_log_ids(root):
    for _, date, ek, kind, rest in iter_log_lines(root):
        for ident in parse_ids(kind, rest):
            yield kind, ident, date, ek


def unparsed_fields(root):
    out = []
    for path, date, _, kind, rest in iter_log_lines(root):
        for f in parse_fields(kind, rest)[1]:
            out.append((os.path.relpath(path, root), date, kind, f))
    return out


def cmd_migrate(a):
    root = wiki_root(a.wiki_root)
    old = load(root)
    if a.add_only:
        s = json.loads(json.dumps(old))
    elif old.get("records_outside_log"):
        sys.exit("migrate: refusing to rebuild; state/processed.json holds ids recorded by `add` or "
                 "stripped from the log. Use --add-only.")
    else:
        s = empty_state()
    for kind, ident, date, ek in iter_log_ids(root):
        record(s, kind, ident, date, ek)
    added = {k: len(set(s[k]) - set(old[k])) for k in KINDS}
    removed = {k: len(set(old[k]) - set(s[k])) for k in KINDS}
    changed = sum(1 for k in KINDS for i in set(s[k]) | set(old[k]) if s[k].get(i) != old[k].get(i))
    mode = "add-only" if a.add_only else "rebuild"
    print(f"migrate ({mode}):", ", ".join(f"{k} +{added[k]} -{removed[k]} (total {len(s[k])})" for k in KINDS),
          f"| {changed} changed")
    if changed and not a.dry_run:
        for key in ("version", "records_outside_log"):
            if key in old:
                s[key] = old[key]
        save(root, s)


def cmd_headers(a):
    root = wiki_root(a.wiki_root)
    cutoff = (datetime.date.today() - datetime.timedelta(days=a.days)).isoformat()
    out = []
    for path in log_files(root):
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = ENTRY_RX.match(line)
                if m and m.group(1) >= cutoff and re.match(r"distill \| nightly\b", m.group(2)):
                    out.append(line.rstrip("\n"))
    for line in sorted(out, key=lambda l: l[4:14]):
        print(line)


def cmd_seen(a):
    root = wiki_root(a.wiki_root)
    s = load(root)
    cutoff = (datetime.date.today() - datetime.timedelta(days=a.days)).isoformat()
    names = {"slack": "seen_slack.txt", "pr": "seen_prs.txt", "drive": "seen_drive.txt"}
    for kind, name in names.items():
        ids = sorted(i for i, (d, ek) in s[kind].items() if d >= cutoff and (ek == "n" or not a.nightly_only))
        if a.out_dir:
            os.makedirs(a.out_dir, exist_ok=True)
            with open(os.path.join(a.out_dir, name), "w") as f:
                f.write("".join(i + "\n" for i in ids))
        print(name, len(ids))


def split_arg(v):
    return [x.strip() for x in (v or "").split(",") if x.strip() and x.strip().lower() != "none"]


def cmd_add(a):
    root = wiki_root(a.wiki_root)
    s = load(root)
    ek = "n" if a.kind == "nightly" else "o"
    report, changed = [], 0
    for kind, val in (("slack", a.slack), ("pr", a.pr), ("drive", a.drive), ("drive_skipped", a.drive_skipped)):
        ids = split_arg(val)
        bad = [i for i in ids if not ID_RX[kind].fullmatch(i)]
        if bad:
            sys.exit(f"processed_state add: malformed {kind} ids: {bad[:5]}")
        new = 0
        for i in ids:
            n, ch = record(s, kind, i, a.date, ek)
            new += n
            changed += ch
        report.append(f"{kind} {len(ids)} ({new} new)")
    if changed:
        s["records_outside_log"] = True
        save(root, s)
    print("add:", ", ".join(report))


def log_gate(root, allow_unparsed, label):
    """Return None when the log is safe to treat as fully migrated, else an error message."""
    s = load(root)
    miss = [(k, i, d) for k, i, d, _ in iter_log_ids(root) if i not in s[k]]
    unp = unparsed_fields(root)
    for m in miss[:20]:
        print("  missing:", *m)
    for u in unp:
        print("  unparsed:", u[0], u[1], u[2], repr(u[3][:120]))
    print(f"{label}: {len(miss)} log ids missing from state, {len(unp)} unparsed fields")
    if miss:
        return f"{label}: {len(miss)} log ids are not in the state file; run migrate first"
    if unp and len(unp) != allow_unparsed:
        return (f"{label}: {len(unp)} fields in Processed lines did not parse; review them above, "
                f"then pass --allow-unparsed {len(unp)}")
    return None


def cmd_check_log(a):
    err = log_gate(wiki_root(a.wiki_root), a.allow_unparsed, "check-log")
    if err:
        print(err, file=sys.stderr)
        return 1
    return 0


def cmd_strip_log(a):
    root = wiki_root(a.wiki_root)
    err = log_gate(root, a.allow_unparsed, "strip-log")
    if err:
        sys.exit("refusing. " + err)
    p = os.path.join(root, "log.md")
    with open(p, encoding="utf-8") as f:
        lines = f.readlines()
    keep = [l for l in lines if not l.startswith(STRIP_PREFIXES)]
    removed = len(lines) - len(keep)
    print(f"strip-log: {removed} lines, {sum(map(len, lines)) - sum(map(len, keep))} chars removed")
    if a.dry_run or removed == 0:
        return 0
    if a.backup:
        with open(a.backup, "w", encoding="utf-8") as f:
            f.writelines(lines)
    s = load(root)
    if not s.get("records_outside_log"):
        s["records_outside_log"] = True
        save(root, s)
    fd, tmp = tempfile.mkstemp(dir=root, prefix=".log.", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.writelines(keep)
    os.replace(tmp, p)
    return 0


def cmd_export_lines(a):
    root = wiki_root(a.wiki_root)
    s = load(root)
    labels = {"slack": "Processed Slack thread timestamps", "pr": "Processed PR numbers",
              "drive": "Processed Drive note IDs", "drive_skipped": "Skipped Drive IDs"}
    dates = sorted({d for k in KINDS for d, _ in s[k].values() if d >= a.since})
    if not dates:
        print(f"export-lines: no ids recorded on or after {a.since}", file=sys.stderr)
    for date in dates:
        print(f"## {date}")
        for k in KINDS:
            ids = sorted(i for i, (d, _) in s[k].items() if d == date)
            if ids or k != "drive_skipped":
                print(f"{labels[k]}: {', '.join(ids) or 'none'}")
        print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wiki-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate"); m.add_argument("--dry-run", action="store_true")
    m.add_argument("--add-only", action="store_true")
    h = sub.add_parser("headers"); h.add_argument("--days", type=int, default=90)
    s = sub.add_parser("seen"); s.add_argument("--days", type=int, default=90)
    s.add_argument("--nightly-only", action="store_true"); s.add_argument("--out-dir")
    d = sub.add_parser("add"); d.add_argument("--date", required=True, type=iso_date)
    for k in ("slack", "pr", "drive", "drive-skipped"):
        d.add_argument("--" + k)
    d.add_argument("--kind", default="nightly", choices=("nightly", "other"))
    c = sub.add_parser("check-log"); c.add_argument("--allow-unparsed", type=int, default=0)
    t = sub.add_parser("strip-log"); t.add_argument("--dry-run", action="store_true"); t.add_argument("--backup")
    t.add_argument("--allow-unparsed", type=int, default=0)
    x = sub.add_parser("export-lines"); x.add_argument("--since", required=True, type=iso_date)
    a = ap.parse_args()
    fn = {"migrate": cmd_migrate, "seen": cmd_seen, "add": cmd_add, "check-log": cmd_check_log, "strip-log": cmd_strip_log,
          "export-lines": cmd_export_lines, "headers": cmd_headers}[a.cmd]
    return fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
