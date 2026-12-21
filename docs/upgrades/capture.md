# Upgrade: session capture

Verdict: **go, narrowed.** Capture artifact locators, run results and decision candidates from Claude Code sessions into project pages. Leave out status, PR state and anything about people. Land it after the locator registry and write only what the registry cannot see.

## Idea

The nightly reads Slack, PRs and meeting notes, but not Claude Code sessions. Specs, design docs, benchmarks, test runs, demo videos, Claude artifacts, Confluence pages and Jira tickets made in sessions never reach the wiki. The most common request a wiki-reading session gets is "where is X", and these are often the X.

A nightly pass reads one compact digest per session (never the raw transcript) and adds one locator bullet per durable thing to the owning project page's `## Artifacts` section.

## Backtest method

1. `scripts/capture_sessions.py` builds a digest per session-day: first prompt, a few later prompts, doc and media paths written (code edits as counts only), PRs opened, Jira created, Confluence created or updated, Artifact publishes, Drive files, Slack upload titles, links cited in replies, and the last reply (900 chars).
2. Dropped before the digest: scheduled tasks, bench folders, wiki and people-facing skills, trivial sessions, and every session the sensitivity gate catches (see Sensitivity).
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

Recall, first run (high-importance items): locators 5/15, results 1/3, decisions 0/6. The digest already held 12 of the 15 high-importance locator links; the model dropped them because the first skill took only things a session made. Six were links a session found for the user, not made. Two were Confluence updates the digest recorded with no title or URL.

Fixes: the digest now extracts claude.ai, Confluence, Jira, Drive and Slack-file URLs from replies, and records Confluence updates with title and URL. The skill takes a cited link as a "found locator" when the session located it for the user.

Recall, re-run on the same 10 sessions: 31 captures, 0 names. High-importance recall 13/24 (54%), up from 6/24 (25%): locators 8/15, results 3/3, decisions 2/6. Medium: 9/36. The remaining high misses are links a session read but did not make or locate, and duplicate copies of a video already captured.

Decisions stay weak: they sit in mid-session replies the digest does not keep. They only feed the inbox.

Missing-or-stale cases (12): capture would have prevented 1 fully (a design-doc folder made in a session and never linked) and 1 partly (a spec review was in the digest; the spec's Confluence URL was not). Six were volatile PR/CI state, which capture skips by design. Two were people content, which it must not capture. Two were not session-made.

Overlap with the locator registry: 38 of 88 locators were already in it (all artifacts, most videos). 50 were not: 14 Jira tickets, 4 Confluence pages, 17 specs, 6 design docs and 9 test/benchmark/video/report files. The registry has no Jira or Confluence source and caps docs per folder.

Cost: the digest script takes 15–30 s per day of sessions. Digests average 7.4K tokens per day (capped at 60K chars, about 15K tokens), about 0.3% of the sessions' own output. The dry-run agents used about 48K tokens per day of sessions including reading the schema, skill and index. A nightly pass covering one day should cost 30–50K tokens.

## Sensitivity

The first filter missed one people-evaluation session that used no review or career term; it reached a digest before the dry run started. A review of this PR then reproduced six more leak paths. The gate was rebuilt to fail closed:

- Every human prompt in the whole transcript is checked, including prompts before `--since`, with no length cap.
- The rendered digest is checked too, plus every cwd, branch and written path, the closing reply, Jira summaries and artifact titles. Text is checked as written and with path separators turned into spaces.
- A session that shares any event with a dropped session (a fork) is dropped.
- Names come from the people allowlist: full names, handles, name parts, and candidate handles named at the start of a bullet. Names match in any case, except name parts that are also common words (`COMMON_WORDS`: mark, max, pat, …), which match only as "Mark" or "MARK", so "max width" and "mark ready" are not names. A lowercase "max's performance" is not caught. A candidate bullet that says it is "not a person" adds no names. A missing or empty allowlist stops the script (exit 3) unless `--allow-empty-allowlist` is passed. A script that imports the filter without an allowlist gets a match for every text, so it drops instead of keeps.
- People-facing skills (standup, Slack, coaching, review and hiring skills) drop a session wherever they appear in it, not only first.
- The wiki root comes from `WIKI_ROOT` or, failing that, the folder above the script.
- Vocabulary covers reviews and calibration, promotion and career, compensation, performance plans, 1:1 and 1-1 meetings, interviews and hiring, growth plans, judgments of "his" or "her" work, and evaluation words near a name. It is a superset of the locator registry's built-in filter, except five technical phrases that filter also caught: a package install, a careers page, a relationship with a table, feedback on a PR, and `360` as an SVG size.
- `--check FILE` runs the same rules plus "any allowlisted name" over the lines the skill is about to write.

Repro sets from two review rounds: 11 of 11 and then 28 of 28 sensitive cases dropped or skipped (lowercase short names, 1-1 meetings, people skills used mid-session, evaluations of someone not on the allowlist, titles and paths). The benign control and 6 of 6 ordinary cases were kept (a package install, "handle errors", a database relationship, an endpoint performance review, a careers page, feedback on a PR). On three real days the stricter gate drops 3 of 81 session-days that the first gate kept (3.7%). All three come from one session and its fork, which assigned workstreams to named people.

The gold set flagged 5 people items in the 10 sampled sessions; none appeared in any proposal. The gate is still a set of regexes and can miss a people question phrased with none of its words. The skill re-checks every output line, never writes people or decision pages, and writes link lines, not prose.

## What was built

- `scripts/capture_sessions.py` (stdlib): `--since/--until`, `--format md|json`, `--budget-chars` (default 60,000; sessions past the cap move to the next run through an `Effective until` timestamp), `--check FILE`, `--allow-empty-allowlist`, `--show-sensitive` (audit only). Exit 2 when the transcripts folder is missing, 3 when the allowlist is. Reads `$WIKI_ROOT/wiki/people/allowlist.md` for names. Config by env: `WIKI_ROOT`, `CAPTURE_REPOS_ROOT`, `CAPTURE_SKIP_PROJECTS`, `CAPTURE_SKIP_SKILLS`, `WIKI_OWNER_NAME`.
- `skills/wiki-capture/SKILL.md` (user-invoked): window from the last `capture |` log entry; digest; placement; pick locators, found locators, results and decision candidates; dedupe against page folders and the locator registry; people gate; write `## Artifacts` bullets (max 25); lint; log; report.
- `templates/CLAUDE.md.tmpl` and the bootstrap template: `capture` log kind, `## Artifacts` section, Capture workflow, provenance rule (link the artifact, end with `_(session <id8>)_`, never link the transcript).
- `scheduled-tasks/wiki-nightly/SKILL.md`: PASS 2c with its own window, caps and skip-on-failure rule.
- `INSTALL.md`: copies the script into `$WIKI_ROOT/scripts/` and fills the skill's path placeholders.

## Open questions

- Land after the locator registry so the dedupe can grep it.
- Work with no project page: create one, or leave its locators unplaced in the inbox?
- Run `/wiki-capture` by hand once before the nightly takes over, to check the bullets.
