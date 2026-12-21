#!/usr/bin/env python3
"""Deterministic benchmark for the kit's scripts: score, compare, hillclimb.

Each suite in bench/suites/<name>.py scores one script against fixed cases
and returns a number in [0, 1]. Cases are split into dev (tune against these)
and holdout (report only). No network, no model calls, stdlib only; a full
run takes a few seconds, so every edit can be scored.

  python3 bench/run.py                    # scoreboard vs bench/baseline.json
  python3 bench/run.py gate --fails       # dev failures of one suite
  python3 bench/run.py --update-baseline  # accept the current scores
  python3 bench/run.py --json             # machine-readable, for loops and CI

Exit 0 when no suite scores below its baseline on either split, 1 otherwise.
See bench/README.md for the hillclimb rules.
"""
import argparse
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SUITES = os.path.join(HERE, "suites")
BASELINE = os.path.join(HERE, "baseline.json")
EPS = 1e-9
sys.path.insert(0, SUITES)  # suites import _util


def load_suite(name):
    spec = importlib.util.spec_from_file_location(f"bench_suite_{name}", os.path.join(SUITES, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def suite_names():
    return sorted(f[:-3] for f in os.listdir(SUITES) if f.endswith(".py") and not f.startswith("_"))


def summarize(results):
    """results: list of {id, split, ok, weight?, detail} -> per-split score."""
    out = {}
    for split in ("dev", "holdout"):
        rs = [r for r in results if r["split"] == split]
        w = sum(r.get("weight", 1) for r in rs)
        got = sum(r.get("weight", 1) for r in rs if r["ok"])
        out[split] = {"score": round(got / w, 4) if w else None, "n": len(rs),
                      "passed": sum(1 for r in rs if r["ok"])}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suites", nargs="*", help="suite names (default: all)")
    ap.add_argument("--fails", action="store_true", help="print failing dev cases")
    ap.add_argument("--reveal-holdout", action="store_true",
                    help="also print failing holdout cases (do not tune against them)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    a = ap.parse_args()

    names = a.suites or suite_names()
    unknown = set(names) - set(suite_names())
    if unknown:
        ap.error(f"unknown suite(s): {', '.join(sorted(unknown))}; have {', '.join(suite_names())}")
    base = json.load(open(BASELINE)) if os.path.exists(BASELINE) else {}

    report, regress = {}, []
    for name in names:
        t0 = time.time()
        mod = load_suite(name)
        out = mod.run()
        results, extra = out["results"], out.get("metrics", {})
        s = summarize(results)
        s["metrics"] = extra
        s["seconds"] = round(time.time() - t0, 2)
        s["about"] = getattr(mod, "ABOUT", "")
        report[name] = s
        for split in ("dev", "holdout"):
            b = base.get(name, {}).get(split)
            score = s[split]["score"]
            if b is not None and score is None:
                regress.append(f"{name}/{split} {b:.3f} -> no cases")
            elif b is not None and score < b - EPS:
                regress.append(f"{name}/{split} {b:.3f} -> {score:.3f}")
        s["fails"] = [r for r in results if not r["ok"] and (r["split"] == "dev" or a.reveal_holdout)]

    if not a.suites:
        regress += [f"{name} in baseline.json has no suite file" for name in sorted(set(base) - set(suite_names()))]

    if a.json:
        print(json.dumps({"suites": report, "baseline": base, "regressions": regress}, indent=1))
    else:
        print(f"{'suite':<10} {'dev':>14} {'holdout':>14}   {'baseline dev/holdout':<22} metrics")
        for name, s in report.items():
            b = base.get(name, {})
            cell = lambda sp: (f"{s[sp]['score']:.3f} ({s[sp]['passed']}/{s[sp]['n']})"
                               if s[sp]["score"] is not None else "-")
            bl = "/".join(f"{b[sp]:.3f}" if b.get(sp) is not None else "-" for sp in ("dev", "holdout"))
            mets = " ".join(f"{k}={v}" for k, v in s["metrics"].items())
            print(f"{name:<10} {cell('dev'):>14} {cell('holdout'):>14}   {bl:<22} {mets}")
        if a.fails or a.reveal_holdout:
            for name, s in report.items():
                for r in s["fails"]:
                    print(f"  FAIL {name}/{r['split']} {r['id']}: {r.get('detail', '')}")
        for r in regress:
            print(f"REGRESSION {r}")

    if a.update_baseline:
        for name, s in report.items():
            base[name] = {"dev": s["dev"]["score"], "holdout": s["holdout"]["score"]}
        with open(BASELINE, "w") as fh:
            json.dump(base, fh, indent=1, sort_keys=True)
            fh.write("\n")
        print(f"baseline updated: {BASELINE}", file=sys.stderr)
        return 0
    return 1 if regress else 0


if __name__ == "__main__":
    sys.exit(main())
