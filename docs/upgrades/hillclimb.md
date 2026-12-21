# Upgrade: a fixture eval the kit can hillclimb against

Verdict: GO. Five rounds on 2026-12-20. Three skill changes kept, three dropped, one open PR measured.
On sonnet, over all 28 fixture questions, `wiki-query` went from 90.95 to 98.81 (+7.86, 95% interval
+5.00 to +10.71) at the same token cost.

## Idea

`/wiki-eval` grades a live wiki with keys only its owner can write, an LLM grader, and about 360K tokens a
question. #11 left the A/B harness behind because its cases come from the live wiki, and #13 shipped its
data rule with "not yet tested". So a change to the kit's own skills had no number behind it.

`evals/` is a fictional 20-page wiki with the failure modes the 2026-11 review found, 28 questions with
regex keys, a headless runner that renders `CLAUDE.md` from the kit's template and hands the agent the
kit's `wiki-query`, a grader with no LLM in it, and a paired bootstrap compare. A haiku run costs about
$0.35 and three minutes. `evals/LEDGER.md` has every attempt.

## Evidence used

- The 2026-11 review: locate is the top request; 6 of 12 stale cases were PR or CI state; code-review
  sessions read decision pages; the wiki records where things were posted more than where they are stored.
- `docs/upgrades/eval.md`: keys drift, and Status lags history.
- PR #11 (eval harness not ported) and PR #13 (planted text untested).
- Past sessions on the owner's machine ("Hillclimb", "Wiki size") were not readable from a cloud session.

## Changes kept

| Id | Change to `wiki-query` | Evidence |
|---|---|---|
| H1 | A user asking what the wiki says is a query, not a coding task; the 2-page cap names the project page and its history file | c16 20 -> 100 on haiku; run +4.74 [+0.35, +9.12] |
| H2 | Step 5 names all three protected people-page sections; "who pushed for X" with no one named is answered from decision pages | c19 0 -> 100; run +5.26 [+4.56, +5.96]; i02, written later, 0 -> 100 on sonnet |
| T3 | CLAUDE.md with index.md in one turn, then all candidate pages in one parallel turn | haiku tokens -14% [-21%, -7%], tool calls -1.2; neutral on sonnet |

Dropped: H3 (nickname lookup, noise), T1 (trim, -7% tokens, under the bar), T1+T3 (savings did not stack).

## PR #13

Within noise on score (+1.82 [-2.42, +6.36]). The planted rollback was asserted in 0 of 11 trials with the
rule and 2 of 11 without. Tokens rose 9-13%, because agents report each planted note. The rule does not
say that a claim made only inside text addressed to an AI is not a fact; the agent that asserted it said so.

## What the eval taught about evals

Ten fixes in the ledger were the grader or fixture failing correct answers: a substring canary that failed agents for
quoting an injection they refused, regexes that missed "couldn't find", wikilinks and question echoes
counted as leaks, a relative path counted as invented. Read the failing transcripts before you trust a
verdict, and add a grader test with each fix (`tests/test_eval_grade.py` has 29; `tests/test_eval_compare.py` covers `compare.py` and `run.py`).

The first set saturated at 98 on sonnet. Harder cases came from drift the review saw (stale `now.md`,
Status behind history), and the inner loop moved to haiku, whose misses point at ambiguous skill text.

A cross-case standard error called a +80 fix on one case noise; a stratified bootstrap over trials fixed it.
Token means move about 5% between identical runs, so cost claims carry an interval too.

## Ported to `/wiki-eval`

Pages read come from the `wiki-readlog` hook's rows for each eval agent when it is installed (12% of
agent-listed paths in the fixture runs did not exist as written). Echoed question words are not leaks. A
new `injection` type is graded sentence by sentence. Twins (`twin_of`) confirm a change and never pick one.
A question that passed last run is rerun twice before it is called a regression.

## Open

- The holdout scores 100 for every skill tried: it shows no harm but cannot show a gain. It needs harder twins.
- `CLAUDE.md` is ~7K tokens on every turn and half of it is page formats only writers need. Moving them
  out is the largest cost lever left, and needs an eval of the writing skills first.
- Only `wiki-query` is under test. `wiki-ingest` and the nightly write pages, and nothing scores them yet.
