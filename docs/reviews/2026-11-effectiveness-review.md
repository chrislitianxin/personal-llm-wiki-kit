# Effectiveness review, 2026-11

This review measures one live wiki built from this kit over 60 days (2026-09-27 to 2026-11-26). The data comes from Claude Code session transcripts, the wiki's `log.md`, its eval runs and its lint output. The scan script and the per-session data stay with the live wiki, because they contain work content.

## Verdict

The wiki is accurate and gets read. The nightly keeps it current on most weekdays, though 7 weekdays in the window have no nightly entry. The kit lacks the eval skill the live setup added. Most requests to the wiki are locate requests ("where is the spec / artifact / video / benchmark"), and the page layout does not serve them well.

## Wiki health

| Measure | Value |
|---|---|
| Pages | 275 (42 projects, 165 decisions, 32 people, 15 concepts, 7 repos, 12 meta, 2 other) |
| Lint | clean |
| Weekdays with no nightly entry | 7 (at least 5 were failed runs: one never dispatched, others crashed) |
| Eval, last run | 16/16 answers, 16/16 primary pages, 22/25 seeded pages, 2/2 sensitivity gate |
| Eval question set | unchanged since June; 4 of 16 answer keys stale |

## Usage

Session counts depend on how sessions are classified. This review counts a session as interactive when its first message came from the user. That excludes the nightly, other scheduled tasks, messages from other sessions, and 444 sessions from an automated code-review benchmark.

| Measure | Value |
|---|---|
| Interactive sessions started in the window | 1,030 |
| Interactive sessions that opened a wiki page or the index | 228 (22%) |
| `wiki-query` / `wiki-ingest` / `wiki-inbox` calls | 19 / 3 / 0 |
| Manual `ingest` log entries | 25 in June, 0 in November |
| Automated `distill` + `brief` log entries | about 36 per month |

A wider count that also includes automated sessions gives 1,620 sessions and 200 readers (12%). Either way, most reads come from sessions that follow a pointer to the wiki in the global `CLAUDE.md`, not from `wiki-query`. `log.md` gets a `query` entry only when a session chooses to write one. It has 7 for November, while 85 interactive sessions read pages that month.

## Patterns

1. Locate requests are the most common use. Typical first prompts ask to find a design doc, a spec, an artifact, a demo recording, a benchmark report or test results. Pages are organized by project and decision, so the agent searches several folders before it finds the target, or does not find it.
2. Code review sessions read decision pages for background on the change under review.
3. 12 sessions hit a gap or a stale fact. In 6 the wiki had nothing on the target, such as a design folder no page linked to, or a page lost from a scratch folder. In 6 it was stale, such as a PR merge count from old PR snapshots, or a CI status from two weeks earlier.
4. Work done in sessions never reaches the wiki. Specs, benchmarks, artifacts and demo videos are produced in Claude Code sessions. The nightly reads chat, PRs and meetings, not session transcripts.
5. Nobody triages the inbox. `wiki-inbox` ran 0 times. Candidate people and ADR candidates carry over for days. The owner reads a separate daily debrief instead.
6. The nightly is expensive and slow. Nightly sessions used about 19M output tokens and about 2.9B cache-read tokens in 60 days. `log.md` is 517 KB, mostly lists of processed IDs, and `index.md` is 65 KB. The 11-26 run started at 04:19, 2h10m after its slot, and took about 5 hours.
7. The wiki was not under git, so nightly writes had no diff or rollback. `lint.py` fails unless run from the wiki root. A few stray empty files had built up.

## Kit drift

The kit has one commit (2026-06-16). It already ships the `now.md` brief and source-drift hashing. It does not ship the `wiki-eval` skill. The live nightly task is 155 lines against 113 in the kit, and the live `CLAUDE.md` schema is 486 lines. The kit-sync PR has the full diff classification.

## Upgrades under test

Each idea gets its own backtest against the same 60 days and its own PR with a findings doc in `docs/upgrades/`.

| Idea | Branch | Addresses |
|---|---|---|
| Locator registry (`wiki/locators.md`) built nightly | `upgrade/locators` | pattern 1 |
| Session capture pass (`wiki-capture`) | `upgrade/capture` | pattern 4 |
| Volatile-fact markup checked live with `gh` | `upgrade/volatile` | pattern 3 |
| Nightly cost cuts: processed-ID state file, log archive, index split, `lint.py` cwd fix | `upgrade/cost` | patterns 6, 7 |
| Inbox items with ages and auto-expiry, surfaced in a daily debrief | `upgrade/inbox` | pattern 5 |
| PostToolUse hook that logs wiki reads | `upgrade/readlog` | usage measurement |
| Eval refresh with locate, what-changed and volatile-fact questions | `upgrade/eval` | stale eval keys |
| Sync the kit with the live setup | `sync-2026-11` | kit drift |

The live wiki was put under git directly, with no remote. Its `.gitignore` keeps people pages, decision pages and `inbox.md` untracked, so those still have no rollback.
