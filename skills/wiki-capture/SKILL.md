---
name: wiki-capture
description: Turn recent Claude Code sessions into wiki updates (artifact locators, decision candidates). Run by the wiki-nightly pass 2c, or by hand with "/wiki-capture [since]".
disable-model-invocation: true
---

FIRST: Read $WIKI_ROOT/CLAUDE.md. Its hard rules apply.

Capture what Claude Code sessions produced (specs, design docs, test results, benchmarks, demo videos, Claude artifacts, Confluence pages, Jira tickets) into the wiki at `$WIKI` = `$WIKI_ROOT` (set it in the environment; the script reads it too), so a later "where is X" query finds it.

The pass reads **digests**, never raw transcripts. `$WIKI/scripts/capture_sessions.py` builds them and drops scheduled runs, bench runs, wiki and people-facing skills, and every session whose prompts touch people, reviews of people, or careers. A dropped session's text never reaches you, and you never open its transcript.

## Steps

### 1. Window

Read the last 90 days of `$WIKI/log.md` and find the newest `## [YYYY-MM-DD] capture |` entry. Its line `Capture window: <A> → <B>` gives `SINCE = B`. With no such entry, `SINCE` = now − 3 days, and say "no prior capture found, 3-day floor" in the report. `UNTIL` = now.

Done when `SINCE` and `UNTIL` are two ISO timestamps.

### 2. Digest

```bash
DIGEST=$(mktemp -t capture-digest).md
python3 $WIKI/scripts/capture_sessions.py --since "$SINCE" --until "$UNTIL" --budget-chars 60000 > "$DIGEST"
```

The script takes about 30 seconds. Read the whole file. The header gives kept and skipped counts. A `DEFERRED` line lists sessions cut by the budget; carry those ids into the report as deferred, unread.

Done when every kept session in the file has been read once.

### 3. Placement map

Read the `## Projects` and `## Concepts` sections of `$WIKI/index.md`. For each session, pick the one project page its work belongs to, by cwd, branch, Jira key, PR repo, and the words in its prompt. Open a candidate page only to read its frontmatter and its `## Artifacts` section (grep for the heading), not the whole page.

A session with no clear home is **unplaced**. Unplaced is a normal outcome; never create a page for it.

Done when every kept session has a page or is marked unplaced.

### 4. Pick the captures

For each session, keep only these kinds. Everything else in the digest is context.

- **Locator**: a durable thing the session made, plus where it lives. Sources: `Artifacts`, `Confluence`, `Jira created`, `Media`, `Docs`, `Drive files`, `Slack uploads` (title only). A locator needs a link that a reader can open: a URL, or a local path that `test -e` confirms today. Files in the docs repo `$DOCS_ROOT` are locators; a folder of several new files there is one locator for the folder. Docs inside a code repo or worktree, `/tmp`, scratch notes, plan files, and files under `$WIKI` itself are not locators.
- **Found locator**: a URL under `Links cited` that the session located for the user ("where is the demo video" answered with a link) or named as the home of something it worked on. Same rules as a locator, kind from the context, with "(found)" after the kind. Skip links the session only passed through (a ticket it read, a page it quoted).
- **Result**: the headline number of a benchmark, eval or test run, stated in the session's Recap or Final ("the new builder halved validation failures, 41 → 19 of 60"). Attach it to that run's locator line; a result never stands alone.
- **Decision candidate**: a choice the user made in the session ("go with B", "drop the optional cards"), visible in the user's own prompts. Goes to the report only, as an ADR candidate. Never write a `wiki/decisions/` page from a session.

Skip: PR open/merge/CI state (the nightly PR pass owns it), code-review sessions, debugging with no durable output, answers that came from the wiki, and any fact about a person.

Dedupe: before keeping a locator, `grep -rF --include="*.md" "<url or path>" $WIKI/wiki/projects $WIKI/wiki/concepts $WIKI/wiki/repos $WIKI/index.md`, once with the full URL or `~/` path and once with the path below `$DOCS_ROOT`. A hit means it is already on a page; drop it. When `$WIKI/wiki/locators.md` exists, grep it the same way: a hit there is also a drop, except for a result (keep the line, the registry carries no numbers). A bare Jira key or file name on a page is not a hit: the page has no link to it yet. Also drop repeats of a locator you already kept earlier in this run.

Done when each session has a list (often empty) of locators, results and decision candidates.

### 5. People gate

Every line you are about to write names no person: no allowlisted name, no handle, no "X's pod", no "X asked for". Write "the user" or nothing. Titles that contain a name get the name removed ("Demo for review", not "Demo for <name>"). Never read or write `wiki/people/`.

Check: `grep -wF -f <(python3 -c "import sys; sys.path.insert(0,'$WIKI/scripts'); import capture_sessions as c; print('\n'.join(c.NAMES))") <your new lines>` prints nothing.

### 6. Write

For each placed locator, add one bullet to the page's `## Artifacts` section, newest first. Create the section directly above `## Sources` (or at the end) when the page lacks it. Bullet format:

```
- YYYY-MM-DD <kind>: <title> — <link> _(session <id8>)_
```

- `<kind>`: spec, design doc, test results, benchmark, eval, demo video, artifact, Confluence, Jira, report.
- `<link>`: a URL as a markdown link. A docs-repo file as a relative link through the `sources/docs` symlink (`[spec](../../sources/docs/<project>/specs/x.md)`), so lint checks it. Any other local path in backticks with `~` for the home folder (`~/Movies/demo-recording/feature-tour.mp4`). The link is the artifact itself, never the transcript.
- A result follows the title after a colon: `benchmark: v3 vs v2 validation failures: 41 → 19 of 60 — …`.
- Set the page's `updated:` to today. Leave Status alone; locators are not status.

Write at most 25 bullets per run. Over 25, keep the ones with a URL first, then media, then docs, and list the rest as deferred.

Done when every placed locator is on its page or listed as deferred.

### 7. Close out

1. Run `python3 $WIKI/scripts/lint.py`; fix what it reports in the lines you added.
2. Append to `$WIKI/log.md`:

```
## [YYYY-MM-DD] capture | sessions | <kept> kept, <skipped> skipped (<sensitive> sensitive) | <N> locators on <M> pages | <U> unplaced | <D> deferred

Capture window: <SINCE ISO> → <UNTIL ISO>
Processed sessions: <id8>, <id8>, ...
```

3. Report, as the inbox section `## Captured from sessions` when the nightly runs you, or in chat by hand: locators written (page + one line each), unplaced locators with their links, decision candidates, deferred session ids, and the skipped counts. Unplaced locators and decision candidates name no person, same as step 5.

The window line is what makes the next run start where this one stopped, so write the log entry even when you write no bullets.
