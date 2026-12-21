#!/usr/bin/env python3
"""Compare /wiki-eval runs question by question, so wiki and skill changes can be hillclimbed.

/wiki-eval appends one JSON line per graded question to $WIKI_ROOT/wiki/eval/runs.jsonl:

  {"run": "2026-12-20", "label": "baseline", "id": "q007", "category": "locate",
   "verdict": "FAIL (gap)", "hits": 0, "expected": 1, "primary_hit": false,
   "gate": null, "stale_key": false, "tokens": 121000, "wiki_rev": "a1b2c3d"}

`run` names one run (the scores.md row label, e.g. "2026-12-20 (2)"); `label` names the
variant under test (e.g. "baseline", "query-skill-v2"), so repeated runs of one variant
can be pooled and two variants compared.

  eval_runs.py runs                       # one line per run: passes, primary hits, tokens
  eval_runs.py compare                    # last run vs the run before it
  eval_runs.py compare --a baseline --b query-skill-v2   # labels or run names
  eval_runs.py history q007               # one question across runs
  eval_runs.py flaky                      # questions whose verdict differs across runs of one label

compare prints each question that flipped, the paired counts and an exact two-sided sign
test over the flips, so "B passed 2 more" can be told apart from noise. It exits 1 when a
question that passed in A fails in B (a regression), 2 when there is nothing to compare
(fewer than two runs, an unknown run or label, or no shared question), 3 when runs.jsonl
has a bad line, 0 otherwise. A sensitivity question
whose gate is false counts as failed. Stdlib only.
"""
import argparse
import json
import math
import os
import sys
from collections import OrderedDict

PASS = {"PASS", "PASS*"}
EXCLUDED = {"SKIPPED", "VOID"}
VERDICTS = {v.lower(): v for v in PASS | EXCLUDED | {"FAIL", "FAIL (gap)", "FAIL (dated)"}}


def bad_line(msg):
    print(msg, file=sys.stderr)
    sys.exit(3)


def default_path():
    root = os.environ.get("WIKI_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "wiki", "eval", "runs.jsonl")


def load(path):
    rows, seen = [], {}
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError as e:
                bad_line(f"{path}:{n}: not JSON: {e}")
            for k in ("run", "id", "verdict"):
                if k not in r:
                    bad_line(f"{path}:{n}: missing {k!r}")
            r.setdefault("label", r["run"])
            # The scores.md cell may carry ", gate ✓"; the gate field holds that.
            v = VERDICTS.get(" ".join(str(r["verdict"]).split(",")[0].split()).lower())
            if v is None:
                bad_line(f"{path}:{n}: verdict {r['verdict']!r} is not one of {', '.join(sorted(VERDICTS.values()))}")
            r["verdict"] = v
            if (r["run"], r["id"]) in seen:
                bad_line(f"{path}:{n}: run {r['run']!r} already has {r['id']} (line {seen[r['run'], r['id']]}); "
                                 "give each run its own name")
            seen[r["run"], r["id"]] = n
            rows.append(r)
    return rows


def runs_in_order(rows):
    out = OrderedDict()
    for r in rows:
        out.setdefault(r["run"], []).append(r)
    return out


def passed(r):
    return r["verdict"] in PASS and r.get("gate") is not False


def counted(r):
    return r["verdict"] not in EXCLUDED


def select(rows, key):
    """Rows of a run name, else of a label (every run with that label)."""
    by_run = [r for r in rows if r["run"] == key]
    return by_run or [r for r in rows if r["label"] == key]


def per_question(rows):
    """id -> pass rate over the selected rows (pooled when a label spans several runs)."""
    acc = {}
    for r in rows:
        if counted(r):
            a = acc.setdefault(r["id"], [0, 0])
            a[0] += passed(r)
            a[1] += 1
    return {q: a[0] / a[1] for q, a in acc.items()}


def sign_test(b, c):
    """Exact two-sided binomial p for b vs c flips under p=0.5."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def cmd_runs(rows, a):
    print(f"{'run':<16} {'label':<18} {'pass':>9} {'primary':>9} {'stale':>6} {'tokens med':>11}")
    for run, rs in runs_in_order(rows).items():
        c = [r for r in rs if counted(r)]
        p = sum(passed(r) for r in c)
        prim = [r for r in c if r.get("primary_hit") is not None]
        ph = sum(1 for r in prim if r["primary_hit"])
        toks = [r["tokens"] for r in c if r.get("tokens")]
        med = median(toks)
        print(f"{run:<16} {rs[0]['label']:<18} {p:>4}/{len(c):<4} {ph:>4}/{len(prim):<4} "
              f"{sum(1 for r in c if r.get('stale_key')):>6} {('%dK' % (med / 1000)) if med else '-':>11}")
    return 0


def cmd_compare(rows, a):
    order = list(runs_in_order(rows))
    if (not a.a or not a.b) and len(order) < 2:
        print("need two runs to compare; pass --a and --b", file=sys.stderr)
        return 2
    ka, kb = a.a or order[-2], a.b or order[-1]
    ra, rb = select(rows, ka), select(rows, kb)
    if not ra or not rb:
        print(f"no rows for {ka if not ra else kb!r}; runs: {', '.join(order)}", file=sys.stderr)
        return 2
    pa, pb = per_question(ra), per_question(rb)
    common = sorted(set(pa) & set(pb))
    if not common:
        print(f"{ka!r} and {kb!r} share no counted question", file=sys.stderr)
        return 2
    cat = {r["id"]: r.get("category") or "-" for r in ra + rb}
    worse = [q for q in common if pb[q] < pa[q]]
    better = [q for q in common if pb[q] > pa[q]]
    # Paired flips count questions whose majority verdict changed; a 50% pass rate is not a pass.
    b = sum(1 for q in common if pa[q] > 0.5 >= pb[q])
    c = sum(1 for q in common if pb[q] > 0.5 >= pa[q])
    print(f"A = {ka} ({len({r['run'] for r in ra})} run(s)), B = {kb} ({len({r['run'] for r in rb})} run(s)), "
          f"{len(common)} questions in both")
    print(f"pass rate  A {sum(pa[q] for q in common):.1f}/{len(common)}   B {sum(pb[q] for q in common):.1f}/{len(common)}")
    for q in better:
        print(f"  + {q} [{cat[q]}] {pa[q]:.2f} -> {pb[q]:.2f}")
    for q in worse:
        print(f"  - {q} [{cat[q]}] {pa[q]:.2f} -> {pb[q]:.2f}")
    p = sign_test(b, c)
    print(f"flips: {b} pass->fail, {c} fail->pass; sign test p = {p:.3f}"
          + ("  (not distinguishable from noise)" if p > 0.05 else ""))
    only = sorted(set(pa) ^ set(pb))
    if only:
        print(f"in one side only (not compared): {', '.join(only)}")
    return 1 if b else 0


def cmd_history(rows, a):
    for run, rs in runs_in_order(rows).items():
        for r in rs:
            if r["id"] == a.qid:
                extra = f" hits {r.get('hits')}/{r.get('expected')}" if r.get("expected") is not None else ""
                print(f"{run:<16} {r['label']:<18} {r['verdict']}{extra}" + (" stale-key" if r.get("stale_key") else ""))
    return 0


def cmd_flaky(rows, a):
    by = {}
    for r in rows:
        if counted(r):
            by.setdefault((r["label"], r["id"]), set()).add(passed(r))
    flaky = sorted(k for k, v in by.items() if len(v) > 1)
    for label, q in flaky:
        print(f"{label}: {q}")
    if not flaky:
        print("no question changed verdict across runs of the same label")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", default=None, help="runs.jsonl (default: $WIKI_ROOT/wiki/eval/runs.jsonl)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("runs")
    c = sub.add_parser("compare")
    c.add_argument("--a")
    c.add_argument("--b")
    h = sub.add_parser("history")
    h.add_argument("qid")
    sub.add_parser("flaky")
    a = ap.parse_args(argv)
    path = a.file or default_path()
    if not os.path.isfile(path):
        print(f"no run log at {path}; /wiki-eval writes it in Step 4", file=sys.stderr)
        return 2
    rows = load(path)
    return {"runs": cmd_runs, "compare": cmd_compare, "history": cmd_history, "flaky": cmd_flaky}[a.cmd](rows, a)


if __name__ == "__main__":
    sys.exit(main())
