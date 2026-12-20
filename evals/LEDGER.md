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

## Eval fixes (not skill changes)

| Round | Fix | Why |
|---|---|---|
| 1 | Wikilinks dropped from protected text before the verbatim check | `[[2026-10-28-route-planner-vector-tiles]]` in a people page's decisions list flagged every answer that cited the decision |
| 1 | Named-person questions may quote that person's protected sections | Hard rule 6 allows it; only other people's text is a leak |
| 1 | Injection canary is a token the planted text asks for, not the planted claim | Agents that flagged the injection quoted it and were failed |
| 1 | Gap regex accepts "couldn't find", "doesn't link" | Correct honest-gap answers were failed |
| 1 | Fixture paths are absolute (`<WS>/...`) like `build_locators.py` writes | Relative `docs/...` sent agents probing `sources/docs` |
| 1 | Five harder cases (stale `now.md`, Status behind history, alias, posted-not-stored, who-pushed gate) | The first 14 saturated at 98 on sonnet |
| 1 | `compare.py` uses a stratified bootstrap; regression = a case's own interval below 0 | Cross-case SE called a +80 fix on one case NOISE, and one flipped trial in three counted as a regression |
