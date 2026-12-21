"""Volatile claims: does check_volatile report the stale PR claims, and only those?

A case passes when the set of PRs reported stale equals the expected set. Score is
balanced accuracy: half the weight on sentences that are stale, half on sentences
that are still true (including every line of tests/volatile/sentences-*.txt).
"""
import glob
import os
import sys

from _util import BENCH, KIT, cases

ABOUT = "check_volatile.extract + verdict on stale vs true sentences"
HERE = os.path.join(BENCH, "suites", "volatile")
TESTS = os.path.join(KIT, "tests", "volatile")


def run():
    os.environ["VOLATILE_CONFIG"] = os.path.join(TESTS, "config.json")
    sys.path.insert(0, TESTS)
    sys.path.insert(0, os.path.join(KIT, "scripts"))
    for m in ("check_volatile", "run"):
        sys.modules.pop(m, None)
    import run as legacy  # tests/volatile/run.py: live() helpers and line parser
    cv = legacy.cv
    rows = []
    for c in cases(os.path.join(HERE, "cases.jsonl")):
        rows.append((c["id"], c["split"], c["text"], eval(c["live"], {"__builtins__": {}}, legacy.NAMES),
                     set(c["stale"])))
    for path in sorted(glob.glob(os.path.join(TESTS, "sentences-*.txt"))):
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            line = line.rstrip("\n")
            if line.strip() and not line.startswith("//"):
                sent, lv = legacy.parse(line)
                rows.append((f"{os.path.basename(path)[10:-4]}:{n}", "dev", sent, lv, set()))
    results, sides = [], {}
    for cid, split, text, lv, want in rows:
        got, claims = set(), []
        for c in cv.extract("p.md", text + "\n", "2026-11-26"):
            key = f"{c['repo']}#{c['number']}"
            claims.append(f"{key}:{','.join(c['claims'])}")
            if key not in lv and "*" not in lv:
                continue
            bad, _ = cv.verdict(c["claims"], lv.get(key, lv.get("*")), c["inferred_repo"])
            if bad:
                got.add(key)
        side = "stale" if want else "true"
        sides.setdefault((split, side), 0)
        sides[(split, side)] += 1
        results.append({"id": cid, "split": split, "side": side, "ok": got == want,
                        "detail": f"want stale {sorted(want)}, got {sorted(got)}; claims {claims}: {text}"})
    for r in results:
        r["weight"] = 0.5 / sides[(r["split"], r["side"])]
    metrics = {}
    for sp in ("dev", "holdout"):
        rs = [r for r in results if r["split"] == sp]
        metrics[f"{sp}_missed_stale"] = sum(1 for r in rs if r["side"] == "stale" and not r["ok"])
        metrics[f"{sp}_false_stale"] = sum(1 for r in rs if r["side"] == "true" and not r["ok"])
    return {"results": results, "metrics": metrics}
