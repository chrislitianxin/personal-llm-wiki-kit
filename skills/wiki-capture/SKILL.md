---
name: wiki-capture
description: Turn recent Claude Code sessions into wiki updates (artifact locators, decision candidates). Run by the wiki-nightly pass 2c, or by hand with "/wiki-capture [since]".
disable-model-invocation: true
---

FIRST: Read <WIKI_ROOT>/CLAUDE.md. Its hard rules apply.

`$WIKI` = `<WIKI_ROOT>`
`$DOCS` = `<DOCS_ROOT>` (linked at `$WIKI/sources/docs`)

Capture what Claude Code sessions produced (specs, design docs, test results, benchmarks, demo videos, Claude artifacts, Confluence pages, Jira tickets) into the wiki, so a later "where is X" query finds it.

The pass reads **digests**, never raw transcripts. `$WIKI/scripts/capture_sessions.py` builds them. It drops scheduled runs, bench runs, wiki and people-facing skills, and every session where any prompt, the rendered digest, a path, a branch or a forked copy touches people, reviews of people, hiring or careers. A dropped session's text never reaches you, and you never open its transcript.

## Steps

### 1. Window

1. Read the last 90 days of `$WIKI/log.md` and find the newest `## [YYYY-MM-DD] capture |` entry. Its line `Capture window: <A> → <B>` gives the last window end B.
2. Set `SINCE`:
   - With B and no `since` argument: `SINCE` = B.
   - With B and a `since` argument: `SINCE` = the earlier of the two. A run must never start after B, or the sessions between B and its start are never captured.
   - Without B: `SINCE` = the `since` argument if given, else now − 30 days. The report then says "no prior capture found, 30-day floor; coverage before <SINCE> is unverified".

`UNTIL` = now, as an ISO timestamp with offset (`date -Iseconds`). A 30-day window usually passes the budget; the budget cut in step 2 then moves the window end, and later runs catch up.

Done when `SINCE` and `UNTIL` are two literal ISO timestamps you can paste into step 2.

### 2. Digest

Run, with the two timestamps pasted in:

```bash
python3 $WIKI/scripts/capture_sessions.py --since <SINCE> --until <UNTIL> --budget-chars 60000 > /tmp/wiki-capture-digest.md; echo "exit=$?"
```

It takes about a minute. On a non-zero exit, stop: report the exit code and the script's stderr (2 = transcripts folder missing, 3 = people allowlist missing or empty), and write no log entry, so the next run covers this window.

Read `/tmp/wiki-capture-digest.md` in full. The header gives kept and skipped counts and an `Effective until:` timestamp. When the budget cut sessions, the header says so; those sessions start at or after `Effective until` and the next run reads them.

Done when every session in the file has been read once and you have noted `Effective until`.

### 3. Placement map

Read the `## Projects` and `## Concepts` sections of `$WIKI/index.md`. For each session, pick the one project page its work belongs to, by cwd, branch, Jira key, PR repo, and the words in its prompt. Open a candidate page only to read its frontmatter and its `## Artifacts` section (grep for the heading), not the whole page.

A session with no clear home is **unplaced**. Unplaced is a normal outcome; never create a page for it.

Done when every session has a page or is marked unplaced.

### 4. Pick the captures

For each session, keep only these kinds. Everything else in the digest is context.

- **Locator**: a durable thing the session made, plus where it lives. Sources: `Artifacts`, `Confluence`, `Jira created`, `Media`, `Docs`, `Drive files`, `Slack uploads` (title only). A locator needs a link that a reader can open: a URL, or a local path that `test -e` confirms today. Files under `$DOCS` are locators; a folder of several new files there is one locator for the folder. Docs inside a code repo or worktree, `/tmp`, scratch notes, plan files, and files under `$WIKI` itself are not locators.
- **Found locator**: a URL under `Links cited` that the session located for the user ("where is the demo video" answered with a link) or named as the home of something it worked on. Same rules as a locator, with "(found)" after the kind. Skip links the session only passed through (a ticket it read, a page it quoted).
- **Result**: the headline number of a benchmark, eval or test run, stated in the session's Recap or Final ("the new parser cut failures from 41 to 19 of 60"). Attach it to that run's locator line; a result never stands alone.
- **Decision candidate**: a choice the user made in the session ("go with option B"), visible in the user's own prompts. Goes to the report only, as an ADR candidate. Never write a `wiki/decisions/` page from a session.

Skip: PR open/merge/CI state (the nightly PR pass owns it), code-review sessions, debugging with no durable output, answers that came from the wiki, and any fact about a person.

Dedupe: before keeping a locator, `grep -rF --include="*.md" "<url or path>" $WIKI/wiki/projects $WIKI/wiki/concepts $WIKI/wiki/repos $WIKI/index.md`, once with the full URL or `~/` path and once with the path below `$DOCS`. A hit means it is already on a page; drop it. When `$WIKI/wiki/locators.md` exists, grep it the same way: a hit there is also a drop, except for a result (keep the line, the registry carries no numbers). A bare Jira key or file name on a page is not a hit: the page has no link to it yet. Also drop repeats of a locator you already kept earlier in this run.

Done when each session has a list (often empty) of locators, results and decision candidates.

### 5. People gate

Every line you are about to write names no person: no allowlisted name, no handle, no "X's team", no "X asked for". Write "the user" or nothing. Titles that contain a name get the name removed ("Demo for review", not "Demo for <name>"). Never read or write `wiki/people/`.

Check: write every bullet, unplaced locator and decision candidate to `/tmp/wiki-capture-lines.md`, then run

```bash
python3 $WIKI/scripts/capture_sessions.py --check /tmp/wiki-capture-lines.md; echo "exit=$?"
```

Exit 0 is clean. Exit 1 prints each offending line: rewrite or drop it and run the check again. Exit 3 means the allowlist is missing: write nothing and stop, as in step 2.

Done when the check exits 0.

### 6. Write

For each placed locator, add one bullet to the page's `## Artifacts` section, newest first. Create the section directly above `## Sources` (or at the end) when the page lacks it. Bullet format:

```
- YYYY-MM-DD <kind>: <title> — <link> _(session <id8>)_
```

- `<kind>`: spec, design doc, test results, benchmark, eval, demo video, artifact, Confluence, Jira, report.
- `<link>`: a URL as a markdown link. A file under `$DOCS` as a relative link through the `sources/docs` symlink (`[spec](../../sources/docs/<project>/specs/x.md)`), so lint checks it. Any other local path in backticks with `~` for the home folder (`~/Movies/demo-recording/feature-tour.mp4`). The link is the artifact itself, never the transcript.
- A result follows the title after a colon: `benchmark: parser v2 vs v1: failures 41 → 19 of 60 — …`.
- Set the page's `updated:` to today. Leave Status alone; locators are not status.

Write at most 25 bullets per run, taking sessions in digest order. When a session's bullets would pass 25, stop before that session: its start time (the `YYYY-MM-DD HH:MM` in its heading) becomes the window end you log in step 7, so the next run reads it and everything after it.

Done when every placed locator up to the cap is on its page.

### 7. Close out

1. Run `python3 $WIKI/scripts/lint.py`; fix what it reports in the lines you added.
2. Append to `$WIKI/log.md`, where `<B>` is `Effective until` from step 2, or the earlier cut from step 6:

```
## [YYYY-MM-DD] capture | sessions | <kept> kept, <skipped> skipped (<sensitive> sensitive) | <N> locators on <M> pages | <U> unplaced

Capture window: <SINCE> → <B>
Processed sessions: <id8>, <id8>, ...
```

3. Report, as the inbox section `## Captured from sessions` when the nightly runs you, or in chat by hand: locators written (page + one line each), unplaced locators with their links, decision candidates, the window, whether the budget or bullet cap moved its end, and the skipped counts. These lines passed the step-5 check.

The window line is what makes the next run start where this one stopped, so write the log entry whenever the script exited 0, even with no bullets.
