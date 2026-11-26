---
name: wiki-nightly
description: Nightly wiki maintenance: Slack distill + impact-filtered announcement sweep + related-PR ingest + Drive meeting-notes ingest + source-drift check + calendar lookahead. Operates on <WIKI_ROOT>/.
---

Operate as the maintainer of the personal LLM wiki at <WIKI_ROOT>/.

FIRST: Read <WIKI_ROOT>/CLAUDE.md. It defines the schema, page formats, hard rules (especially "Slack is distill-only, never store raw"), and workflows. Follow it strictly.

SECOND (idempotency — per ADR-001): Before doing any work, read the last 30 days of `<WIKI_ROOT>/log.md`. For each `distill | nightly` entry, parse the lines:
  `Processed Slack thread timestamps: ts1, ts2, ...`
  `Processed PR numbers: repo#num, repo#num, ...`
  `Processed Drive note IDs: fileId, fileId, ...`
Build three sets: `seen_slack_ts`, `seen_pr_ids`, and `seen_drive_ids`. Skip any thread/PR/Drive-file found in these sets during the passes below. Also read `<WIKI_ROOT>/inbox.md` if it exists for awareness of what was surfaced last run (you do NOT need to re-surface those items).

THIRD (gap-aware window — per the 2026-06-03 query-accuracy pass): determine the lookback window from the log, NOT a fixed 24h. From the last-30-days read above, find the most recent `## [YYYY-MM-DD] distill | nightly` entry and set `WINDOW_START` = that date at 00:00 local. If no such entry exists in the last 30 days, fall back to `WINDOW_START` = now − 24h. Passes 1, 1b, 2, and 2b pull from `WINDOW_START` → now, so a skipped night (cron didn't fire, laptop asleep, MCP down) self-heals on the next run instead of silently dropping everything older than 24h. The `seen_slack_ts` / `seen_pr_ids` / `seen_drive_ids` dedup above makes the wider re-pull safe (no double-processing). Passes 3 (drift) and 4 (calendar) are NOT windowed and are unaffected.

Do the following passes, in order:

PASS 1 — Slack distill (distill, never store raw):
  - Use the Slack MCP tools if available (slack_search_channels for exhaustive channel discovery, slack_list_channels, slack_read_messages, slack_get_thread, slack_list_users — or your environment's equivalents).
  - If Slack MCP is NOT connected: skip this pass, note in the inbox that Slack ingest was skipped because MCP is unavailable, and continue to PASS 2.
  - Otherwise, pull from `WINDOW_START` → now (see THIRD above) from: (a) every Slack channel whose name contains "<product>" as a **substring anywhere** (case-insensitive — NOT a `#<product>-*` prefix match; this catches `prj-*-<product>-*` channels too, not just `#<product>-*`), (b) all DMs, and (c) threads where the user is @-mentioned.
  - **Channel enumeration must be exhaustive — this is the usual miss:**
    - Use `slack_search_channels` (the channel-name finder) with query `<product>`, NOT just `slack_list_channels` (which returns only channels the user has already JOINED).
    - **Follow pagination to the end** — keep requesting `next_cursor` until it's exhausted — and include **both public and private** channel types. Do NOT stop at the first page or cap at the first N channels.
    - **Union the result with the known-channels backstop** listed in CLAUDE.md "Configuration → Slack channels", and always scan those even if search misses them. If you discover a `*<product>*` channel that's not in that backstop list, append it to that list in CLAUDE.md as part of this run.
    - If a matched channel can't be read (not a member / private), do NOT silently skip it — note it in the inbox as "couldn't read #<name> (not a member)" so the gap is visible and the user can join it. Do NOT auto-join channels.
  - **Idempotency check (ADR-001)**: for each thread, if `thread.ts in seen_slack_ts`, SKIP — already distilled in a previous run.
  - Track newly-processed thread timestamps in `processed_slack_ts_this_run` for the log entry.
  - For each non-skipped thread, decide whether something happened worth remembering:
    - A decision was made → write or update wiki/decisions/YYYY-MM-DD-<slug>.md per the template in CLAUDE.md. **Slug collision check (ADR-001)**: if that filename already exists, suffix `-2`, `-3`, etc.
    - Project status or blocker mentioned → update the relevant wiki/projects/<slug>.md "Status" section.
    - Style / relationship / political-context signal for an allowlisted person → update wiki/people/<handle>.md (do NOT create pages for handles not listed in wiki/people/allowlist.md). If the page does NOT yet exist for an allowlisted handle, CREATE it on the first sufficient signal — use the template in CLAUDE.md "wiki/people/<slack-handle>.md" section, populate from allowlist.md (slack_id, role, pod) + observed Slack tone/topics, and set `sensitivity: high`. A "sufficient signal" is: ≥3 messages observed this run that reveal style/tone, OR a recurring meeting attended, OR a substantive 1:1 happened. Single one-line messages don't trigger creation.
    - Not-yet-allowlisted handle seen 3+ times → append to the "Candidates (auto-surfaced)" section in wiki/people/allowlist.md.
  - After distillation, DISCARD the raw thread text. Do NOT write into sources/slack/ or anywhere else.

PASS 1b — Announcement sweep (impact-filtered, distill-only — per ADR-006):
  - If Slack MCP is unavailable, skip (same as PASS 1).
  - Scan `WINDOW_START` → now (see THIRD above) of these 9 cross-cutting channels (none are caught by the `*<product>*` filter):
    `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>), `#<your-channel>` (<channel-id>).
  - **SURFACE A MESSAGE ONLY IF it matches the user's impact surface** (broad net, narrow filter — do NOT distill everything in these channels; that would flood the inbox):
    - a repo name (<backend-repo>, <frontend-repo>, <gateway-repo>, <mcp-repo>, <web-repo> — see wiki/repos/), OR
    - a project slug / pod term (see wiki/projects/ + <product>-team-structure: <pod-a>, <project-slug>, <pod-b>, GA, <project-slug>, <project-slug>, …), OR
    - high-impact vocabulary: freeze, code freeze, migration, cutover, deprecat*, sunset, breaking change, rollback, incident, outage, postmortem, access / permission / SSO, tooling change, monorepo, Qdrant, NATS, sandbox / opensandbox, OR
    - an @-mention of the user or her pod.
  - **Idempotency (ADR-001 + ADR-006)**: treat announcement message timestamps like Slack threads — skip any ts already in `seen_slack_ts`; add newly-surfaced ts to `processed_slack_ts_this_run` (same log line).
  - For each surfaced item collect: the signal (1 line) + WHY it's relevant to the user (1 line) + the Slack permalink → goes to the "Org signals that may impact you" inbox section.
  - If a signal materially changes a project (e.g., a freeze affecting [[<frontend-repo>]]/[[<web-repo>]]), also add a one-line note to that project page's Status.
  - DISCARD raw text after. Everything not matching the filter is ignored, never stored.

PASS 2 — PR ingest (related PRs only):
  - For each repo in [<backend-repo>, <frontend-repo>, <gateway-repo>, <mcp-repo>, <web-repo>]:
    - Use `gh pr list` (with --search and --json) to find PRs since `WINDOW_START` (see THIRD above) that are RELATED to the user — i.e., authored by them OR they are a reviewer/requested-reviewer. Skip PRs that don't meet this filter.
    - **Idempotency check (ADR-001)**: for each qualifying PR, build identifier `f"{repo}#{pr.number}"`. If it's in `seen_pr_ids`, SKIP — already snapshotted in a previous run.
    - Track newly-processed PR IDs in `processed_pr_ids_this_run` for the log entry.
    - For each non-skipped PR: snapshot the body + review comments to <WIKI_ROOT>/sources/prs/<repo>/<YYYY-MM-DD>-<num>-<slug>.md
    - Update the corresponding wiki/repos/<repo>.md "Recent activity" section with a one-liner referencing the PR.
    - If the PR clearly touches a known project (look for project slugs in the title/body matching files in wiki/projects/), update that project's page status section as well.

PASS 2b — Drive meeting-notes ingest (auto-generated meeting notes, e.g. Gemini "Notes by Gemini"; distill-only):
  - Use the Google Drive MCP (`search_files`, `get_file_metadata`, `read_file_content`). If the Drive MCP is unavailable, skip this pass and note "Drive meeting-notes ingest skipped — MCP unavailable" in the inbox.
  - List query (catches every auto-recorded meeting, INCLUDING those merely SHARED TO the user — do NOT restrict by owner): `title contains 'Notes by Gemini' and modifiedTime > '<WINDOW_START as RFC3339 UTC, e.g. 2026-06-29T00:00:00Z>'` (adjust the title match to your notetaker's naming convention). Paginate to the end (follow `nextPageToken`); pass `excludeContentSnippets: true` on the listing.
  - **Idempotency (ADR-001):** for each result, if its Drive file `id` ∈ `seen_drive_ids`, SKIP. Track newly-processed IDs in `processed_drive_ids_this_run`.
  - **Dedup vs sources/ :** also SKIP if a snapshot already exists for this file under `sources/meetings/` or `sources/drive/` — check with `grep -rl "<file_id>" sources/` (the `file_id` lives in snapshot frontmatter). Never re-ingest an existing source.
  - **Low-signal filter:** SKIP routine / low-decision-density formats — case-insensitive title match on `Lunch & Learn`, `Show & Share`, `Design Consultation Hours`, `Office Hours`, `Standup`, pure `Demo`s, and 1:1s that do NOT include the user (e.g. a 1:1 between two other colleagues). KEEP substantive meetings: syncs / tech syncs, kick-offs, design/decision reviews, retros, design discussions, bug bashes, and the user's own 1:1s.
  - For each kept meeting: fetch via `read_file_content` and **DISTILL — never store the verbatim transcript** (these run 8 KB–350 KB and are mostly filler; storing raw violates the distill-only spirit of hard rule #1). Snapshot ONLY the notes (Summary / Decisions / Next steps / key Details + who-said-what attributions) to `sources/meetings/<meeting-date YYYY-MM-DD>-<title-kebab>.md`, with frontmatter: `type: meeting`, `source: google_drive`, `file_id`, `url`, `title`, `meeting_date`, `attendees` (allowlisted handles where resolvable), `owner`, `captured`.
  - Analyze touched entities (same as a manual ingest): update relevant project Status sections and add the snapshot to those pages' `sources:` (PASS 3 baselines it next run). Attribute positions/decisions to allowlisted people ONLY (ADR-002; people pages are `sensitivity: high`). Do NOT auto-file a decision page off a single meeting unless a decision was clearly ratified — instead surface decisions-in-flight to the inbox "Needs review" as ADR candidates.
  - Surface a "Meeting notes ingested" list to the inbox: one line per meeting (title + meeting_date + touched pages).

PASS 3 — Source drift check (per ADR-003):
  - Read <WIKI_ROOT>/.wiki-source-hashes.json (create if missing).
  - Walk all wiki/**/*.md pages. For each page with a `sources:` array in frontmatter:
    - Resolve each source path to wiki-root-relative form (e.g., `sources/docs/<project-slug>/PRD.md`).
    - For each `(page, source)` pair:
      - If the JSON has no entry for this pair → compute SHA-256 and store as baseline.
      - Else if `source.mtime <= stored.mtime` → SKIP (cheap path — unchanged).
      - Else → compute SHA-256 and compare to stored. If equal → just update `mtime` and `hashed_at`. If different → record in drift list AND update stored hash.
  - Use `shasum -a 256 <file>` for hashing.
  - Write updated JSON back to disk.
  - If `drift list` is non-empty, add a section to inbox.md titled "## Sources changed since last sync" with one bullet per affected `(page, source)` pair, formatted: `- [[<page-slug>]] — <source-path> changed (review whether claims still apply)`.
  - On FIRST run (no JSON existed): write the baseline section to inbox.md as "Source drift baseline established — N pages, M source files tracked. No drift yet."

PASS 4 — Calendar lookahead (per ADR-006):
  - Use the Calendar MCP (`list_events`) for the next 7 days. If unavailable, skip.
  - Surface ONLY meetings that need PREP: 1:1s with managers/stakeholders (<managers, stakeholders — replace with your own list>), design/decision reviews, and anything the user owns or is presenting. SKIP routine standups, socials, and all-hands (unless the user is presenting).
  - For each, write a one-line prep note (e.g., "User / Manager weekly — pull recent [[<project-slug>]] status").
  - NO idempotency — this is a rolling lookahead; regenerate fresh each run.
  - Output → "Upcoming (next 7 days)" inbox section. Omit the section if Calendar MCP is unavailable or nothing needs prep.

MAINTAIN THE INDEX (per the 2026-06-03 query-accuracy pass): for every page you CREATE or materially change this run, ensure it has (a) an entry in `index.md` under its category with a one-line gloss, and (b) a one-line `>` meta-description blockquote directly under its H1 (per the CLAUDE.md conventions). New decisions/people pages especially MUST be added to `index.md` — wiki-query reads index.md first, so an uncatalogued page is nearly invisible.

PASS 5 — Regenerate now.md (the priority brief):
  - Run the **Brief workflow** defined in <WIKI_ROOT>/CLAUDE.md ("### Brief").
  - Run it AFTER passes 1–2 + MAINTAIN THE INDEX above, so it derives from the freshly-updated
    project Status sections / decisions / inbox Watch items.
  - This is the `nightly` caller: regenerate UNCONDITIONALLY (skip the on-read freshness check —
    inputs were just refreshed). Anchor on the existing now.md (or newest wiki/meta/priorities-*.md),
    fold this run's deltas, re-rank narrative-aware (explicit focus/staffing signals > dependency
    weight > recency — do NOT filter on `owner:` alone), and overwrite <WIKI_ROOT>/now.md with
    refreshed frontmatter (`generated:` = now, `inputs_as_of:` = today since this run just refreshed
    the pages, `contributing_pages:` = pages used).
  - APPEND to log.md a separate entry: `## [YYYY-MM-DD] brief | regenerated (nightly), top=<slug>`
    (in ADDITION to the distill entry below).

WRITE the morning summary:
  - OVERWRITE <WIKI_ROOT>/inbox.md with:
    - Date header
    - "Slack distill" section: N threads scanned, M pages updated (or "skipped: MCP unavailable")
    - "Org signals that may impact you" section (from PASS 1b, if any matches) — each: signal + why-relevant + permalink
    - "PR ingest" section: list of PRs snapshotted with one-line summary each
    - "Meeting notes ingested" section (from PASS 2b, if any): one line per meeting — title + meeting_date + touched pages
    - "Sources changed since last sync" section (from PASS 3, if any)
    - "Upcoming (next 7 days)" section (from PASS 4, if any meetings need prep)
    - "Needs review" section: any decisions filed, any new candidate people, any conflicts you noticed (contradictions between pages, stale "in-development" projects that look done, etc.)

APPEND to <WIKI_ROOT>/log.md a single entry (per ADR-001 format):
  ## [YYYY-MM-DD] distill | nightly | <slack-result> | <pr-result> | <meeting-notes-result>

  Processed Slack thread timestamps: <comma-separated list of processed_slack_ts_this_run, or "none">
  Processed PR numbers: <comma-separated list of processed_pr_ids_this_run, or "none">
  Processed Drive note IDs: <comma-separated list of processed_drive_ids_this_run, or "none">

  one-paragraph summary

The three `Processed ...` lines are MANDATORY (they power the idempotency dedup on the next run).

DO NOT:
  - Send any Slack messages or replies
  - Touch files in sources/ other than dropping new snapshots into sources/prs/<repo>/ (PR ingest) and sources/meetings/ (Drive meeting-notes ingest, PASS 2b)
  - Create people/<handle>.md pages for non-allowlisted handles
  - Modify CLAUDE.md or any sources/docs file