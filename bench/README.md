# bench: a deterministic score for the kit's scripts

`/wiki-eval` measures whether a live wiki answers questions. It needs your wiki,
fresh agents and a grader, so a run costs hundreds of thousands of tokens and
its result moves with the wiki. That makes it a poor signal for changing the
kit's own scripts. `bench/` is the cheap signal: fixed cases, fictional
fixtures, stdlib only, no network, a few seconds per run. Score every edit.

```bash
python3 bench/run.py                    # scoreboard vs baseline.json; exit 1 on any regression
python3 bench/run.py gate --fails       # failing dev cases of one suite
python3 bench/run.py --json             # for loops and CI
python3 bench/run.py --update-baseline  # accept the current scores (commit baseline.json with the change)
```

`/wiki-eval` runs are compared with `scripts/eval_runs.py` (per-question flips and a sign test over `wiki/eval/runs.jsonl`). Findings for this benchmark: [docs/upgrades/bench.md](../docs/upgrades/bench.md).

## Suites

| Suite | Script under test | Score |
|---|---|---|
| `gate` | `capture_sessions.sensitive_match` (also the locator registry's filter) | balanced accuracy: mean of people text dropped and work text kept |
| `lint` | `lint.py` on a small clean wiki (`suites/lint/base.py`) with planted defects and clean variants | balanced accuracy: defects flagged, clean variants not |
| `locate` | `build_locators.py` on a fictional home folder (`suites/locate/fixture.py`) | share of "where is X" cases where one query word, grepped over `locators.md`, returns at most 15 lines including the target |
| `volatile` | `check_volatile.extract` + `verdict` | balanced accuracy: stale sentences reported stale, true sentences (with every line of `tests/volatile/sentences-*.txt`) not reported |

Each suite is `suites/<name>.py` with a `run()` that returns per-case results
(`id`, `split`, `ok`, optional `weight`, `detail`) and optional `metrics`.
Its cases and fixtures live in `suites/<name>/`. Every person, repo and
project in them is fictional.

## Hillclimb rules

1. **Tune on dev only.** `--fails` prints dev failures. Holdout failures stay
   hidden unless you pass `--reveal-holdout`.
2. **A reveal spends the holdout.** After a reveal, move the revealed cases to
   dev (add a `note`), then write the same number or more of new holdout cases
   *before* scoring again. Log the refresh with a `// --- holdout refresh <date>`
   comment line.
3. **Write cases from evidence.** Each case should trace to a failure seen in
   real use: a findings doc in `docs/upgrades/`, the effectiveness review, a PR
   review, or a session. Add the category (`cat`) so the score can be read by
   failure mode.
4. **No regressions.** `run.py` exits 1 when any suite's dev or holdout score
   drops below `baseline.json`. Raise the baseline in the same commit as the
   change that earned it.
5. **Report both splits.** A change is an improvement when dev rises and
   holdout does not fall. A dev gain with a flat holdout is likely overfit.

## Score history

| Date | Suite | Change | dev | holdout |
|---|---|---|---|---|
| 2026-12-20 | gate | baseline (main) | 0.602 | 0.503 |
| 2026-12-20 | gate | reports, hiring, leave, reorg and pronoun judgments; technical nouns after eval words | 1.000 | 0.955 |
| 2026-12-20 | gate | holdout refresh: 1 revealed case to dev, 6 new blind cases | 1.000 | 0.921 |
| 2026-12-20 | volatile | baseline (main) | 0.781 | 0.682 |
| 2026-12-20 | volatile | landed, shipped, in review, needs a rebase, LGTM, build broken | 1.000 | 0.727 |
| 2026-12-20 | volatile | holdout refresh: 6 revealed cases fixed and moved to dev, 11 new blind cases | 1.000 | 0.875 |
| 2026-12-20 | locate | baseline (main) | 0.700 | 0.375 |
| 2026-12-20 | locate | rank specs/TDDs/designs first under the cap; walk `reference/` and `evidence/`; type docs by title | 0.900 | 0.750 |
| 2026-12-20 | locate | classify on the path below the docs root or home, not the absolute path | 1.000 | 0.875 |
| 2026-12-20 | lint | baseline (main), after correcting one case to match the schema (history files belong in `index.md`) | 0.650 | 0.750 |
| 2026-12-20 | lint | empty pages, frontmatter (slug, updated, unclosed), duplicate slugs, people off the allowlist, %20 and `<...>` links | 1.000 | 0.938 |
| 2026-12-20 | all | main re-scored on the final cases (gate, volatile, locate, lint dev/holdout) | 0.647 / 0.705 / 0.700 / 0.644 | 0.534 / 0.833 / 0.375 / 0.750 |
| 2026-12-20 | gate, lint | name-possessive judgments; repo pages carry `repo:`; any allowlist id; lint crashes fail | 1.000, 1.000 | 0.921, 0.938 |
| 2026-12-20 | gate, lint | narrow checked out, backfill, diagnosed, reorg; quiet/concerns/quality/missed only right after a name; revealed g064 to dev, 2 new blind cases; duplicate slugs only when linked | 1.000, 1.000 | 0.921, 0.938 |
| 2026-12-21 | gate, lint | common-word name parts (mark, max) match only capitalized; plural "my reports"; people departures; "pr-feedback" skill names; ADR-numbered decisions and people/README.md lint clean | 1.000, 1.000 | 0.921, 0.938 |
