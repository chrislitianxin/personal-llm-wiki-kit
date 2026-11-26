# Upgrade: readlog

Verdict: **go**. In 60 days the wiki's `log.md` recorded 25 `query` entries. Transcripts show 264 interactive sessions read the wiki in that time, so the log caught about 9%. A PostToolUse hook now records every read.

## Idea

`log.md` only records a query when the `wiki-query` skill runs and logs it. Most sessions read pages directly: a global `CLAUDE.md` pointer sends them to the wiki and they `cat` or `grep` the files. Usage was guessed from the log. The fix is a hook that logs each tool call that touches the wiki, so usage is measured.

## Backtest

Data: 1,728 Claude Code sessions started on or after 2026-09-27 on one machine, plus their subagent transcripts.

Method:

- A read is a Read, Grep, Glob or Bash call whose input names a wiki path. Absolute paths always count. Relative paths (`wiki/...`, `sources/...`, `index.md`, ...) count when the session's cwd is inside the wiki. The hook uses the same rules.
- Bash calls that redirect, `tee`, `sed -i`, `mv` or `cp` into the path are writes and are excluded.
- Session kind comes from the first user message: the nightly scheduled task, another scheduled task, an automated code-review run, or interactive.
- A page read is a call that names a page file. A `grep -r` over a directory counts against the directory.

### Reads by session kind

| Kind | Sessions | Sessions reading the wiki | Read calls | Calls naming a page file | From subagents |
|---|---|---|---|---|---|
| interactive | 911 | 264 (29%) | 1,992 | 559 | 544 |
| nightly | 44 | 43 | 2,146 | 871 | 773 |
| other scheduled | 127 | 23 | 731 | 2 | 597 |
| code-review runs | 646 | 8 | 22 | 9 | 0 |

- 98% of read calls were Bash (`cat`, `sed -n`, `grep -r`, `ls`). The Read tool was 38 interactive calls and Grep 4. A hook on Read alone would miss almost everything.
- 778 interactive calls (39%) targeted the `wiki/` root, mostly `grep -r`. Those show a search happened, not which page answered it.
- 27% of interactive read calls came from subagents. The hook covers them: their `transcript_path` maps back to the parent session.
- Other scheduled tasks read a PR-review queue kept in the wiki folder, not knowledge pages.

### What the log misses

| | Count |
|---|---|
| `query` entries in `log.md` | 25 |
| `wiki-query` skill invocations | 19 |
| Interactive sessions that read the wiki | 264 |

### Concentration

- The most-read page, a project page for the owner's main project, was read in 51 sessions: 19% of reading sessions.
- The next pages were `CLAUDE.md` (23 sessions), two project pages (17 and 12), a repo page (15), `index.md` (14) and `log.md` (14).
- `now.md`, the auto-generated priority brief, was read in 4 interactive sessions. The nightly regenerated it in 37 of 44 runs.

### Coverage by page group

| Group | Pages | Read by interactive | Never read by any session | Read only by the nightly |
|---|---|---|---|---|
| projects | 42 | 23 | 15 | 4 |
| repos | 7 | 7 | 0 | 0 |
| concepts | 15 | 7 | 8 | 0 |
| meta | 12 | 0 | 11 | 1 |
| decisions | 165 | 27 | 93 | 45 |
| people | 36 | 7 | 22 | 6 |

"Never read" means no tool call named the file. A directory grep may still have returned lines from it, and reads in an editor or Obsidian are not in any transcript.

### Nightly cost lead

Per run, the nightly read its people allowlist 4.4 times and its Slack channel list 4.6 times on average. It read 58 decision records, 45 of which no other session read. Rereading the same small files is a cost lead for the nightly, not a usage signal.

### Merge and archive proposal for the live wiki

Not applied. Collect 4 weeks of hook data first.

1. Archive four shipped project pages with no reads and no update since July (set `status: archived`, keep the files).
2. Merge three project pages that each describe themselves as one half of another page into those pages, with redirect stubs.
3. Merge two unread concept pages on the same subject (MCP tool authoring and MCP tool descriptions).
4. Fold an unread backend-architecture concept page into the architecture project page, which 7 sessions read.
5. Check five planning or in-development pages with no reads and no update for 2+ months. They may be paused.
6. Move five one-off design and priorities notes in `wiki/meta/` to an archive folder.
7. Keep the 93 unread decision records. Unread ADRs are normal.

## What was built

| File | Purpose |
|---|---|
| `hooks/wiki-readlog/main.go` | PostToolUse hook. Appends `{ts, session_id, cwd, tool, path, kind}` per wiki path to `$WIKI_ROOT/state/reads.jsonl`. Optional fields: `task`, `agent` (subagent id), `w: true` (Bash write). |
| `scripts/read_report.py` | Calls and sessions per ISO week and kind, top paths, and `--unread` content pages. |
| `templates/CLAUDE.md.tmpl` | Adds `state/` to the layout and a maintenance rule to check the report before proposing merges. |
| `INSTALL.md` | Points to this doc. |

Hook properties:

- It logs paths from `tool_input` only. A test that put a wiki path in `tool_response` logged nothing from it.
- It exits 0 on every path: bad JSON, empty stdin, unwritable log, unset root. A `recover` wraps the run.
- The nightly's cwd is the home directory, so cwd can't identify it. The hook reads the first 8 KB of the session transcript, finds the scheduled-task wrapper and tags `kind: nightly`. Set `WIKI_NIGHTLY_TASK` if your task has another name.
- It writes one `write()` per call to an `O_APPEND` file, so lines from parallel sessions do not interleave.
- Latency, measured at load average 25 to 55 on 10 cores: median 11 to 15 ms, p95 18 to 36 ms. `/usr/bin/true` took 5 ms and a C program that only reads stdin took 9 to 10 ms under the same load, so process start sets the floor. A `sh` plus `jq` version took 80 to 100 ms median, which is why the hook is a compiled binary. Hooks run in parallel, so a slower hook beside this one hides its time.
- Volume: about 4,900 reads in 60 days, about 16 KB of log a day.

## Install

```bash
cd hooks/wiki-readlog
go build -trimpath -ldflags="-s -w -X main.defaultRoot=$WIKI_ROOT" -o ~/.claude/hooks/wiki-readlog .
cp ../../scripts/read_report.py "$WIKI_ROOT/scripts/"
echo 'state/' >> "$WIKI_ROOT/.gitignore"
```

Back up `~/.claude/settings.json`, then add this entry to the `hooks.PostToolUse` array. Keep the entries already there.

```json
{
  "matcher": "Read|Grep|Glob|Bash",
  "hooks": [
    {
      "type": "command",
      "command": "<HOME>/.claude/hooks/wiki-readlog",
      "args": [],
      "timeout": 5
    }
  ]
}
```

Replace `<HOME>` with your home directory: exec-form hooks run without a shell, so `~` and `$HOME` are not expanded. Then read any wiki page in a new session and run:

```bash
tail -1 "$WIKI_ROOT/state/reads.jsonl"
python3 "$WIKI_ROOT/scripts/read_report.py"
```

## Patches the live wiki needs

- Add `state/` to the layout and the usage rule in the wiki's `CLAUDE.md` (same change as the template).
- Add one `upgrade | readlog` entry to `log.md`.

No change to the nightly or `wiki-query` is needed: the hook tags nightly reads itself.

## Open questions

- Should the hook also log the file names a Grep matched (from `tool_response`, names only)? That would turn the 39% of directory-level greps into page-level counts.
- The log stores paths of people pages next to session ids. It stays local and gitignored, like the pages. Decide whether that is acceptable or whether `wiki/people/` paths should be reduced to the directory.
- Reads outside Claude Code (editors, Obsidian) are not counted. Never-read lists are an upper bound on unused pages.
