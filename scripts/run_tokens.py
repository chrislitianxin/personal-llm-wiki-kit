#!/usr/bin/env python3
"""Print the token line for one wiki-nightly run, read from its Claude Code transcript.

  run_tokens.py [--session ID | --transcript PATH] [--json]

With no argument it picks the newest transcript under ~/.claude/projects/*/
whose first prompt is the wiki-nightly scheduled task. Subagent transcripts in
<session>/subagents/ are included. Usage is counted once per API message id.

Output (one line, for the log entry body):
  Run tokens: total=14.8M cache_read=13.8M cache_write=0.91M out=122k in=2k eq=3.13M | main 6.5M/38 calls | 4 collectors 8.3M/68 calls | wall 12m, api_errors 0, sleeps 0

eq = input-equivalent tokens: in + 0.1*cache_read + 1.25*cache_write + 5*out.
Those weights are relative list-price ratios, not a bill.
"""
import argparse, datetime, glob, json, os, sys

PROJECTS = os.path.expanduser("~/.claude/projects")
MARK = '<scheduled-task name="wiki-nightly"'


def first_prompt(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i > 40:
                return ""
            if "scheduled-task" in line and MARK in line.replace('\\"', '"'):
                return MARK
    return ""


def newest_nightly():
    horizon = datetime.datetime.now().timestamp() - 3 * 86400
    cands = [p for p in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")) if os.path.getmtime(p) >= horizon]
    for p in sorted(cands, key=os.path.getmtime, reverse=True):
        if first_prompt(p):
            return p
    sys.exit("run_tokens: no wiki-nightly transcript found")


def usage(path):
    seen = {}
    first = last = None
    api_errors = sleeps = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            ts = e.get("timestamp")
            if ts:
                t = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                first = first or t
                last = t
            if e.get("type") == "system" and e.get("subtype") == "api_error":
                api_errors += 1
            m = e.get("message") or {}
            if m.get("role") != "assistant" or not m.get("id"):
                continue
            c = m.get("content")
            if isinstance(c, list) and any(b.get("type") == "text" and "went to sleep" in b.get("text", "") for b in c):
                sleeps += 1
            u = m.get("usage") or {}
            cur = seen.setdefault(m["id"], [0, 0, 0, 0])
            for i, k in enumerate(("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")):
                cur[i] = max(cur[i], u.get(k) or 0)
    tot = [sum(v[i] for v in seen.values()) for i in range(4)]
    return dict(inp=tot[0], cr=tot[1], cc=tot[2], out=tot[3], calls=len(seen), first=first, last=last,
                api_errors=api_errors, sleeps=sleeps)


def fmt(n):
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session")
    ap.add_argument("--transcript")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.transcript:
        path = a.transcript
    elif a.session:
        hits = glob.glob(os.path.join(PROJECTS, "*", a.session + ".jsonl"))
        if not hits:
            sys.exit(f"run_tokens: no transcript for session {a.session}")
        path = hits[0]
    else:
        path = newest_nightly()
    main_u = usage(path)
    subs = [usage(p) for p in sorted(glob.glob(os.path.join(path[:-6], "subagents", "*.jsonl")))]
    allu = [main_u] + subs
    T = {k: sum(u[k] for u in allu) for k in ("inp", "cr", "cc", "out", "calls", "api_errors", "sleeps")}
    total = T["inp"] + T["cr"] + T["cc"] + T["out"]
    eq = T["inp"] + 0.1 * T["cr"] + 1.25 * T["cc"] + 5 * T["out"]
    ends = [u["last"] for u in allu if u["last"]]
    wall = (max(ends) - main_u["first"]).total_seconds() / 60 if main_u["first"] and ends else 0
    main_total = sum(main_u[k] for k in ("inp", "cr", "cc", "out"))
    sub_total = total - main_total
    if a.json:
        print(json.dumps(dict(transcript=path, total=total, eq=round(eq), main_total=main_total, sub_total=sub_total,
                              subagents=len(subs), wall_min=round(wall, 1), **T)))
        return 0
    print(f"Run tokens: total={fmt(total)} cache_read={fmt(T['cr'])} cache_write={fmt(T['cc'])} out={fmt(T['out'])} "
          f"in={fmt(T['inp'])} eq={fmt(eq)} | main {fmt(main_total)}/{main_u['calls']} calls | "
          f"{len(subs)} collectors {fmt(sub_total)}/{T['calls'] - main_u['calls']} calls | "
          f"wall {wall:.0f}m, api_errors {T['api_errors']}, sleeps {T['sleeps']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
