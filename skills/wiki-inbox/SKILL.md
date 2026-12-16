---
name: wiki-inbox
description: |
  Walk the user through what the nightly wiki run surfaced in inbox.md (candidate people to allowlist, decisions in flight, conflicts, source drift), apply or reject each item, and summarise the rest of the run. Use for "morning wiki", "what did the wiki do overnight", "triage the wiki inbox", "any wiki updates", "what's in the wiki inbox". Not for questions about wiki content (wiki-query) or filing a new source (wiki-ingest).
---

`$WIKI_ROOT` = `<WIKI_ROOT>`. Use absolute paths in tool calls; run scripts from `$WIKI_ROOT`.

FIRST: read `$WIKI_ROOT/CLAUDE.md`. Hard rules 5 and 6 decide who gets a people page and how people-page text is handled.

The owner invoked this skill on their own wiki, so quoting people-page text inside this session is fine. That text leaves the wiki (Slack, PR, doc) only after the owner confirms.

## 1. Read

Read `$WIKI_ROOT/inbox.md` and the last 3 days of `$WIKI_ROOT/log.md` (`grep -n '^## \[' log.md | tail -40`, then read from the right line). No `inbox.md`: say no nightly run has completed yet and stop.

## 2. Summarise the FYI sections

Run health, "Slack distill", "PR ingest", "Meeting notes ingested", "Captured from sessions", "Org signals that may impact you" and "Upcoming (next 7 days)" need no answer. Summarise them in a few lines. Call out an org signal or a skipped pass that needs the owner to act.

**People pages the run changed (hard rule 6).** The run reports these only as a count, so list them: `find $WIKI_ROOT/wiki/people -name '*.md' ! -name allowlist.md -mtime -3`. For each, show the Relationship and Politics / nav notes sections and ask: keep or rewrite? Write the owner's wording on a rewrite.

## 3. Walk the items that need an answer

Items under "Needs review" carry ids from `scripts/inbox_items.py`; list them with `python3 scripts/inbox_items.py list --cat <cat>`. If the script is missing, the items are plain bullets: apply the same answers by hand and skip the script calls. Take one section at a time and get the owner's answer on each item before acting on it.

**Candidate people (`person`, hard rule 5).** Show handle, role (look it up with Slack user search if needed) and runs seen. Ask: promote, skip or block?
- Promote: add the handle's line to the right Active tier in `wiki/people/allowlist.md` and mark its Candidates bullet `promoted YYYY-MM-DD`, keeping the bullet's notes; then `inbox_items.py answer <id> yes` and `done <id>`.
- Block: `answer <id> no` (suppressed for 60 days).
- Skip: leave it; it expires after 14 days without a new sighting.

**Decisions.** For a decision page the run filed, show it and ask: keep, rewrite or delete? Delete removes the file and its `index.md` line. For an `adr` item, show its question and refs and ask: file now, later or drop?
- File now: write `wiki/decisions/<YYYY-MM-DD>-<key>.md` from the decision template in CLAUDE.md, add it to `index.md`, then `answer <id> yes` and `done <id>`.
- Later: `answer <id> later`. Drop: `answer <id> no`; it will not come back.

**Conflicts (`conflict`).** Show the two readings side by side with their sources. Ask which is right, or whether it is a real fork that needs a decision page. Apply the fix, then `answer <id> yes` and `done <id>`; or `answer <id> no`.

**Open asks (`ask`).** Show the question and its PR. `answer <id> yes|no|later` as the owner says.

**Source drift ("Sources changed since last sync").** For each page and source, show the page's Status and one line on what changed in the source. Ask: update the page now, mark reviewed, or defer?
- Update now: re-read the source and update the page as in wiki-ingest step 2.
- Mark reviewed: nothing to write. The nightly stored the new hash when it flagged the pair, so the flag does not repeat.
- Defer: add a dated line to the page's Open questions naming the changed source. The next run overwrites `inbox.md` and does not flag the pair again, so the page is where the deferral survives.

Do not edit `.wiki-source-hashes.json` by hand in any of these steps.

## 4. Rewrite inbox.md

Overwrite `inbox.md` with `# Wiki inbox — last triaged YYYY-MM-DD HH:MM` and a "Needs review" section holding the output of `python3 scripts/inbox_items.py render`. Items not reached stay open in the script. If the owner stops partway, keep every untouched item.

## 5. Log and lint

Append to `log.md`:
```
## [YYYY-MM-DD] manual-edit | inbox triage

<N promoted, M blocked, P people pages rewritten, D decisions filed, C conflicts fixed, R drift reviewed, L deferred>
```
Run `python3 scripts/lint.py` and fix what it reports. Done when lint exits 0.
