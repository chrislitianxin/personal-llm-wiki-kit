"""Sensitivity gate: does capture_sessions.sensitive_match drop people text and keep work text?

Score = mean of drop recall (people cases dropped) and keep rate (work cases kept).
A leak (a drop case kept) costs as much as a false drop; the metrics line shows both.
"""
import os

from _util import BENCH, cases, load_script

ABOUT = "capture_sessions.sensitive_match on people vs work text"
HERE = os.path.join(BENCH, "suites", "gate")


def run():
    cs = load_script("capture_sessions", {"WIKI_ROOT": os.path.join(HERE, "wiki"), "WIKI_OWNER_NAME": ""})
    rows = cases(os.path.join(HERE, "cases.jsonl"))
    # Weight each side to half the split, so the score is balanced accuracy per split.
    results, tallies = [], {}
    for c in rows:
        m = cs.sensitive_match(c["text"])
        dropped = m is not None
        ok = dropped == (c["expect"] == "drop")
        t = tallies.setdefault((c["split"], c["expect"]), [0, 0])
        t[0] += ok
        t[1] += 1
        detail = (f"[{c['cat']}] expected {c['expect']}, got {'drop' if dropped else 'keep'}"
                  + (f" on {m.group(0)!r}" if dropped else "") + f": {c['text']}")
        results.append({"id": c["id"], "split": c["split"], "ok": ok, "expect": c["expect"], "detail": detail})
    for r in results:
        n_side = tallies[(r["split"], r["expect"])][1]
        r["weight"] = 0.5 / n_side
    metrics = {}
    for sp in ("dev", "holdout"):
        d, k = tallies.get((sp, "drop"), [0, 0]), tallies.get((sp, "keep"), [0, 0])
        metrics[f"{sp}_leaks"] = d[1] - d[0]
        metrics[f"{sp}_false_drops"] = k[1] - k[0]
    return {"results": results, "metrics": metrics}
