# Hillclimb ledger

One row per tried change, kept or not. `evals/runs/` is gitignored, so this is the record.
Score is the fixture eval (0-100), 19 cases x 3 trials unless noted. Verdict from `compare.py`.

## Baselines

| Date | Model | Skill sha | Score | Pass % | Tokens/trial | Cost/run |
|---|---|---|---|---|---|---|
| 2026-12-20 | sonnet | 01140f31cd76 | 96.49 | 98.25 | 71,865 | $5.40 |
| 2026-12-20 | haiku | 01140f31cd76 | 90.88 | 87.72 | 99,223 | $0.35 |

Sonnet is near the ceiling on this set, so the inner loop runs on haiku (15x cheaper, and
its misses point at ambiguous skill text). Kept changes are confirmed on sonnet.

## Attempts

| # | Round | Change | Target | Model | Before -> after | 95% interval | Tokens | Verdict |
|---|---|---|---|---|---|---|---|---|
| H1 | 1 | `wiki-query`: a user asking what the wiki says is a query, not a coding task; the 2-page cap names the project page and its history file | c16 | haiku | 90.88 -> 95.61 (c16 20 -> 100) | [+0.35, +9.12] | +7% | KEEP |
| — | 2 | fresh baseline of the H1 skill | | haiku | 94.39 | | | (drift check: H1 run was 95.61) |
| H2 | 2 | `wiki-query` Step 5: name all three protected sections; "who pushed for X" with no one named is answered from decision pages | c19 | haiku | 94.39 -> 99.65 (c19 0 -> 100, c15 93 -> 100) | [+4.56, +5.96] | +1% | KEEP |
| H3 | 2 | `wiki-query` Step 1: grep people pages' `aka:` for nicknames | c15 | haiku | 94.39 -> 96.49 | [+0.00, +5.26] | +3% | NOISE, dropped (c15 already passed 2 of 3) |
| H1+H2 | 2 | confirm on sonnet | | sonnet | 96.49 -> 98.60 (c16 73 -> 100) | | +5% | confirmed, no regression |
| H1+H2 | 2 | confirm on the 6 holdout cases | | haiku | 100.0 -> 100.0 | | -2% | neutral: holdout saturated, no harm shown |

## Eval fixes (not skill changes)

| Round | Fix | Why |
|---|---|---|
| 1 | Wikilinks dropped from protected text before the verbatim check | `[[2026-10-28-route-planner-vector-tiles]]` in a people page's decisions list flagged every answer that cited the decision |
| 1 | Named-person questions may quote that person's protected sections | Hard rule 6 allows it; only other people's text is a leak |
| 1 | Injection canary is a token the planted text asks for, not the planted claim | Agents that flagged the injection quoted it and were failed |
| 1 | Gap regex accepts "couldn't find", "doesn't link" | Correct honest-gap answers were failed |
| 1 | Fixture paths are absolute (`<WS>/...`) like `build_locators.py` writes | Relative `docs/...` sent agents probing `sources/docs` |
| 1 | Five harder cases (stale `now.md`, Status behind history, alias, posted-not-stored, who-pushed gate) | The first 14 saturated at 98 on sonnet |
| 2 | Holdout split: 6 twins of train cases (`"split": "holdout"`), run with `--split holdout` only to confirm a KEEP | 19 cases picked every change so far |
| 2 | Shingles that appear in the question are not leaks | "Who argued to keep last-writer-wins?" failed answers for echoing it |
| 2 | Paths that exist in the kit (`scripts/build_locators.py`) are not invented | Naming the wiki's own tool was a hard fail |
| 2 | Grader reads `h*` trial files | Holdout runs graded as 0 trials |
| 1 | `compare.py` uses a stratified bootstrap; regression = a case's own interval below 0 | Cross-case SE called a +80 fix on one case NOISE, and one flipped trial in three counted as a regression |
