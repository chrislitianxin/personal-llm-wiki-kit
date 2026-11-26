# Upgrade: locator registry

Verdict: **go**.

## Idea

The most common request a wiki-reading session gets is "where is X": a spec, a TDD, a design doc, a claude.ai artifact, a demo recording, a benchmark report, a test strategy or its results. Sessions answer it by searching the disk, the artifact list, Drive and old transcripts, often for 10–45 tool calls. A generated registry, `wiki/locators.md`, lists every such item with type, title, path or URL, project and date, so one `grep` answers most of these requests.

## Backtest method

1. Took every human turn in 60 days of interactive sessions (1,568 sessions) and kept those with a locate verb (find, pull up, where is, do we have, get my, show me the) and a locate noun (spec, TDD, design doc, artifact, video, recording, benchmark, results, strategy, PR, folder, draft). 53 matches.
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

Tool calls spent locating: 293 across the 24 requests; 151 calls and 29.8 min on the 11 hits. With the registry the hits cost about 22 calls. Saved: about 130 tool calls and 26.5 minutes over 60 days, plus one clarifying question to the user that the registry would have avoided (8.2 min).

Largest wins: demo videos for four projects (45 calls), a spec kept as a Claude Doc in a second org whose URL only a session transcript held (26 calls), a feature's test strategy and runs (22 calls).

Misses (13 requests, 142 calls) by cause:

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
- claude.ai artifacts: a cached Artifact `list` text plus every Artifact publish, Artifact list result and Claude Docs create found in `~/.claude/projects/*/*.jsonl`. Transcript parsing is incremental (cache in `~/.cache/wiki-locators/`) and capped at 40 s per run.

Project assignment: the project page whose `sources:` cites the file, then ticket keys mentioned on project pages, then a `folder_project` map and `aliases` regexes from `locators.config.json`, then a hyphenated slug in the path. The rest go under `unsorted`.

Measured on the source wiki: 990 entries, 141 KB. Warm rebuild 1–11 s. Cold rebuild 221 s for 2,421 transcripts (24 GB); with the 40 s cap an empty cache fills over about six nightly runs, newest transcripts first. The file is rewritten only when an entry changes.

Kit changes: the script, the Locate workflow in `templates/CLAUDE.md.tmpl`, a Step 0b locate route in `skills/wiki-query/SKILL.md`, PASS 6 in `scheduled-tasks/wiki-nightly/SKILL.md`, and README/INSTALL lines.

## Patches the live wiki needs

Written as unified diffs for the owner to apply: the Locate workflow and layout line in the wiki's `CLAUDE.md`, Step 0b in the wiki-query skill, PASS 6 in the nightly, and a two-line pointer in the global `CLAUDE.md`.

## Open questions

- Size. 141 KB is about twice the wiki's index. Lowering the per-folder and per-project caps trades coverage for size; no backtest hit depended on PR or Confluence lines.
- 144 entries land in `unsorted`, mostly claude.ai artifacts with generic titles. Better aliases fix part of it.
- Indexing the skills folder would close one more miss for about 50 lines.
- A single transcript that takes longer than the 40 s cap to grep never finishes. None does today (the largest, 90 MB, parses in under 10 s).
- An artifact list cached from one org does not show artifacts in a second org; the transcript scan covers those only if they were published or opened on this machine.
