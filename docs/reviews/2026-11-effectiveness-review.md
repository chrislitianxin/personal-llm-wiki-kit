# Effectiveness review, 2026-11

This review measures one live wiki built from this kit over 60 days (2026-09-27 to 2026-11-26). The data comes from Claude Code session transcripts, the wiki's `log.md`, its eval runs and its lint output. The scan script and the per-session data stay with the live wiki, because they contain work content.

## Verdict

The wiki is accurate and gets read, and the nightly keeps it current. The kit has fallen behind the live setup. Most requests to the wiki are locate requests ("where is the spec / artifact / video / benchmark"), and the page layout does not serve them well.

## Wiki health

| Measure | Value |
|---|---|
| Pages | 275 (42 projects, 165 decisions, 34 people, 15 concepts, 7 repos) |
| Lint | clean |
| Nightly runs missed (weekdays) | 0 |
| Eval, last run | 16/16 answers, 16/16 primary pages, 22/25 seeded pages, 2/2 sensitivity gate |
| Eval question set | unchanged since June; 4 of 16 answer keys stale |

## Usage

| Measure | Value |
|---|---|
| Interactive sessions started in the window | 1,030 |
| Sessions that read wiki pages | 228 (22%) |
| `wiki-query` / `wiki-ingest` / `wiki-inbox` calls | 19 / 3 / 0 |
| Manual `ingest` log entries | 25 in June, 0 in November |
| Automated `distill` + `brief` log entries | about 36 per month |

Most reads come from sessions that follow a pointer to the wiki in the global `CLAUDE.md`, not from `wiki-query`. `log.md` records only `wiki-query` calls, so it showed 7 queries for November against more than 30 sessions that read pages.

## Patterns

1. **Locate requests are the most common use.** Typical first prompts ask to find a design doc, a spec, an artifact, a demo recording, a benchmark report or test results. Pages are organized by project and decision, so the agent searches several folders before it finds the target, or does not find it.
2. **Code review uses decision pages for background.** This works well.
3. **12 sessions hit a gap or a stale fact.** In 6 the wiki had nothing on the target (a design folder no page linked to, a page lost from a scratch folder). In 6 it was stale (a PR merge count from old PR snapshots, a CI status from two weeks earlier). Two sessions were told "don't check wiki, check code".
4. **Work done in sessions never reaches the wiki.** Specs, benchmarks, artifacts and demo videos are produced in Claude Code sessions. The nightly reads chat, PRs and meetings, not session transcripts.
5. **The inbox is not triaged.** `wiki-inbox` ran 0 times. Candidate people and ADR candidates carry over for days. A separate morning-debrief skill is read every day.
6. **The nightly is expensive and slow.** Nightly sessions used about 19M output tokens and about 2.9B cache-read tokens in 60 days. `log.md` is 517 KB, mostly lists of processed IDs, and `index.md` is 65 KB. One run started 2h10m late and took several hours.
7. **Housekeeping gaps.** The wiki was not under git, so nightly writes had no diff or rollback. `lint.py` fails unless run from the wiki root. A few stray empty files had built up.

## Kit drift

The kit has one commit (2026-06-16). Since then the live setup added a `wiki-eval` skill, the `now.md` brief, source-drift hashing and a longer nightly task (155 lines against 113). The live `CLAUDE.md` schema is 486 lines.

## Upgrades under test

Each idea gets its own backtest against the same 60 days and its own PR with a findings doc in `docs/upgrades/`.

| Idea | Branch | Addresses |
|---|---|---|
| Locator registry (`wiki/locators.md`) built nightly | `upgrade/locators` | pattern 1 |
| Session capture pass (`wiki-capture`) | `upgrade/capture` | pattern 4 |
| Volatile-fact markup checked live with `gh` | `upgrade/volatile` | pattern 3 |
| Nightly cost cuts: processed-ID state file, log archive, index split, `lint.py` cwd fix | `upgrade/cost` | patterns 6, 7 |
| Inbox items with ages and auto-expiry, surfaced in a morning debrief | `upgrade/inbox` | pattern 5 |
| PostToolUse hook that logs wiki reads | `upgrade/readlog` | usage measurement |
| Eval refresh with locate, what-changed and volatile-fact questions | `upgrade/eval` | stale eval keys |
| Sync the kit with the live setup | `sync-2026-11` | kit drift |

The live wiki was put under git directly, with no remote. Its `.gitignore` keeps people pages, decision pages and `inbox.md` untracked, so those still have no rollback.
