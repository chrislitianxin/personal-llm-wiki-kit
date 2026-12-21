# Volatile facts: check PR and CI claims live

**Verdict: go for PR and CI state. No-go for feature gates, rollout % and ticket status.**

## Idea

Some facts on wiki pages go stale within days: a PR is open, draft, approved or merged; CI is red or green; a branch conflicts; a gate is on; a rollout is at 50%; a ticket is in review. Mark these with an as-of date and check them against GitHub before a session repeats one as current.

## Backtest

Run on one working wiki: 31 project pages plus `now.md`, checked against live GitHub on a single day.

Method:

1. `scripts/check_volatile.py` finds PR refs on a page (`repo#N`, links to `sources/prs/` snapshots, GitHub URLs, bare `#N` resolved to the last named repo).
2. It assigns claim words to the nearest ref: merged, closed, open/unmerged, draft, approved, review required, CI red/failing, green, conflicting.
3. It dates each claim from the dated entry or heading above it, an `As of` line, an inline `(as of …)`, or the page's `updated:`.
4. It resolves every PR in batched GraphQL calls and marks the claims GitHub contradicts.

Extractor precision was hand-checked on two stratified samples. First version: 11 wrong extractions in 71. Final version: 2 in 72, both fixed. 3.4% of claims fall back to the page's `updated:` date, which makes them look younger than they are.

### Size

| Scope | Claims | Distinct PRs | Pages | Time |
|---|---|---|---|---|
| Project pages + `now.md` | 708 | 529 (86 open) | 32 | 7 s |
| Plus repo, concept, decision and meta pages | 1,469 | 834 | 66 | 40 s |
| PR snapshots under `sources/prs/` | 1,185 | 1,185 | 1,185 | 12 s |
| One page | ~30 | | | 5–8 s |

### Stale rate by age

| Age | Claims | Contradicted | Rate |
|---|---|---|---|
| <1 day | 19 | 1 | 5% |
| 1–7 days | 68 | 21 | 31% |
| 7–30 days | 260 | 53 | 20% |
| >30 days | 361 | 95 | 26% |
| All | 708 | 170 | 24% |

### Stale rate by claim type

| Claim | <1d | 1–7d | 7–30d | >30d | All |
|---|---|---|---|---|---|
| merged | 0/3 | 0/23 | 4/99 | 1/198 | 5/323 |
| closed | 0/1 | 0/0 | 0/4 | 0/4 | 0/9 |
| approved | 0/5 | 0/26 | 0/52 | 0/43 | 0/126 |
| CI green | 0/0 | 0/7 | 0/32 | 2/13 | 2/52 |
| draft | 1/4 | 4/7 | 14/32 | 37/47 | 56/90 |
| CI red | 0/4 | 5/7 | 18/47 | 25/27 | 48/85 |
| open / unmerged | 0/0 | 2/6 | 5/5 | 27/37 | 34/48 |
| review required | 0/2 | 3/3 | 10/11 | 3/7 | 16/23 |
| conflicting | 0/0 | 11/11 | 2/3 | 3/3 | 16/17 |

Claims about an open PR older than a day: 163 of 242 stale (67%). Merged, closed, approved and green: 7 of 510 contradicted (1.4%), all write-time or extraction errors.

Most stale claims sit in dated history entries. "CI red on 11-19" is a correct record of 11-19, so those are not defects. The defect is a session or the priority brief repeating such a line as current.

PR snapshots: 56% no longer match their recorded `state:`. Counting merged PRs from snapshots gives the wrong count.

### Gates

The work repo's gate enum lists gate names only. Per-account on/off and rollout % live in a runtime flag service. Of 16 gates checked by name, 9 were in the enum; the other 7 were defined only in another repo, renamed, or still proposed in an open PR. Repo config can confirm a gate exists. It cannot confirm a rollout state. Ticket status was not checked.

### Transcript cases

A 60-day transcript scan found 6 sessions where the assistant said a wiki fact was stale. The check catches 2 of 6:

| Case | Type | Caught |
|---|---|---|
| A PR stack recorded as failing CI; live CI was passing | PR CI | Yes |
| "One of seven merged" counted from PR snapshots; two had merged | PR state | Yes (snapshot mode) |
| An action item that may have been done | Action item | No |
| A deferred design decision | Decision | No |
| An eval graded against a stale priority brief | Priorities | No |
| Two contradicting library decisions | Decision | No |

The 4 misses are not volatile facts in this sense.

## What was built

- `scripts/check_volatile.py`: stdlib plus `gh`. State for every PR in one GraphQL call per 100 PRs; review, mergeable and CI only for open PRs, 25 per call, 8 calls in parallel, 60 s budget. Exit 0 clean, 1 stale found, 2 script or input error, 3 GitHub unreachable or some claims unchecked. `--all` checks every claim instead of only the newest per PR, `--json` dumps every claim with its live state.
- `scripts/volatile_repos.example.json`: GitHub owner, repo aliases, scope words and bare-`#N` ranges. Copy to `volatile_repos.json`.
- Convention in `templates/CLAUDE.md.tmpl` ("Volatile facts").
- `skills/wiki-query/SKILL.md`: run the check before stating a PR/CI fact as current.
- `scheduled-tasks/wiki-nightly/SKILL.md`: refresh stale PR/CI claims in Status blocks and `now.md` with `--all`; act only on `now:` lines.

A single GraphQL call asking for CI rollups on 80 PRs returned HTTP 502 and EOF repeatedly. The two-phase fetch has not failed since.

## Markup convention

Two options:

- **A. Visible text.** `As of YYYY-MM-DD.` opening a current-state block, or `(as of YYYY-MM-DD)` ending the sentence. PR refs as `repo#N`.
- **B. Hidden marker.** An HTML comment or a Dataview inline field after the claim.

Picked A. The reader needs the age to discount the claim; a hidden marker helps only the script. A renders as plain text in Obsidian without plugins. Dated history entries need nothing.

## Patches the live wiki needs

1. Schema `CLAUDE.md`: the "Volatile facts" section.
2. `wiki-query` skill: run the check before stating PR/CI state.
3. Global `~/.claude/CLAUDE.md`: one line in the wiki pointer. Most wiki reads in the scan came through that pointer, not the skill.
4. Nightly (optional): volatile refresh before the brief.
5. Create `scripts/volatile_repos.json` from the example.

## Open questions

- Should the nightly also rewrite `sources/prs/` snapshot `state:` fields? They are immutable inputs by the schema's rule, so the check reports instead.
- Gate state needs a read path into the flag service. Worth it only if gate claims start causing wrong answers; none of the 6 transcript cases was a gate.
- Ticket status could use the issue tracker's API the same way. Not measured.

## Review fixes (second pass)

A self-review found that the first version reported false stale claims, so the nightly refresh was withdrawn until they were fixed. Changes:

- Claim words that are negated, future, conditional, resolved or past no longer count ("not merged yet", "until X merges", "will be merged", "no conflicts", "conflicts resolved", "no longer red", "CI was red yesterday"). Words used as plain adjectives ("a draft state", "the failing test", "approved-creatives") no longer count either.
- "are"/"were" groups claims only when it follows a list of refs ("api#1 and web#2 are open"), not anywhere in the clause. A clause with no ref inherits the refs before it only when it opens with CI, checks, it, they, both, GitHub and similar.
- Unknown live values are never stale. `mergeable: UNKNOWN`, a null `reviewDecision`, a pending CI rollup, a missing second-pass node and a repository GitHub cannot resolve are reported as unchecked.
- A PR whose repo was guessed (from prose or number ranges) and does not exist is unchecked, never stale. A bare `#N` far outside the named ref's number range takes the repo its range gives.
- Exit codes: 0 clean, 1 stale, 2 script or input error (bad flag, bad config, unreadable page, crash), 3 GitHub unreachable or some claims unchecked. Unchecked claims print on stdout.
- All GitHub calls share a 60 s budget: 20 s per call, 2 attempts. A hung `gh` ends the run in about 40 s with exit 3.
- Also fixed: a snapshot with no `repo:`, date ranges across a year end, `#1234 …` lines read as headings, invalid dates, one frontmatter parser for all three uses.
- The nightly refresh runs with `--all` and edits only lines printed with `now:`.

Results:

| Check | Before | After |
|---|---|---|
| Review's 43 test sentences with known live state | 28 false stale | 0 |
| Live wiki, 32 pages: stale reports | 183 | 176 (plus 21 unchecked) |
| Stale reports removed by the fixes | | 10, all false |
| Stale reports added by the fixes | | 4, all true |
| Random sample of 40 stale reports | 1 false (wrong repo, now fixed) | 0 false |
| Open-PR claims older than a day, stale | 169 of 242 (70%) | 166 of 232 (72%) |
| Merged/closed/approved/green claims, stale | 9 of 457 | 5 of 411 |

Known false stale reports before the fixes: at least 11 of 183 (6%). After: 0 of 40 sampled.

## Review fixes (third pass)

A delta review found 16 more phrasings that read as stale when the sentence was true, plus exit-code gaps. Changes:

- "are"/"were" groups only the list of refs right before the verb. "both" no longer spreads a claim to every ref in the sentence.
- Present-tense "merges" no longer counts as merged. "merged into <a non-default branch>", "merged by Friday", "gets merged", "being merged" and "shall be merged" are future or not a PR merge.
- For CI red/green and approved/review-required, the word written last wins ("red → green", "went red, then green").
- Past, negated and qualified forms no longer count: "had conflicts", "zero conflicts", "conflicts with <another PR>", "stopped failing", "draft until yesterday", "green except for", "was approved, then … requested changes".
- A ref after the claim word never takes the claim across a parenthesis or a dash.
- "All checks are red on it" takes the previous sentence's last ref only.
- NOT_FOUND from GitHub is unchecked: the number may be an issue, or the repo guess may be wrong.
- Config type errors and a snapshot with no `repo:`/`number:` exit 2. The unchecked marker is a sentinel object, so a failed second pass never reads as live values.
- Nightly: exit 1 with unchecked lines logs "partial"; exit 2 or 3 edits nothing. The `now.md` check handles every exit code and never blocks the run. wiki-query runs with `--all` and does not offer to fix dated history entries.
- `tests/volatile/run.py` replays 143 sentences from both reviews, each true for a given live state. It must print 0 false stale.

| Check | Before | After |
|---|---|---|
| 143 review sentences | 29 false stale | 0 |
| Live wiki, 32 pages: stale reports | 176 | 174 |
| Stale reports removed | | 4 (3 false, 1 conditional) |
| Stale reports added | | 2, both true (merged today) |

## Follow-up (2026-12-20): recall

`tests/volatile/run.py` checks only that true sentences are not reported stale, so a checker that reports nothing passes it. `bench/suites/volatile` adds sentences that are stale and must be reported. On the first case set main missed 7 of 16 stale dev sentences (13 of 22 in the final set, dev 0.705), all written in words pages use that the vocabulary lacked: landed, shipped, went in, in main, in/out for/up for review, needs a rebase, has a conflict, LGTM, build broken, checks passing, ready to merge. With those words: dev 0.781 → 1.000. On the refreshed holdout main already scores 0.833, so the holdout gain is one case (0.833 → 0.875). The 143 regression sentences still give 0 false stale. Run `python3 bench/run.py volatile`.
