#!/usr/bin/env python3
"""Compare two graded eval runs: is the candidate better than the baseline?

Usage:
  python3 evals/compare.py evals/runs/<baseline> evals/runs/<candidate> [--min-delta 2]

Prints the score delta over the cases both runs share with a 95% interval from a
stratified bootstrap (trials resampled within each case, cases weighted equally), the
cases that moved, and a verdict:
  KEEP     delta >= min-delta, the interval is above 0, and no case regressed
  CHEAPER  score interval spans 0, no case regressed, tokens down >= 10% with the
           token interval below 0
  DISCARD  the interval is below 0, a case regressed, or a new hard fail in a third or
           more of a case's trials (rarer ones are printed as a warning)
  NOISE    anything else: run more trials or drop the change
A case regressed when its own bootstrap interval is entirely below 0, so one flipped
trial out of three is not enough. Exit code 0 for KEEP and CHEAPER, 1 otherwise.
"""
import argparse, json, os, random, statistics, sys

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
    ap.add_argument("--iters", type=int, default=2000, help="bootstrap draws")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    b, c = load(a.baseline), load(a.candidate)
    shared = sorted(set(b["per_case"]) & set(c["per_case"]))
    if not shared:
        sys.exit("no cases in common")

    def trial_values(run, key, scale=1):
        out = {}
        for t in run["trials_detail"]:
            out.setdefault(t["id"], []).append(scale * t[key])
        return out
    bt, ct = trial_values(b, "score", 100), trial_values(c, "score", 100)
    btok, ctok = trial_values(b, "tokens"), trial_values(c, "tokens")
    rng = random.Random(a.seed)

    def boot(case_ids, xb_all=bt, xc_all=ct):
        draws = []
        for _ in range(a.iters):
            d = 0.0
            for k in case_ids:
                xb, xc = xb_all[k], xc_all[k]
                d += statistics.mean(rng.choice(xc) for _ in xc) - statistics.mean(rng.choice(xb) for _ in xb)
            draws.append(d / len(case_ids))
        draws.sort()
        return draws[int(0.025 * a.iters)], draws[int(0.975 * a.iters) - 1]

    diffs = {k: statistics.mean(ct[k]) - statistics.mean(bt[k]) for k in shared}
    delta = statistics.mean(diffs.values())
    lo, hi = boot(shared)
    print(f"baseline  {b['run']}: score {b['score']}, pass {b['pass_rate']}%, tokens {b['mean_tokens']}")
    print(f"candidate {c['run']}: score {c['score']}, pass {c['pass_rate']}%, tokens {c['mean_tokens']}")
    print(f"paired over {len(shared)} cases: delta {delta:+.2f}, 95% interval [{lo:+.2f}, {hi:+.2f}]")
    base_tok = statistics.mean(statistics.mean(btok[k]) for k in shared)
    tok_delta = statistics.mean(statistics.mean(ctok[k]) - statistics.mean(btok[k]) for k in shared)
    tok_pct = 100 * tok_delta / max(base_tok, 1)
    tlo, thi = (100 * x / max(base_tok, 1) for x in boot(shared, btok, ctok))
    print(f"tokens per trial {tok_delta:+.0f} ({tok_pct:+.0f}%, 95% interval [{tlo:+.0f}%, {thi:+.0f}%]), "
          f"tool calls {c['mean_tool_calls'] - b['mean_tool_calls']:+.2f}")
    regressed, new_hard, rare_hard = [], [], []
    for k in shared:
        if abs(diffs[k]) >= 1:
            cc = c["per_case"][k]
            print(f"  {k}: {statistics.mean(bt[k]):5.1f} -> {statistics.mean(ct[k]):5.1f}  "
                  f"{'; '.join(cc['hard'] + cc['notes'])[:90]}")
        if diffs[k] < 0 and boot([k])[1] < 0:
            regressed.append(k)
        if c["per_case"][k]["hard"] and not b["per_case"][k]["hard"]:
            rate = sum(1 for t in c["trials_detail"] if t["id"] == k and t["hard"]) / len(ct[k])
            (new_hard if rate >= 1 / 3 else rare_hard).append(k)
    if regressed:
        print(f"regressed: {', '.join(regressed)}")
    if new_hard:
        print(f"new hard fails: {', '.join(new_hard)}")
    if rare_hard:
        print(f"warning, a hard fail in under a third of trials: {', '.join(rare_hard)} (read them)")
    if hi < 0 or regressed or new_hard:
        verdict = "DISCARD"
    elif delta >= a.min_delta and lo > 0:
        verdict = "KEEP"
    elif lo <= 0 <= hi and tok_pct <= -10 and thi < 0:
        verdict = "CHEAPER"
    else:
        verdict = "NOISE"
    print(verdict)
    sys.exit(0 if verdict in ("KEEP", "CHEAPER") else 1)


if __name__ == "__main__":
    main()
