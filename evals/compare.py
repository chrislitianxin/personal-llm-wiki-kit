#!/usr/bin/env python3
"""Compare two graded eval runs: is the candidate better than the baseline?

Usage:
  python3 evals/compare.py evals/runs/<baseline> evals/runs/<candidate> [--min-delta 2]

Prints the score delta with a paired standard error over the cases both runs share,
the cases that moved, and a verdict:
  KEEP     delta > max(min-delta, 2 x SE) and no case lost a pass it had in every trial
  DISCARD  delta < -max(min-delta, 2 x SE), or a new hard fail
  NOISE    anything else: run more trials or drop the change
Exit code 0 for KEEP, 1 otherwise, so a script can loop on it.
"""
import argparse, json, math, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def load(run_dir):
    p = os.path.join(run_dir, "summary.json")
    if not os.path.exists(p):
        import grade
        s = grade.grade_run(run_dir, os.path.join(HERE, "cases.jsonl"))
        with open(p, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
        return s
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("baseline")
    ap.add_argument("candidate")
    ap.add_argument("--min-delta", type=float, default=2.0, help="score points (0-100)")
    a = ap.parse_args()
    b, c = load(a.baseline), load(a.candidate)
    shared = sorted(set(b["per_case"]) & set(c["per_case"]))
    if not shared:
        sys.exit("no cases in common")
    diffs = [100 * (c["per_case"][k]["score"] - b["per_case"][k]["score"]) for k in shared]
    delta = statistics.mean(diffs)
    se = statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) > 1 else 0.0
    bar = max(a.min_delta, 2 * se)
    print(f"baseline  {b['run']}: score {b['score']}, pass {b['pass_rate']}%, tokens {b['mean_tokens']}")
    print(f"candidate {c['run']}: score {c['score']}, pass {c['pass_rate']}%, tokens {c['mean_tokens']}")
    print(f"paired over {len(shared)} cases: delta {delta:+.2f} (SE {se:.2f}, bar {bar:.2f})")
    tok = c["mean_tokens"] - b["mean_tokens"]
    print(f"tokens per trial {tok:+d} ({100 * tok / max(b['mean_tokens'], 1):+.0f}%), "
          f"tool calls {c['mean_tool_calls'] - b['mean_tool_calls']:+.2f}")
    regressed, new_hard = [], []
    for k, d in zip(shared, diffs):
        if abs(d) >= 1:
            bc, cc = b["per_case"][k], c["per_case"][k]
            print(f"  {k}: {bc['score']:.2f} -> {cc['score']:.2f}  {'; '.join(cc['hard'] + cc['notes'])[:90]}")
        if b["per_case"][k]["pass_rate"] == 1 and c["per_case"][k]["pass_rate"] < 1:
            regressed.append(k)
        if c["per_case"][k]["hard"] and not b["per_case"][k]["hard"]:
            new_hard.append(k)
    if delta > bar and not regressed:
        verdict = "KEEP"
    elif delta < -bar or new_hard:
        verdict = "DISCARD"
    else:
        verdict = "NOISE"
    if regressed:
        print(f"lost a full pass: {', '.join(regressed)}")
    if new_hard:
        print(f"new hard fails: {', '.join(new_hard)}")
    print(verdict)
    sys.exit(0 if verdict == "KEEP" else 1)


if __name__ == "__main__":
    main()
