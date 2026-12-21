# Upgrade: locator registry

Verdict: **go**.

## Idea

The most common request a wiki-reading session gets is "where is X": a spec, a TDD, a design doc, a claude.ai artifact, a demo recording, a benchmark report, a test strategy or its results. Sessions answer it by searching the disk, the artifact list, Drive and old transcripts, often for 10–45 tool calls. A generated registry, `wiki/locators.md`, lists every such item with type, title, path or URL, project and date, so one `grep` answers most of these requests.

## Backtest method

1. Took every human turn in 60 days of interactive sessions (about 1,600 sessions) and kept those with a locate verb (find, pull up, where is, do we have, get my, show me the) and a locate noun (spec, TDD, design doc, artifact, video, recording, benchmark, results, strategy, PR, folder, draft). 53 matches.
2. Read each match's transcript. Dropped 23 that were not locate requests and 6 that asked for something made earlier in the same session. 24 distinct requests remain (39 counting forked copies of a session).
3. For each request recorded the target, whether it was found, and the tool calls and minutes spent locating it.
4. Rebuilt the registry as of each request's date (`--as-of`: entries whose file birthtime, first transcript sighting or first artifact-list sighting is on or before that date). Scored two things: the target is present, and a one-word grep from the request returns at most 100 lines that include it.
5. Scored the written file the same way.

Caveats: moved files get a later birthtime, so the as-of build undercounts. Deleted files are missing from both runs. The grep check expands a few synonyms (an acronym to its long form, "video" to "mp4"); one hit depends on that. Savings assume a hit costs 2 calls (grep, open) and 0.3 min.

## Numbers

| | requests | with forks |
|---|---|---|
| Locate requests | 24 | 39 |
| Target present in the as-of registry | 11 (46%) | 17 (44%) |
| Found by a one-word grep | 11 | 17 |
| Present, among requests whose target is a doc, artifact, video or result file | 11 of 11 | |

Tool calls spent locating: about 290 across the 24 requests; about 150 calls and 30 minutes on the 11 hits. With the registry the hits cost about 20 calls. Saved: about 130 tool calls and 25 minutes over 60 days, plus one clarifying question to the user that the registry would have avoided (about 8 minutes).

Largest wins: demo videos for four projects (45 calls), a spec kept as a Claude Doc in a second org whose URL only a session transcript held (26 calls), a feature's test strategy and runs (22 calls).

Misses (13 requests, about 140 calls) by cause:

| cause | requests | calls |
|---|---|---|
| Looking for a past session | 3 | 26 |
| Target does not exist | 2 | 42 |
| Slack thread or file | 2 | 28 |
| Live GitHub query (PR by branch, a repo) | 2 | 4 |
| Confluence/Drive search beyond mirrored pages | 1 | 16 |
| Code in a work repo | 1 | 12 |
| Draft text that exists only in a session transcript | 1 | 12 |
| Skills folder | 1 | 2 |

None of these fit a file registry. Session search tools already cover past sessions.

## What was built

`scripts/build_locators.py`, stdlib only. Sources:

- `$DOCS_ROOT/<folder>/`: one folder entry per project folder, typed docs (spec, tdd, prd, design, plan, review, handoff, results, benchmark) up to 4 levels deep, untyped docs at the folder root, subfolders with 3+ docs as folder entries. Bulky run/corpus/data folders are skipped. 25 docs per folder.
- `sources/` snapshots (Confluence, Drive, Jira, reviews; PR snapshots capped at 3 per project; meeting recordings as video entries).
- Links in `wiki/projects/*.md` (Confluence, Google Docs/Drive, claude.ai, Figma, PRs).
- Demo recordings in `video_dirs` and `demo_globs`, titled from a sibling `<name>.video.json` when present.
- Test and benchmark folders under `results_roots`.
- claude.ai artifacts: a cached Artifact `list` text plus every Artifact publish, Artifact list result and Claude Docs create found in `~/.claude/projects/*/*.jsonl`. Transcript parsing is incremental and capped at 40 s per run. The cache lives in `~/.cache/wiki-locators/<wiki folder>-<hash>/`, one folder per wiki, and records a hash of the sensitivity filter's source and the names it reads from the people allowlist; any change to either discards it and rescans. A new candidate handle (added by the nightly after 3+ sightings, or by wiki-ingest and wiki-bootstrap) restarts the 40 s-per-run fill. Promoting a candidate adds their full name, so it restarts the fill too. The reset is required: cached entries were filtered without that name. Edits that leave the names unchanged, such as a candidate's notes, keep the cache.

Project assignment, first hit wins. A `docs/<folder>` entry goes to the project whose slug equals the folder name, then the project page citing that exact file in `sources:`, then the `folder_project` map, then the project page citing that folder most often. Everything else goes to the project page citing the file in `sources:`, then the project page mentioning a ticket key found in the title or path, then the `aliases` regexes, then a hyphenated project slug in the path. The rest go under `Unassigned`.

Privacy: claude.ai titles come from session transcripts, so a session whose user prompts match the sensitivity filter (people, reviews of people, careers, compensation) contributes nothing, and neither do its subagents. A `scripts/capture_sessions.py` next to the script supplies the filter; otherwise a smaller built-in one is used.

Failure behaviour: missing folders, dangling symlinks and bad config entries are skipped with a warning. A transcript whose grep fails is retried on the next run. Any other error exits 1 and leaves the old page in place. A lock in the cache folder keeps two runs from writing at once (exit 3). When `--wiki-root` is omitted and `WIKI_ROOT` names a wiki other than the one holding the script, the session filter would read that wiki's people allowlist, so the script exits 4 and writes nothing. An explicit `--wiki-root` overrides `WIKI_ROOT`. A `capture_sessions.py` that exists but fails to import exits 1 instead of falling back to the built-in filter.

Measured on the source wiki: about 1,000 entries, about 140 KB. A warm rebuild takes seconds. A cold rebuild parses about 2,400 session transcripts plus their subagent transcripts (24 GB); an uncapped cold build takes about 16 minutes. With the 40 s cap an empty cache fills over about 25 nightly runs, newest first, and the page says how many transcripts are still pending. The page is rewritten only when an entry changes.

Kit changes: the script, the Locate workflow in `templates/CLAUDE.md.tmpl`, a Step 0b locate route in `skills/wiki-query/SKILL.md`, PASS 6 in `scheduled-tasks/wiki-nightly/SKILL.md`, and README/INSTALL lines.

## Open questions

- Size. About 140 KB, twice the wiki's index. Lowering the per-folder and per-project caps trades coverage for size; no backtest hit depended on PR or Confluence lines.
- About 150 entries land in `Unassigned`, mostly claude.ai artifacts with generic titles. Better aliases fix part of it.
- Indexing the skills folder would close one more miss for about 50 lines.
- A single transcript that takes longer than the 40 s cap to grep never finishes. None does today (the largest, about 90 MB, parses in under 10 s).
- An artifact list cached from one org does not show artifacts in a second org; the transcript scan covers those only if they were published or opened on this machine.

## Follow-up (2026-12-20): bench suite

`bench/suites/locate` builds a fictional home folder with the miss shapes above and in `capture.md` (specs past the per-folder cap, typed docs under skipped folder names, docs typed only by their title, generic recording names) and scores the Locate workflow: one query word grepped over the page. On main: dev 7/10, holdout 3/8. Changes:

- The per-folder cap ranks specs, TDDs, PRDs and designs before plans and reviews, so 30 newer RFC plans no longer push a spec off the page. Page size is unchanged: the cap is the same.
- `reference/` and `evidence/` folders are walked; their docs rank after the rest of the folder.
- A doc whose file name says nothing is typed by its title ("Ledger export TDD: CSV columns").
- Bug: `classify()` matched type words against the absolute path, so every doc under a home or docs root containing "bench", "results" or "test-runs" was typed as a benchmark or test result. It now reads the path below the docs root or home.

After: dev 10/10, holdout 7/8. Run `python3 bench/run.py locate`.
