# Upgrade: a score the kit can hillclimb

Verdict: **go.** The kit's scripts now have a deterministic benchmark (`bench/`), and `/wiki-eval` runs can be compared question by question (`scripts/eval_runs.py`). Five rounds of score-and-fix on the benchmark found and fixed one bug in each of four scripts, plus gaps in each.

## Idea

The kit had one eval, `/wiki-eval`. It needs a live wiki, fresh agents and a grader, costs about 360K subagent tokens per question, and its result moves with the wiki. The live install also has an A/B harness, but its cases come from the live wiki, so it was never ported (PR #11). Neither can score a change to a script in seconds, and the scripts carry most of the kit's guarantees: the people gate, stale-fact detection, the locator index and the close-out lint.

## Evidence used

The bridge sessions on the owner's machine could not be read from this session, so the cases trace to the written record instead:

- `docs/reviews/2026-11-effectiveness-review.md`: locate is the top request; 6 of 12 stale facts were PR or CI state; stray empty files; the wiki ran without lint at its root.
- `docs/upgrades/capture.md`: the gate's leak paths and the warning that a people question with none of its words still passes; 17 specs past the locator's per-folder cap.
- `docs/upgrades/locators.md`: the 13 locate misses by cause.
- `docs/upgrades/volatile.md`: claim types and stale rates.
- PR #11 and #12: A/B scores of 26.5 vs 25–26 of 27 (differences inside run-to-run noise), and the eval harness left in the live wiki.

## Method

`bench/run.py` loads each suite, scores dev and holdout cases separately, and compares with `bench/baseline.json`. Rules in `bench/README.md`: tune on dev only; a holdout reveal moves the revealed cases to dev and requires new blind holdout cases; raise the baseline with the change that earned it. Every person, repo and project in the fixtures is fictional.

## Numbers

Main and this branch, scored on the same final cases:

| Suite | Script | dev main → branch | holdout main → branch |
|---|---|---|---|
| gate | `capture_sessions.sensitive_match` | 0.647 → 1.000 | 0.534 → 0.921 |
| volatile | `check_volatile.py` | 0.705 → 1.000 | 0.833 → 0.875 |
| locate | `build_locators.py` | 0.700 → 1.000 | 0.375 → 0.875 |
| lint | `lint.py` | 0.644 → 1.000 | 0.750 → 0.938 |

The volatile holdout gain is one case (19 → 20 of 23). Its refreshed holdout happens to suit main, which scored 0.682 on the first holdout set.

A full run takes about 4 seconds on a laptop, most of it the lint suite.

## Bugs found

- **Locator typing read the absolute path.** `classify()` matched type words against the whole path, so a home or docs root containing "bench", "results" or "test-runs" typed every doc as a benchmark or test result, and specs lost their place under the per-folder cap. Found because the fixture's temp folder starts with `bench-`.
- **Lint false alarms.** Links written with `%20` (meeting-note titles have spaces) were reported broken.
- **Volatile recall was never measured.** The regression test only checked that true sentences are not reported stale. On main, 7 of 16 stale dev sentences in the first case set went unreported (13 of 22 in the final set).
- **Gate false drops.** "pod output" (kubectl), "keeps dropping frames" and "Dana's team owns the impact analysis dashboard" were dropped as people text.

## What is still weak

- **The gate is regexes.** On the refreshed holdout, 3 of 3 new people judgments phrased with no known word leaked ("dropping the ball on on-call handoffs", "stop micromanaging the team", "a competing offer"). The capture skill's re-check of its output remains necessary. A model-graded gate would need its own eval and cost.
- **Small suites.** 18–76 cases each (volatile also runs the 143 regression sentences). One case moves holdout by 3–17 points. Grow them from real misses: each new miss in use becomes a dev case, and an equal number of fresh holdout cases.
- **No end-to-end answer quality.** `bench/` scores scripts, not answers. That stays `/wiki-eval`'s job; `eval_runs.py` makes its runs comparable.

## What was built

- `bench/run.py`, `bench/suites/{gate,volatile,locate,lint}.py` with cases and fixtures, `bench/baseline.json`, `bench/README.md`.
- Script fixes: `capture_sessions.py` (gate vocabulary and technical-noun exclusions), `check_volatile.py` (claim words), `build_locators.py` (type-first cap, soft-skipped folders, title typing, root-relative classify), `lint.py` (empty pages, frontmatter, duplicate slugs, allowlist, encoded links).
- `scripts/eval_runs.py` and `tests/test_eval_runs.py`: per-question compare of `/wiki-eval` runs with an exact sign test, run labels for A/B variants, flaky-question detection. `skills/wiki-eval/SKILL.md` writes `wiki/eval/runs.jsonl` and runs the compare in Step 4.
- `.github/workflows/ci.yml`: unit tests, inbox tests, the volatile regression, `bench/run.py` (fails on a regression) and the hook's Go tests.

## Patches the live wiki needs

- Copy `scripts/eval_runs.py` into `$WIKI_ROOT/scripts/` and sync `skills/wiki-eval/SKILL.md`.
- Run the new `lint.py` once by hand before the nightly uses it. Expect it to flag people pages for handles not on the allowlist and any stray empty files; both are real defects, but a large first report should be triaged, not auto-fixed.
- The new gate drops more sessions. On the old 3-day sample the first gate dropped 3 of 81; re-measure the drop rate on a week of real sessions before trusting the new rate.
