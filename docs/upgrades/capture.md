# Upgrade: session capture

Verdict: **go, narrowed.** Capture artifact locators, run results and decision candidates from Claude Code sessions into project pages. Leave out status, PR state and anything about people. Land it after the locator registry and write only what the registry cannot see.

## Idea

The nightly reads Slack, PRs and meeting notes, but not Claude Code sessions. Specs, design docs, benchmarks, test runs, demo videos, Claude artifacts, Confluence pages and Jira tickets made in sessions never reach the wiki. The most common request a wiki-reading session gets is "where is X", and these are often the X.

A nightly pass reads one compact digest per session (never the raw transcript) and adds one locator bullet per durable thing to the owning project page's `## Artifacts` section.

## Backtest method

1. `scripts/capture_sessions.py` builds a digest per session-day: first prompt, a few later prompts, doc and media paths written (code edits as counts only), PRs opened, Jira created, Confluence created or updated, Artifact publishes, Drive files, Slack upload titles, links cited in replies, the last wrap-up recap and the last reply (900 chars).
2. Dropped before the digest: scheduled tasks, bench folders, wiki and people-facing skills, trivial sessions, and every session whose prompts or title match the sensitivity filter (review, promotion and career terms; people-evaluation terms; an allowlisted name near an evaluation word).
3. 14 days of sessions, run in dry-run mode by four subagents. Proposals went to a scratch folder, nothing to the wiki.
4. Precision: 15 random proposals checked against the digest and the disk.
5. Recall: 10 random sessions. A separate agent read condensed full transcripts and wrote a blind gold set (87 items). The skill was fixed after the first run and re-run on the same 10.
6. The 12 missing-or-stale cases from the 60-day review: each traced to the session that made the missing thing, then checked against that day's digest.

## Numbers

| | |
|---|---|
| Session-days seen / kept | 398 / 246 |
| Skipped | scheduled 82, trivial 36, no human prompt 19, bench 8, wiki/people skill 6, sensitive 1 |
| Proposals | 107: 86 locators, 2 unplaced, 19 decision candidates |
| Locator kinds | spec 19, design doc 15, Jira 14, demo video 13, artifact 10, benchmark 5, test results 4, report 4, Confluence 4 |
| Links | 47 URLs, 44 local paths that exist, 2 with no link |
| Precision, true | 15 / 15 |
| Precision, right page | 13 / 15 (2 landed on a concept page: the work has no project page) |
| Proposals naming an allowlisted person | 0 of 107 |

Recall, first run (high-importance items): locators 5/15, results 1/3, decisions 0/6. The digest already held 12 of the 15 high-importance locator links; the model dropped them because the first skill took only things a session made. Six were links a session found for the user ("find the demo video"). Two were Confluence updates the digest recorded with no title or URL.

Fixes: the digest now extracts claude.ai, Confluence, Jira, Drive and Slack-file URLs from replies, and records Confluence updates with title and URL. The skill takes a cited link as a "found locator" when the session located it for the user.

Recall, re-run on the same 10 sessions: 31 captures, 0 names. High-importance recall 13/24 (54%), up from 6/24 (25%): locators 8/15, results 3/3, decisions 2/6. Medium: 9/36. The remaining high misses are links a session read but did not make or locate, and duplicate copies of a video already captured.

Decisions stay weak: they sit in mid-session replies the digest does not keep. They only feed the inbox.

Missing-or-stale cases (12): capture would have prevented 1 fully (a design-doc folder made in a session and never linked) and 1 partly (a spec review was in the digest; the spec's Confluence URL was not). Six were volatile PR/CI state, which capture skips by design. Two were people content, which it must not capture. Two were not session-made.

Overlap with the locator registry: 38 of 88 locators were already in it (all artifacts, most videos). 50 were not: 14 Jira tickets, 4 Confluence pages, 17 specs, 6 design docs and 9 test/benchmark/video/report files. The registry has no Jira or Confluence source and caps docs per folder.

Cost: the digest script takes 15–30 s per day of sessions. Digests average 7.4K tokens per day (capped at 60K chars, about 15K tokens), about 0.3% of the sessions' own output. The dry-run agents used about 48K tokens per day of sessions including reading the schema, skill and index. A nightly pass covering one day should cost 30–50K tokens.

## Sensitivity

The first filter missed one session: a request to compare two teams' output before a leadership meeting. It named no review or career term. It reached the digest before the dry run started; the people-evaluation filter now drops it. The gold set flagged 5 people items in the 10 sampled sessions; none appeared in any proposal. The filter is a regex and will miss a people question with no evaluation word. The skill re-checks every output line against the allowlist, never writes people or decision pages, and writes link lines, not prose.

## What was built

- `scripts/capture_sessions.py` (stdlib): `--since/--until`, `--format md|json`, `--budget-chars` (default 60,000; lowest-signal sessions listed as deferred), `--show-sensitive` (audit only). Reads `$WIKI_ROOT/wiki/people/allowlist.md` for names. Config by env: `WIKI_ROOT`, `CAPTURE_REPOS_ROOT`, `CAPTURE_SKIP_PROJECTS`, `CAPTURE_SKIP_SKILLS`, `WIKI_OWNER_NAME`.
- `skills/wiki-capture/SKILL.md` (user-invoked): window from the last `capture |` log entry; digest; placement; pick locators, found locators, results and decision candidates; dedupe against page folders and the locator registry; people gate; write `## Artifacts` bullets (max 25); lint; log; report.
- `templates/CLAUDE.md.tmpl`: `capture` log kind, `## Artifacts` section, Capture workflow, provenance rule (link the artifact, end with `_(session <id8>)_`, never link the transcript).
- `scheduled-tasks/wiki-nightly/SKILL.md`: PASS 2c with its own window, caps and skip-on-failure rule.

## Patches the live wiki needs

Unified diffs for the wiki's `CLAUDE.md` (log kind, template section, workflow, provenance), the nightly (PASS 2c, inbox section, DO NOT line) and the global `CLAUDE.md` (list the skill as built).

## Open questions

- Land after the locator registry so the dedupe can grep it.
- Work with no project page: create one, or leave its locators unplaced in the inbox?
- Run `/wiki-capture` by hand once before the nightly takes over, to check the bullets.
