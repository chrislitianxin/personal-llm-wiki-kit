# ARCHITECTURE — personal-llm-wiki-kit

Design notes for the pieces that aren't obvious from reading the SKILL.md
files. Read this before you fork the system or change the schema.

## The core idea (Karpathy's pattern)

A personal LLM wiki is a **synthesis layer** over raw sources (PRDs, TDDs,
design docs, Slack threads, PRs). You never edit it directly; an LLM
maintains it for you, citing back to the sources. Sources are immutable;
synthesis is mutable. Queries hit the synthesis first, drill to sources only
when needed.

Three hard guarantees the schema enforces (see `CLAUDE.md.tmpl` § Hard rules):

1. **Slack is distill-only.** Never store raw thread text. Extract learnings
   into people/projects/decisions pages, discard the raw. Privacy +
   signal-to-noise.
2. **Sources are immutable.** Read freely; never write into `sources/`.
3. **Every claim has a link.** Body text references either a source file or
   another wiki page via `[[wikilink]]`. No floating facts.

These are the discipline that keeps the wiki from rotting into LLM-generated
slop.

## Page taxonomy

Five canonical page types — each has a frontmatter template in `CLAUDE.md.tmpl`:

- **`wiki/projects/<slug>.md`** — one per active or past project
- **`wiki/repos/<repo-name>.md`** — one per repo
- **`wiki/concepts/<slug>.md`** — cross-project ideas (architecture, patterns,
  protocols)
- **`wiki/people/<slack-handle>.md`** — rich profiles for ~20 regular
  collaborators, **gated by an allowlist** (hard rule #5)
- **`wiki/decisions/<YYYY-MM-DD>-[NNN-]<slug>.md`** — dated ADRs (optionally numbered) synthesized from
  threads/PRs/docs

The page link graph (Obsidian `[[wikilink]]` style) is what `wiki-bootstrap`'s
BFS traversal uses to expand the wiki from a seed set.

## Idempotency model (log-tail, plus two state files)

The cron and skills are idempotent. `log.md` is the record of what has
been done. Each nightly entry carries the ids it processed:

```
## [YYYY-MM-DD] distill | nightly | ...
Processed Slack thread timestamps: ts1, ts2, ...
Processed PR numbers: repo#num, repo#num, ...
Processed Drive note IDs: fileId, fileId, ...
```

ADR-001 in the reference wiki captures the log-tail design. Two files under
`state/` sit beside the log:

| file | written by | authoritative? | if deleted |
|---|---|---|---|
| `state/processed.json` | `scripts/processed_state.py migrate`, at the start of each nightly | no in Phase A: rebuilt from the log every run | the next run rebuilds it; nothing is lost |
| `state/inbox-items.json` | `scripts/inbox_items.py` | yes: the only record of inbox item ids and ages | items lose their ids and ages; the nightly falls back to plain "Needs review" bullets |

`processed_state.py seen` writes the seen-id files the passes skip against.

Decision (2026-11): add a derived state file. The log-only version had each
run re-read 90 days of log text (more as `Processed …` lines were added per source) to rebuild the sets, and a free-text parse
of annotated id lists. The earlier `processed.json` (below) failed because
the run wrote it separately from the log and a crash left the two out of
step. Here the run never writes the file directly: it is rebuilt from the log
every time, so a crash cannot leave it ahead of or behind the log. A later, optional cutover (described in
`docs/upgrades/cost.md`, "Phase B") makes the state file the only record and
strips the id lists from the log; that brings back the old failure mode and
needs the state file under version control.

`state/inbox-items.json` exists so inbox items (candidate people, ADR candidates, conflicts, asks) keep a stable
id and age across runs. The log cannot carry that: the nightly rewrites the
inbox each run, and items it does not restate are lost. The file is
optional. Without it the nightly writes "Needs review" as plain bullets.
Dedup of Slack threads, PRs and Drive notes still comes from the log, through
`processed.json`.

## Sensitivity model (hard rule #6, ADR-002)

People pages have a `sensitivity:` frontmatter field (`high | medium | low`).
Default for `wiki/people/*.md` is `high`. When `/wiki-query` answers a
question, it gates politics/relationship text per the user's intent:

- If the query *explicitly names the person*: include politics/relationship text.
- If the query is generic ("what's happening in <pod>"): summarize at higher
  abstraction, cite the page, don't quote politics text.

**Never** quote politics-section text into a shared artifact (PR description,
Slack draft, external doc) without explicit user confirmation.

This is the thing that makes the wiki safe to use as a working tool — the
LLM has the context, but it doesn't leak it.

## Source-drift detection (ADR-003)

`.wiki-source-hashes.json` keys `page | source` → sha256 + mtime + last-hashed-at.
The cron's drift check fires when a source file's hash changes but the
referencing wiki page wasn't touched. Surfaces via `/wiki-inbox` as
"sources changed — re-distill the page, mark reviewed, or defer?"

Why this matters: docs evolve. Without drift detection, the wiki silently
goes stale.

## Impact-filtered announcement sweep (ADR-006)

The cron scans announcement channels (engineering-change-monitoring,
platform-announcements, etc.) but **only surfaces items matching the user's
repos/projects/pod + high-impact vocabulary**. The Configuration block in
`CLAUDE.md` defines the filter dictionary. Without this gate, the inbox
becomes noise.

## Drive meeting-notes ingest (nightly PASS 2b, distill-only)

The cron pulls auto-generated meeting notes from Google Drive (e.g. "Notes by
Gemini" docs) and **distills** them — never storing the verbatim transcript
(they run 8 KB–350 KB and are mostly filler; storing raw would violate hard
rule #1). Only the notes (Summary / Decisions / Next steps + who-said-what) are
snapshotted to `sources/meetings/`, then analyzed like any manual ingest. Two
guards keep it idempotent: the `seen_drive_ids` set (from the log tail) and a
`grep -rl "<file_id>" sources/` existence check. A low-signal title filter skips
routine formats (standups, office hours, socials, other people's 1:1s). Decisions
surfaced by a single meeting go to the inbox as ADR *candidates* — the cron does
not auto-file decision pages.

## Exhaustive Slack channel enumeration (nightly PASS 1)

The usual failure mode of the Slack pass is *missing channels*: `slack_list_channels`
only returns channels you've already joined, and search results paginate. The
cron therefore enumerates via `slack_search_channels` (substring match on the
product keyword, following `next_cursor` to the end, public + private), unions
the result with a **known-channels backstop** pinned in `wiki/meta/slack-channels.md`,
and surfaces any channel it *couldn't* read rather than silently dropping it. The
backstop exists because a partial scan otherwise drops private channels and the
freshly-created ones a nightly most often misses. The list lives outside `CLAUDE.md`
because the nightly appends to it and is forbidden to modify `CLAUDE.md`. Per-project
channels the user is a member of (an optional naming pattern in the same file) are
scanned in full every run.

## Status vs history (schema v2)

A project page's `## Status` that collects dated bullets every night grows without
bound, and readers stop finding the current state. Schema v2 splits it: dated entries
go to `wiki/projects/<slug>.history.md` (newest first, append-only), and Status is
rewritten as current state in under ~1,500 characters. The parent page opts in with
`history: <slug>.history` in its frontmatter; pages without it keep the v1 behaviour.
`lint.py` checks the history file exists and that a split Status stays under 3,000
characters. Repo pages split "Recent activity" the same way.

## Run health (nightly)

The nightly has three ways to lose work silently, and guards for each:
- **A skipped night or pass.** Each windowed pass (Slack, PRs, Drive) starts at the last
  run that completed it, read from 90 days of `log.md`, not at now − 24h. A run that
  skips a pass (MCP down, out of time, crash) lists it in a
  `PARTIAL: skipped …` header, so that pass's window does not move. A pass the user
  has not set up (listed under "Nightly passes off", or with placeholder config) is
  off: never `PARTIAL`, not counted in run health. A pass with no
  completed run in 90 days uses a 30-day floor, and the inbox says coverage before it
  is unverified.
- **A crashed run.** The log entry is written even on a partial run. The inbox reports
  expected, complete, partial and missing runs, and treats a run whose `lastRunAt`
  advanced without a log entry as a crash, not a missed dispatch. A meeting snapshot
  written just before a crash is picked up by the next run, which finishes the
  analysis from the snapshot.
- **A wide catch-up window.** Every cap and deferral is declared in the inbox, so a
  truncated run does not read as full coverage.

`Processed …` lines start each field with the bare id, and readers parse only the
leading token, so annotations added by a past run cannot break deduplication.

## People allowlist (hard rule #5)

`wiki/people/allowlist.md` is the source of truth for who gets a page. The
LLM **must not** auto-create `wiki/people/<handle>.md` for handles not on
this list, even if they appear in Slack passes 10 times. New names
mentioned 3+ times get auto-appended to a Candidates section; promotion to
Active is a manual decision: `/wiki-inbox` triage, or a one-word "yes" to the
inbox item tracker (`scripts/inbox_items.py`) that the nightly then applies.
No rule promotes anyone on its own.

Why: privacy + signal control. You decide who's worth tracking, not the LLM.

## Cron-mode permission hazard

The wiki-nightly cron is a Claude Code scheduled task. The `permissionMode`
field in the task config is the only thing that prevents the cron from
silently hanging:

- `null` (default if you create via MCP): cron blocks on the first
  unapproved tool call. `lastRunAt` updates but no work happens. Silent fail.
- `"acceptEdits"`: auto-approves Write/Edit; other tools still prompt.
  Works for the slack-update task but not the broader nightly.
- `"bypassPermissions"`: works. **This is what the nightly needs.**

The MCP `create_scheduled_task` / `update_scheduled_task` tools don't expose
`permissionMode` as a parameter — you set it via the desktop UI, or edit the
JSON directly at
`~/Library/Application Support/Claude/claude-code-sessions/<id>/scheduled-tasks.json`.

## What doesn't scale

A few sharp edges worth knowing before you grow the wiki past ~50 pages:

- **Slack distill is single-threaded per nightly.** A wide channel scope
  (every channel matching your product name + DMs + mentions) is fine for one
  user; a team-wide multi-user wiki would need a different shape.
- **The eval set (`wiki/eval/questions.jsonl`)** is hand-curated. Adding
  ~10 questions covers the most common query shapes. Changes to the kit's
  own skills are measured on the fixture eval in `evals/` instead, which
  scores without an LLM grader so a change can be kept or dropped on numbers.
- **Sensitivity gating is honor-system.** The schema says "don't quote
  politics text"; the LLM mostly obeys. If you need cryptographic guarantees,
  this isn't the system.
- **The bootstrap is BFS** (fan out over the link graph). On a very large
  corpus, it can run dozens of subagents — costly in token spend. Cap with
  `budget` if needed.

## Where the design came from

The hard rules and idempotency model crystallized during ~10 days of
real-world use in the reference wiki (a real personal work wiki, May-June 2026).
A few specific incidents shaped specific decisions:

- **Hard rule #1 (Slack distill-only)** — written after the first nightly
  pass started snapshotting raw threads and the corpus exploded.
- **Hard rule #5 (allowlist)** — written after the LLM auto-created pages
  for bot accounts and recruiters who showed up in Slack.
- **Hard rule #6 (sensitivity gating)** — written after a draft Slack reply
  accidentally surfaced peer-DM politics framing into a public-channel
  reply suggestion.
- **Idempotency model (log-tail)** — replaced an earlier `processed.json`
  state file that went out of sync after a crash mid-run. The 2026-11
  `state/processed.json` is rebuilt from the log each run, so the log stays
  the record.
- **`permissionMode: "bypassPermissions"`** — debugged after the cron
  silently no-op'd for 5 days; root-caused to a null permissionMode default.

If you change any of these, log the change as a `manual-edit` entry and a
new ADR in `wiki/decisions/`. The system survives because the rules are
honored, not because they're enforced.
