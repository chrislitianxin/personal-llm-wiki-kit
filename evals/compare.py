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
  DISCARD  the interval is below 0, a case regressed, or a kind of hard fail whose rate
           on a case rose by a third of its trials or more (smaller rises are printed
           as a warning)
  NOISE    anything else, or fewer than 2 trials on a case: run more trials or drop it
A case regressed when its own bootstrap interval is entirely below 0, so one flipped
trial out of three is not enough. Run errors (timeouts, API errors) are left out of
every number and printed to rerun; a case needs 2 trials without one. The runs must
share model, cases and trial counts; --allow-mismatch pairs them over shared cases.
Both runs are regraded with the current grade.py, so a grader fix reaches old runs.
Exit code 0 for KEEP and CHEAPER, 1 otherwise.
"""
import argparse, json, os, random, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import grade  # noqa: E402


def load(run_dir):
    meta = {}
    meta_p = os.path.join(run_dir, "meta.json")
    if os.path.exists(meta_p):
        with open(meta_p, encoding="utf-8") as f:
            meta = json.load(f)
    return grade.write_summary(run_dir, meta.get("cases_file") or os.path.join(HERE, "cases.jsonl"))


def errored(t):
    return any(h.startswith(grade.RUN_ERROR) for h in t["hard"])


def mismatches(b, c):
    bm, cm = b.get("meta") or {}, c.get("meta") or {}
    out = []
    if not bm or not cm:
        out.append("a run has no meta.json, so model and trial counts are unchecked")
    if bm.get("model") != cm.get("model"):
        out.append(f"model {bm.get('model')} vs {cm.get('model')}")
    if bm.get("trials") != cm.get("trials"):
        out.append(f"trials {bm.get('trials')} vs {cm.get('trials')}")
    if set(b["per_case"]) != set(c["per_case"]):
        out.append(f"cases only in baseline {sorted(set(b['per_case']) - set(c['per_case']))}, "
                   f"only in candidate {sorted(set(c['per_case']) - set(b['per_case']))}")
    for run, m in ((b, bm), (c, cm)):
        missing = sorted(set(m.get("cases", [])) - set(run["per_case"]))
        short = sorted(k for k, pc in run["per_case"].items() if pc["n"] < m.get("trials", 0))
        if missing or short:
            out.append(f"{run['run']} is incomplete: no trials for {missing}, "
                       f"fewer than {m.get('trials')} trials for {short}")
    return out


def hard_rates(run, k):
    """Share of case k's trials with each kind of hard fail, run errors left out."""
    ts = [t for t in run["trials_detail"] if t["id"] == k and not errored(t)]
    rates = {}
    for t in ts:
        for kind in {h.split(":")[0] for h in t["hard"]}:
            rates[kind] = rates.get(kind, 0) + 1 / len(ts)
    return rates


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("baseline")
    ap.add_argument("candidate")
    ap.add_argument("--min-delta", type=float, default=2.0, help="score points (0-100)")
    ap.add_argument("--iters", type=int, default=2000, help="bootstrap draws")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--allow-mismatch", action="store_true",
                    help="pair runs over their shared cases even when model, cases or trial counts differ")
    a = ap.parse_args()
    b, c = load(a.baseline), load(a.candidate)
    problems = mismatches(b, c)
    if problems and not a.allow_mismatch:
        sys.exit("runs are not comparable:\n  " + "\n  ".join(problems))
    for p in problems:
        print("warning: " + p)
    bm, cm = b.get("meta") or {}, c.get("meta") or {}
    for key in ("skill_sha", "schema_sha"):
        if bm.get(key) != cm.get(key):
            print(f"{key} {bm.get(key)} -> {cm.get(key)}")
    shared = sorted(set(b["per_case"]) & set(c["per_case"]))
    if not shared:
        sys.exit("no cases in common")

    def trial_values(run, key, scale=1):
        out = {}
        for t in run["trials_detail"]:
            if not errored(t):
                out.setdefault(t["id"], []).append(scale * t[key])
        return out
    bt, ct = trial_values(b, "score", 100), trial_values(c, "score", 100)
    btok, ctok = trial_values(b, "tokens"), trial_values(c, "tokens")
    for run in (b, c):
        errs = sorted({t["id"] for t in run["trials_detail"] if errored(t)})
        if errs:
            print(f"warning, run errors in {run['run']} (left out, rerun them): {', '.join(errs)}")
    lost = [k for k in shared if k not in bt or k not in ct]
    if lost:
        print(f"no trial without a run error: {', '.join(lost)}")
        shared = [k for k in shared if k in bt and k in ct]
        if not shared:
            sys.exit("no case has a trial without a run error")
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
    min_trials = min(min(len(bt[k]), len(ct[k])) for k in shared)
    if min_trials < 2 or lost:
        print(f"a case has fewer than 2 trials without a run error: intervals are zero-width, so no "
              f"KEEP, CHEAPER or regression call; rerun the errors or use --trials 3")
        min_trials = min(min_trials, 1)
    regressed, new_hard, rare_hard = [], [], []
    for k in shared:
        if abs(diffs[k]) >= 1:
            cc = c["per_case"][k]
            print(f"  {k}: {statistics.mean(bt[k]):5.1f} -> {statistics.mean(ct[k]):5.1f}  "
                  f"{'; '.join(cc['hard'] + cc['notes'])[:90]}")
        if min_trials >= 2 and diffs[k] < 0 and boot([k])[1] < 0:
            regressed.append(k)
        br = hard_rates(b, k)
        for kind, rate in hard_rates(c, k).items():
            rise = rate - br.get(kind, 0)
            if rise > 1e-9:
                (new_hard if rise >= 1 / 3 - 1e-9 else rare_hard).append(f"{k} {kind}")
    if regressed:
        print(f"regressed: {', '.join(regressed)}")
    if new_hard:
        print(f"new hard fails: {', '.join(new_hard)}")
    if rare_hard:
        print(f"warning, a hard fail in under a third of trials: {', '.join(rare_hard)} (read them)")
    if new_hard:
        verdict = "DISCARD"
    elif min_trials < 2:
        verdict = "NOISE"
    elif hi < 0 or regressed:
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
