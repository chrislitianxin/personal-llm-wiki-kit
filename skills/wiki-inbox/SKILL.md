---
name: wiki-inbox
description: |
  Triage what the nightly wiki cron proposed at
  <WIKI_ROOT>/inbox.md. Walk the user through each
  surfaced item — new candidate people, source-drift flags, contradictions,
  draft decisions — and apply or reject each. Without this triage loop the
  inbox becomes a graveyard.

  TRIGGER PHRASES:
    "morning wiki"
    "what did the wiki learn"
    "what did the wiki do overnight"
    "triage inbox"
    "review overnight"
    "what's in the inbox"
    "process the wiki inbox"
    "let's go through the wiki updates"
    "what did the nightly distill find"
    "any wiki updates"
    "wiki inbox"

  ALSO TRIGGERS ON:
    - User starts their day and asks "what's new" or "any updates" with no
      other obvious context.
    - User mentions inbox.md or the nightly cron's output.
    - User asks "anything worth reviewing in the wiki."

  DO NOT TRIGGER WHEN:
    - User asks a specific question about wiki content (e.g., "what's the
      status of X") — that's wiki-query.
    - User is filing new content (capture / decide / ingest).
    - inbox.md doesn't exist yet (no overnight run has completed) — say so,
      don't pretend.

  WORKS WITH:
    - Reads inbox.md (written by the wiki-nightly cron) + last 3 days of
      log.md for context.
    - Promotes candidate people from "Candidates" section to "Active" in
      wiki/people/allowlist.md.
    - Calls wiki-decide when user wants to rewrite a draft ADR the cron filed.
    - Updates wiki/.wiki-source-hashes.json when user marks a drifted source
      as "reviewed without re-distill" (per ADR-003).
    - Hand off to wiki-query if the user wants to drill into a project page
      mentioned in the inbox.
---

## Paths (single point of change for porting)

`$WIKI_ROOT` = `<WIKI_ROOT>`
`$DOCS_ROOT` = `<DOCS_ROOT>` (symlinked at `$WIKI_ROOT/sources/docs`)

Operational paths below use the `$WIKI_ROOT` / `$DOCS_ROOT` placeholders; expand them
to the absolute paths above when calling tools (Read/Write/Bash need absolute paths).
To relocate the wiki, change only these two lines. (Bare relative paths like
`wiki/people/allowlist.md` are relative to `$WIKI_ROOT` as described in `$WIKI_ROOT/CLAUDE.md`.)

**Symlink gotcha:** `sources/docs/` is a symlink to `$DOCS_ROOT`. If you search
across `sources/` (e.g. to cross-reference an inbox item against existing docs),
use `grep -R` (capital) or search `$DOCS_ROOT/` directly — `grep -r` (lowercase)
silently skips symlinked subtrees.

---

FIRST: Read `$WIKI_ROOT/CLAUDE.md` before doing
anything. The wiki schema, page templates, and hard rules — especially #5
(people allowlist) and #6 (sensitivity-aware querying) — are defined there.
Follow them strictly.

> **Note:** `wiki-decide` and `wiki-capture` are referenced below as handoff targets but are
> **not shipped in this kit** (it ships query / ingest / inbox / bootstrap / eval). Where
> this skill says "hand to wiki-decide" / "invoke wiki-decide", instead edit the ADR / file the
> decision yourself per the templates in your wiki's `CLAUDE.md`. Do **not** try to invoke them.

## Purpose

Sit between the autonomous nightly cron and the user. The cron's job is to
PROPOSE; this skill's job is to COMMIT or REJECT each proposal item-by-item.
Without this triage step, inbox.md silently accumulates entropy and the cron's
work goes unread.

## Behavior

### Step 1 — Read inbox.md
Open `$WIKI_ROOT/inbox.md`. If it doesn't exist or is
empty: tell the user "no overnight run has completed yet — the wiki-nightly
cron runs daily at 04:09 local" and stop.

### Step 2 — Load context
Read the last 3 days of `wiki/log.md` to understand what the cron has been
doing recently. This grounds your triage in trends, not just one snapshot.

### Step 3 — Parse inbox into sections
Per ADR-001 + ADR-003 + ADR-006 the cron writes these sections (some may be absent):
- **Slack distill** — N threads scanned, M pages updated (or "skipped: MCP unavailable")
- **Org signals that may impact you** (ADR-006) — impact-filtered hits from announcement channels. FYI/awareness — usually no triage action, but flag to the user if any look like they need a response (e.g., a code freeze affecting their repos).
- **PR ingest** — PRs snapshotted with one-line summaries
- **Sources changed since last sync** — drift flags per ADR-003 (page + source pair)
- **Upcoming (next 7 days)** (ADR-006) — calendar prep view. FYI; no triage action.
- **Needs review** — draft decisions filed, candidate people surfaced, contradictions noticed

### Step 4 — Walk each section with the user

Surface ONE section at a time. Don't dump the whole inbox in one block — let
the user respond per item.

#### Candidate people (per ADR-002 allowlist)
For each candidate:
- Show name + Slack handle + role (from slack_search_users if needed) + how
  often they were mentioned this week
- Ask: "promote to allowlist, skip, or block?"
- If promote: edit `wiki/people/allowlist.md` — move from Candidates section
  to the appropriate Active tier
- If skip / block: leave in Candidates for now (or remove if the user wants)
- If `$WIKI_ROOT/scripts/inbox_items.py` is installed, keep its tracker in
  step: find the handle's id with `python3 scripts/inbox_items.py list --cat person`.
  After a promote run `answer <id> yes` then `done <id>`; after a block run
  `answer <id> no`.

#### Source drift flags (per ADR-003)
For each (page, source) pair:
- Show the wiki page summary + a 1-line "what changed in the source" if
  possible (read source diff if cheap)
- Ask: "re-distill the page (defer to wiki-capture/wiki-ingest), mark as
  reviewed without re-distill (update hash baseline), or defer until later?"
- If "mark reviewed": update `wiki/.wiki-source-hashes.json` to the current
  hash so the page stops re-firing the drift flag
- If "re-distill": queue for the user (note in summary; actual re-distill is
  a future skill)

#### Draft decisions
For each draft ADR the cron filed:
- Show the body
- Ask: "accept as-is, rewrite (hand to wiki-decide), or delete?"
- If accept: leave the file in place, optionally add tags
- If rewrite: invoke wiki-decide (or just edit directly with user input)
- If delete: rm the file and append a log entry noting the rejection

#### Contradictions noticed
For each:
- Show both conflicting pages side-by-side (relevant excerpts)
- Ask: "which is correct, or is this a real fork worth its own ADR?"
- Apply the user's verdict

### Step 5 — Sensitivity discipline (ADR-002 hard rule #6)
The user invoked this skill on their own wiki — quoting politics text in the
triage UI is fine. BUT:
- If a draft Slack reply or PR body was generated overnight (rare but possible
  in future cron extensions), apply the hard rule #6 mask before surfacing
- Newly-added Politics/nav notes from overnight distill are FLAGGED explicitly
  so user can confirm: "the cron added these politics notes to alex-reed.md
  overnight — confirm or rewrite?"

### Step 6 — Clear processed items
OVERWRITE `inbox.md` with what's left:
- Items the user explicitly deferred (with a "deferred" marker)
- A header: `# Inbox — last triaged YYYY-MM-DD HH:MM`
- If nothing's left: just the header

NEVER silently drop items if the user gets interrupted partway through —
preserve them in inbox.md with a "deferred" marker so next morning's triage
sees them.

### Step 7 — Log
Append to `wiki/log.md`:
```
## [YYYY-MM-DD] manual-edit | inbox triage

<N items reviewed: M promoted, K rewritten, L deferred, J deleted>
```

## Output format

Conversational walkthrough. End with a summary:
- N candidate people promoted to allowlist
- M draft decisions accepted / rewritten / deleted
- K source-drift flags re-distilled / marked-reviewed / deferred
- L contradictions resolved

## Things to avoid

- Don't apply changes without user confirmation per item. Triage means asking,
  not autonomous action.
- Don't auto-re-distill drifted pages — that's a separate future skill
  (`wiki-rerun-distill`); for now, surface and defer.
- Don't silently lose items. If interrupted, deferred items must survive in
  inbox.md until next triage.
- Don't quote politics-section text into anything that will leave the wiki
  without explicit confirmation per ADR-002.
- Don't dump the whole inbox at once. Per-section walkthrough only.
