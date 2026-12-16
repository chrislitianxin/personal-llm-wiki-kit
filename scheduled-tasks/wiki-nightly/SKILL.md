---
name: wiki-nightly
description: Nightly wiki maintenance: Slack distill + impact-filtered announcement sweep + related-PR ingest + Drive meeting-notes ingest + source-drift check + calendar lookahead. Operates on <WIKI_ROOT>/.
---

Operate as the maintainer of the personal LLM wiki at <WIKI_ROOT>/.

FIRST: Read <WIKI_ROOT>/CLAUDE.md. It defines the schema, page formats, hard rules (especially "Slack is distill-only, never store raw") and workflows. Follow it strictly. Its **Configuration** block gives this task the user, the team structure, the announcement channels, the repos in scope, and the people whose meetings need calendar prep. Also read `<WIKI_ROOT>/wiki/meta/slack-channels.md`. It holds the product keyword(s) for channel discovery (written `<product>` below), the per-project channel pattern, the known-channels backstop and the exclusions. If that file is missing, run PASS 1 on DMs and @-mentions only, and say in the inbox that no channel config exists.

STATUS vs HISTORY (schema v2): every pass that updates a project or repo page follows this rule. If the page's frontmatter has `history: <slug>.history`, add the dated entry at the top of `wiki/projects/<slug>.history.md` (or `wiki/repos/`), under `## Entries`, in the bullet style of the entries already there, and bump that file's `updated:`. Entries are append-only (see CLAUDE.md). Before adding one, look at the entries for the same date. If one already cites the same source (PR, thread permalink or Drive file id), do not add another; an earlier run already recorded it. If the source carries something new, add a new entry that says so. Then rewrite the page's Status (or the repo's "Recent activity") as current state only: one short block, under ~1,500 characters, ending with the `[[<slug>.history]]` pointer. Never append dated bullets to Status on those pages. Pages without `history:` keep the old behaviour.

SECOND (idempotency — per ADR-001):

**Dedup state file.** Build the seen sets with the script, not by reading the log:
  `python3 <WIKI_ROOT>/scripts/processed_state.py migrate`
  `python3 <WIKI_ROOT>/scripts/processed_state.py seen --days 90 --nightly-only --out-dir <your scratchpad>`
`migrate` rebuilds `state/processed.json` from every `Processed ...` line in log.md and log-archive/ (a missing log-archive/ is fine), so an id removed from the log also leaves the seen sets. `seen` writes `seen_slack.txt`, `seen_prs.txt` and `seen_drive.txt`, one id per line. Those files ARE `seen_slack_ts`, `seen_pr_ids` and `seen_drive_ids` for the rest of this prompt. When you run a pass yourself, load the file into a set first, without reading it into context. When a collector runs it, pass the file path, not the ids. THIRD needs only the entry headers, which carry the `PARTIAL: skipped …` markers: get the last 90 days of them, oldest first, with `python3 <WIKI_ROOT>/scripts/processed_state.py headers --days 90`, not a read of the log body. It reads log.md and log-archive/ when that folder exists; a wiki without log-archive/ is normal, not a failure. If either command fails, fall back to the manual parse below and name the failure in the inbox.

Manual fallback: read the last **90 days** of `<WIKI_ROOT>/log.md`. Read 90 days, not 30, so a long gap does not fall off the end of the read (see THIRD). For each `distill | nightly` entry, parse these lines:
  `Processed Slack thread timestamps: ts1, ts2, ...`
  `Processed PR numbers: repo#num, owner/repo#num, ...`
  `Processed Drive note IDs: fileId, fileId, ...`
Build three sets: `seen_slack_ts`, `seen_pr_ids` and `seen_drive_ids`. Skip any thread, PR or Drive file found in these sets during the passes below. Also read `<WIKI_ROOT>/inbox.md` if it exists, to know what the last run surfaced. You do NOT need to re-surface those items.

**Parse defensively.** Past entries may annotate their IDs with trailing prose (`<repo>#123 (SNAPSHOTTED`, `<drive-id> (<meeting title>, INGESTED). Skipped low-signal: ...`). For each comma-separated field, take the **leading token only** and discard the rest:
  - PRs: `^([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)?)#(\d+)` (matches `repo#123` and `owner/repo#123`)
  - Slack ts: `^\d{10}\.\d+`
  - Drive ids: `^[A-Za-z0-9_\-]{20,}`
Do not assume a field is a bare id.

THIRD (gap-aware window, one per pass): the windowed passes are 1 and 1b (Slack), 2 (PRs) and 2b (Drive). Each gets its own `WINDOW_START`: 00:00 local on the date of the most recent `distill | nightly` entry among the 90-day headers (SECOND) in which **that pass completed**. A pass completed in an entry unless the entry's header lists it as skipped (`PARTIAL: skipped 1,1b (Slack MCP unavailable)`, see APPEND below). Read an older `PARTIAL` header that names no passes as "all windowed passes skipped". This way a run that skipped a pass (cron didn't fire, laptop asleep, MCP down, out of time, crash) does not move that pass's window, and the next run re-pulls from the pass's last completed date. The `seen_*` sets make the wider re-pull safe. PASS 2c (sessions) is windowed too, but keeps its own window in its `capture |` log entry, which is written only when the pass completes. Passes 3 (drift) and 4 (calendar) are not windowed.

**Off is not skipped.** A pass the user has not set up is **off**, not skipped. Off passes are not marked `PARTIAL`, do not count in run health, and need no window. A pass is off when:
  - it is listed under CLAUDE.md "Configuration → Nightly passes off" (e.g. `2b` for a user without a Drive notetaker), or
  - its config is empty or still holds `<placeholders>`: the announcement list for 1b, "Repos in scope" for 2. For PASS 1, a placeholder product keyword turns off only the channel scan; DMs and @-mentions still run, so PASS 1 completes.
A pass that is not off but cannot run (MCP not connected, `gh` not authenticated, out of time, crash) is **skipped** and marks the entry `PARTIAL`. When an off pass is turned on, it has no completed entry, so its first run uses the 30-day floor below. List off passes in one inbox line ("Off: 2b (Configuration)"), not as warnings.

**No 24h fallback.** If no entry in the 90-day headers completed a pass (no nightly at all, or every entry skipped it), set that pass's `WINDOW_START` to now − 30 days, cap the pass at that, and say at the top of the inbox which passes run on this **30-day floor** (PASS 2c applies the same floor to its own window) and that coverage before it is unverified. A longer outage needs a wider window, never a narrower one. On the very first run of a new wiki, say that instead.

**Report run health in the inbox.** A run that fired but did nothing is invisible otherwise. With the default weekday-only schedule (`0 4 * * 1-5`):
  - Off passes (see above) are not counted.
  - Weekends are skipped by design. A Monday run legitimately spans Fri 00:00 → Mon. Do NOT report Sat/Sun as missed nights.
  - Compute the **expected run dates** between the oldest `WINDOW_START` and now from the task's cron. Compare them with the `distill | nightly` entries present, and report `N expected runs, M complete, P partial, K missing (dates)`.
  - A run that **fired but produced no log entry** (the task's `lastRunAt` advanced and no entry appeared) is a crash or a timeout, not a missed dispatch. Say which, if you can tell them apart. Never assert "the cron did not fire" without checking. If the scheduled-tasks MCP is available, `list_scheduled_tasks` gives `lastRunAt`, `nextRunAt` and `enabled` for `wiki-nightly`. Use it rather than inferring.

**Always write the log entry (checkpoint rule).** The `Processed …` lines keep the next run from redoing work, so every run appends its entry, including a run that is cut short. If any windowed pass that is not off was skipped or not finished, the header carries `PARTIAL: skipped <pass numbers> (<reason>)`. A crashed run that logs nothing makes the next run redo work and look like a dispatch failure. If you are running low on context or time, stop collecting and go straight to writing the log and the inbox. Never exit without an entry.

**Gap-run discipline (window > 2 days).** A wide window is denser than a nightly one (a 7-day catch-up can meet the PR filter 90 times), so cost-control the passes and say so:
  - Do user-authored PRs and the user's own meetings first, then the rest.
  - **Declare every cap and deferral in the inbox** ("N met the filter, M snapshotted, K one-lined"; "deferred, not ingested: <file>, <reason>"). Silent truncation reads as full coverage.
  - Prefer breadth of detection over depth of snapshotting. One-line 80 PRs and name the 6 that mattered, rather than snapshot 20 and never reach the last three days.
  - A pass you cut short counts as skipped in the header, so its window does not move.

INBOX ITEMS (stable ids and ages: `<WIKI_ROOT>/scripts/inbox_items.py`, state in `<WIKI_ROOT>/state/inbox-items.json`). Run the commands from `<WIKI_ROOT>`. A command that fails prints `{"error": ...}` and exits 1. If one fails, note `inbox_items.py failed: <error>` in the inbox and fall back for this run: list decisions filed, candidate people, ADR candidates and conflicts under "Needs review" as plain bullets. Never stop the run for it.
  - Optional (only with the morning-debrief hook-in, see the kit's `docs/upgrades/inbox.md`): `python3 scripts/inbox_items.py open-posts` lists every recent debrief post that still has open answers (`[{date, channel, ts, ids}]`, or `[]`). Read each post's thread and pipe them all in one call into `python3 scripts/inbox_items.py parse-replies` as `{"owner": "<your Slack user id>", "posts": [{"post_ts": "<the post's ts>", "ids": [<ids exactly as open-posts printed them>], "replies": [{"user", "ts", "text"}, ...]}, ...]}`. The parser drops each post itself and any message not from the owner after it. For each entry in `answers`, in the order printed, run `python3 scripts/inbox_items.py answer <id> <verdict> --ts <its post_ts>`; a later "no" or "later" replaces a "yes" not yet applied. Record nothing else from the reply text.
  - `python3 scripts/inbox_items.py list` shows the open items. Reuse an item's `key` when you see the same person, decision, conflict or ask again.

Do the following passes, in order:

PASS 1 — Slack distill (distill, never store raw):
  - Use the Slack MCP tools if available (slack_search_channels for channel discovery, slack_list_channels, slack_read_messages, slack_get_thread, slack_list_users, or your environment's equivalents).
  - If the Slack MCP is NOT connected, skip this pass and PASS 1b, mark both skipped in the log header, note in the inbox that Slack ingest was skipped because the MCP is unavailable, and continue to PASS 2.
  - If the product keyword in `slack-channels.md` is still `<product>` or another `<placeholder>`, the channel scan is off. DMs and @-mentions still run, and PASS 1 counts as completed. Add it to the inbox "Off" line.
  - Otherwise, pull from `WINDOW_START` → now (see THIRD) from: (a) every Slack channel whose name contains "<product>" as a **substring anywhere** (case-insensitive, not a `#<product>-*` prefix match, so `prj-*-<product>-*` channels count too), (b) all DMs, and (c) threads where the user is @-mentioned.
  - **Per-project channels the user is a member of are never long tail.** If `slack-channels.md` names a per-project channel pattern (e.g. `#<product>-prj-*`), scan every matching channel the user is a **member** of in full over the whole window. Enumerate them by membership rather than from the backstop list, and never file them under "the long tail was empty". If one can't be read, report it as a visible gap. Scope cuts and "you are blocking us" messages tend to land only in these channels.
  - **Enumerate channels exhaustively.** Missing channels is the most common failure of this pass.
    - Use `slack_search_channels` with query `<product>`, NOT only `slack_list_channels`, which returns only channels the user has already joined.
    - **Follow pagination to the end** by requesting `next_cursor` until it is exhausted, and include **both public and private** channels. Do NOT stop at the first page or cap at the first N channels.
    - **Union the result with the known-channels backstop** in `wiki/meta/slack-channels.md`, and always scan those even if search misses them. If you find a `*<product>*` channel that is not in the backstop list, append it there with its channel ID. Never write channel lists into CLAUDE.md.
    - If a matched channel can't be read (not a member, private), do NOT skip it silently. Note it in the inbox as "couldn't read #<name> (not a member)" so the user can join it. Do NOT auto-join channels.
  - **Idempotency (ADR-001):** if `thread.ts` is in `seen_slack_ts`, SKIP the thread. A previous run already distilled it.
  - Track newly processed thread timestamps in `processed_slack_ts_this_run` for the log entry.
  - For each remaining thread, decide whether something happened worth remembering:
    - A decision was made → write or update wiki/decisions/YYYY-MM-DD-<slug>.md per the template in CLAUDE.md. **Slug collision check (ADR-001):** if that filename already exists, suffix `-2`, `-3`, etc.
    - Project status or a blocker was mentioned → update the relevant wiki/projects/<slug>.md "Status" section (see STATUS vs HISTORY).
    - A style, relationship or political-context signal for an allowlisted person → update wiki/people/<handle>.md. Do NOT create pages for handles that are not in wiki/people/allowlist.md. If an allowlisted handle has no page yet, CREATE it on the first sufficient signal: use the CLAUDE.md template for "wiki/people/<slack-handle>.md", fill it from allowlist.md (slack_id, role, pod) and the observed Slack tone and topics, and set `sensitivity: high`. A sufficient signal is ≥3 messages this run that show style or tone, a recurring meeting attended, or a substantive 1:1. Single one-line messages don't trigger creation.
    - A handle not yet allowlisted, seen 3+ times → upsert it as a `person` item (see WRITE the morning summary). If upsert returns `suppressed`, the owner said no: do not list it anywhere. Append it to the "Candidates (auto-surfaced)" section in wiki/people/allowlist.md only when upsert returns `new` or `reopened`; repeat sightings are counted by the script.
  - After distilling, DISCARD the raw thread text. Do NOT write into sources/slack/ or anywhere else.

PASS 1b — Announcement sweep (impact-filtered, distill-only, per ADR-006):
  - If the Slack MCP is unavailable, skip (see PASS 1).
  - Scan `WINDOW_START` → now (see THIRD) of the cross-cutting channels listed under CLAUDE.md "Configuration → Announcement sweep". The `*<product>*` filter does not catch these. If the list is empty or still holds `<placeholders>`, this pass is off (see THIRD).
  - **Surface a message ONLY IF it matches the user's impact area.** Cast a broad net and filter narrowly. Distilling everything in these channels would flood the inbox. A message matches when it has:
    - a repo name from CLAUDE.md "Configuration → Repos in scope" (see wiki/repos/), OR
    - a project slug or team term (see wiki/projects/ and the team structure in CLAUDE.md "Configuration"), OR
    - high-impact vocabulary: freeze, code freeze, migration, cutover, deprecat*, sunset, breaking change, rollback, incident, outage, postmortem, access / permission / SSO, tooling change, monorepo, CI, build system, dependency upgrade, infrastructure change, OR
    - an @-mention of the user or their team.
  - **Idempotency (ADR-001 + ADR-006):** treat announcement timestamps like Slack threads. Skip any ts already in `seen_slack_ts`, and add newly surfaced ts to `processed_slack_ts_this_run` (same log line).
  - For each surfaced item, collect the signal (1 line), why it matters to the user (1 line) and the Slack permalink, for the "Org signals that may impact you" inbox section.
  - If a signal changes a project (e.g. a freeze on one of the user's repos), also add a one-line note to that project page's Status.
  - DISCARD the raw text afterwards. Anything that does not match the filter is ignored and never stored.

PASS 2 — PR ingest (related PRs only):
  - If "Configuration → Repos in scope" is empty or still holds `<placeholders>`, this pass is off (see THIRD). If the `gh` CLI is not authenticated, skip this pass, mark it skipped, and say so in the inbox.
  - For each repo in CLAUDE.md "Configuration → Repos in scope", in the listed order:
    - Use `gh pr list` (with --search and --json) to find PRs since `WINDOW_START` (see THIRD) that relate to the user: authored by them, or with them as a reviewer or requested reviewer. Skip PRs that don't meet this filter.
    - **Idempotency (ADR-001):** for each qualifying PR, build the id `f"{repo}#{pr.number}"`, using the repo exactly as written in "Repos in scope" (`repo` or `owner/repo`). If it is in `seen_pr_ids`, SKIP it.
    - Track newly processed PR ids in `processed_pr_ids_this_run` for the log entry.
    - For each remaining PR, first look for an existing snapshot of it: `ls sources/prs/<repo>/*-<num>-*.md`. If one exists, an earlier run wrote it and stopped before logging. Do not write another or overwrite it; use the existing snapshot for the updates below. Otherwise write a new snapshot of the body and review comments to <WIKI_ROOT>/sources/prs/<repo>/<YYYY-MM-DD>-<num>-<slug>.md.
    - Update wiki/repos/<repo>.md "Recent activity" with a one-liner referencing the PR (see STATUS vs HISTORY).
    - If the PR touches a known project (project slugs from wiki/projects/ in the title or body), update that project's Status as well.

PASS 2b — Drive meeting-notes ingest (auto-generated meeting notes, e.g. "Notes by Gemini"; distill-only):
  - Use the Google Drive MCP (`search_files`, `get_file_metadata`, `read_file_content`). If `2b` is in "Nightly passes off", this pass is off. Otherwise, if the MCP is unavailable, skip this pass, mark it skipped, and note "Drive meeting-notes ingest skipped: MCP unavailable" in the inbox.
  - List query: `title contains 'Notes by Gemini' and modifiedTime > '<WINDOW_START as RFC3339 UTC, e.g. 2026-06-29T00:00:00Z>'`. Adjust the title match to your notetaker's naming. Do NOT restrict by owner, so meetings merely shared with the user are included. Follow `nextPageToken` to the end, and pass `excludeContentSnippets: true` on the listing.
  - **Idempotency (ADR-001):** if a result's Drive file `id` is in `seen_drive_ids`, SKIP it. Track newly processed ids in `processed_drive_ids_this_run`.
  - **Existing snapshot, not logged:** check `grep -rl "<file_id>" sources/` (the `file_id` is in snapshot frontmatter). If a snapshot exists under `sources/meetings/` or `sources/drive/` but the id is NOT in `seen_drive_ids`, an earlier run wrote it and stopped before its analysis was logged. Do not fetch the file again. Run the analysis step below from the existing snapshot, then add the id to `processed_drive_ids_this_run`. Never write a second snapshot for the same file.
  - **Low-signal filter:** SKIP routine formats with few decisions. Match titles case-insensitively on `Lunch & Learn`, `Show & Share`, `Design Consultation Hours`, `Office Hours`, `Standup` and pure `Demo`s, and skip 1:1s that do NOT include the user (e.g. a 1:1 between two other colleagues). KEEP syncs and tech syncs, kick-offs, design and decision reviews, retros, design discussions, bug bashes, and the user's own 1:1s. Record skipped ids on a `Skipped Drive IDs:` line (see APPEND).
  - For each kept meeting, fetch it with `read_file_content` and **DISTILL it. Never store the verbatim transcript.** Transcripts run 8–350 KB and are mostly filler, and storing them breaks hard rule #1. Snapshot ONLY the notes (Summary, Decisions, Next steps, key Details and who-said-what attributions) to `sources/meetings/<meeting-date YYYY-MM-DD>-<title-kebab>.md`, with frontmatter `type: meeting`, `source: google_drive`, `file_id`, `url`, `title`, `meeting_date`, `attendees` (allowlisted handles where resolvable), `owner` and `captured`.
  - Analysis (same as a manual ingest): update the relevant project Status sections (see STATUS vs HISTORY) and add the snapshot to those pages' `sources:`. PASS 3 baselines it on the next run. Attribute positions and decisions to allowlisted people ONLY (ADR-002; people pages are `sensitivity: high`). Do NOT file a decision page from a single meeting unless the meeting notes record the decision as made. Record decisions in flight as `adr` items through `inbox_items.py upsert` instead (see WRITE the morning summary), so they appear in "Needs review" with an id.
  - Add a "Meeting notes ingested" list to the inbox: one line per meeting (title, meeting_date, touched pages).

PASS 2c — Session capture (Claude Code sessions → artifact locators, digest-only). This pass is **off** (see "Off is not skipped") when <WIKI_ROOT>/scripts/capture_sessions.py or ~/.claude/skills/wiki-capture/SKILL.md does not exist, or "Nightly passes off" lists `2c`.
  - Follow ~/.claude/skills/wiki-capture/SKILL.md steps 1–7. Its window comes from its own `capture |` log entry, not from `WINDOW_START`. With no `capture |` entry in the 90-day read, the window starts at now − 30 days: name 2c in the inbox's 30-day-floor note (see "No 24h fallback").
  - Caps: digest at 60,000 characters (`--budget-chars 60000`, about 15K tokens), at most 25 bullets per run. Keep both on a gap run. Sessions past a cap are not lost: the logged window ends where the cap cut, and the next run starts there.
  - Read digests only, never a raw transcript. Never write people content or a decision page from a session.
  - If `capture_sessions.py` exits non-zero (2 = no transcripts folder, 3 = no people allowlist) or runs past 5 minutes, or the run is cut short before step 7, the pass is **skipped**: mark `2c` in the distill entry's `PARTIAL` header, note it in the inbox, write no `capture |` entry (so its window does not move), and continue.
  - Its report becomes the inbox section "Captured from sessions".

PASS 3 — Source drift check (per ADR-003):
  - Read <WIKI_ROOT>/.wiki-source-hashes.json (create it if missing).
  - **`sources:` entries may be page-relative.** An entry like `../../sources/docs/<project-slug>/PRD.md` in `wiki/projects/<slug>.md` is relative to the page, not the wiki root. Resolve it with `normpath(join(dirname(page), entry))` when it starts with `..`, and use it as-is when it starts with `sources/`. A checker that only tests `entry.startswith('sources/')` matches nothing on a page-relative wiki and reports a false `0 drift`. Check that the resolver found a non-zero number of pairs before trusting a clean result.
  - Keep the file's existing JSON shape when you write it back. Do not "normalize" a schema you did not create.
  - Walk all wiki/**/*.md pages and the root-level `*.md`. For each page with a `sources:` array in frontmatter:
    - Resolve each source path to wiki-root-relative form (e.g. `sources/docs/<project-slug>/PRD.md`).
    - For each `(page, source)` pair:
      - If the JSON has no entry for the pair, compute SHA-256 and store it as the baseline.
      - Else if `source.mtime <= stored.mtime`, SKIP (unchanged).
      - Else compute SHA-256 and compare it with the stored hash. If equal, update only `mtime` and `hashed_at`. If different, add the pair to the drift list AND update the stored hash.
  - Hash with `shasum -a 256 <file>`.
  - Write the updated JSON back to disk.
  - If the drift list is not empty, add an inbox section "## Sources changed since last sync" with one bullet per `(page, source)` pair: `- [[<page-slug>]]: <source-path> changed (review whether claims still apply)`.
  - On the FIRST run (no JSON existed), add "Source drift baseline established: N pages, M source files tracked. No drift yet." to the inbox.

PASS 4 — Calendar lookahead (per ADR-006):
  - Use the Calendar MCP (`list_events`) for the next 7 days. If it is unavailable, skip this pass.
  - Surface ONLY meetings that need PREP: 1:1s with the manager, the skip-level and the people listed under CLAUDE.md "Configuration → Calendar prep people"; design and decision reviews; and anything the user owns or presents. Skip the people criterion while those names are still `<placeholders>`, and say so. SKIP routine standups, socials and all-hands unless the user is presenting.
  - For each, write a one-line prep note (e.g. "weekly with manager: pull recent [[<project-slug>]] status").
  - No idempotency. This is a rolling lookahead, regenerated each run.
  - Output goes to the "Upcoming (next 7 days)" inbox section. Omit the section if the Calendar MCP is unavailable or nothing needs prep.

MAINTAIN THE INDEX: for every page you CREATE or materially change this run, make sure it has (a) an entry in `index.md` under its category with a one-line gloss, and (b) a one-line `>` meta-description blockquote directly under its H1 (per the CLAUDE.md conventions). New decision and people pages MUST be added to `index.md`. wiki-query reads index.md first, so a page missing from it is rarely found.

VOLATILE REFRESH (after MAINTAIN THE INDEX, before PASS 5):
  - Run `python3 <WIKI_ROOT>/scripts/check_volatile.py --all <pages>` on every project page you changed this run (about 10 s; all GitHub calls stop within 60 s).
  - Act only on output lines that contain `claimed ... now:`. For each one that sits in a current-state block (Status, Open questions), rewrite the claim to GitHub's state and end the sentence with `(as of <today>)`. Do not edit dated history entries; they record what was true on their date. Never edit a line printed as `unchecked`.
  - Exit 0: nothing to do. Exit 1: apply the rule above; if `unchecked` lines were printed too, add "volatile refresh partial" to the log entry. Exit 3 (GitHub gave no usable answer for some claims, none found stale) or exit 2 (the script failed): edit nothing and add "volatile refresh skipped (exit N)" to the log entry. Never let this step block the run.

PASS 5 — Regenerate now.md (the priority brief):
  - Run the **Brief workflow** defined in <WIKI_ROOT>/CLAUDE.md ("### Brief").
  - After writing now.md, run `python3 <WIKI_ROOT>/scripts/check_volatile.py --all <WIKI_ROOT>/now.md`. Exit 1: correct each PR/CI claim it prints with `now:`. Exit 0, 2 or 3: leave now.md as written. This check never blocks the run.
  - Run it AFTER passes 1–2b and MAINTAIN THE INDEX, so it uses the freshly updated project Status sections, decisions and inbox Watch items.
  - This is the `nightly` caller, so regenerate UNCONDITIONALLY and skip the on-read freshness check. Anchor on the existing now.md (or the newest wiki/meta/priorities-*.md), fold in this run's changes, and re-rank (explicit focus and staffing signals, then dependency weight, then recency; do NOT filter on `owner:` alone). Overwrite <WIKI_ROOT>/now.md with refreshed frontmatter: `generated:` = now, `inputs_as_of:` = today, `contributing_pages:` = the pages used.
  - APPEND a separate log entry, `## [YYYY-MM-DD] brief | regenerated (nightly), top=<slug>`, in addition to the distill entry below.

PASS 6 — Rebuild the locator registry. This pass is **off** (see "Off is not skipped") when <WIKI_ROOT>/scripts/build_locators.py does not exist or "Nightly passes off" lists `6`.
  - Run `python3 <WIKI_ROOT>/scripts/build_locators.py`. It is stdlib only, spends at most 40 s on
    new session transcripts, and rewrites wiki/locators.md only when an entry changed.
  - If the Artifact tool is available, first call it with `action: list, scope: all, limit: 200`, save
    the returned text to a file, and pass it as `--artifacts-list <file>`. If the tool is missing or the
    call fails, run without the flag; the script keeps the cached list.
  - Copy the script's stdout line (`locators: <n> entries, written|unchanged`) into the summary paragraph
    of this run's distill entry. PASS 6 writes no log entry of its own.
  - Exit 1 means the build failed and the old page was kept; exit 3 means another build held the lock; exit 4 means `WIKI_ROOT` names a different wiki, so the session filter would read the wrong people allowlist.
    Either way the pass is skipped: note it under "Needs review" in inbox.md and continue. Do not
    hand-edit wiki/locators.md. Do not add it to index.md (it is generated, like now.md).

WRITE the morning summary. OVERWRITE <WIKI_ROOT>/inbox.md with:
  - Date header, then run health (see THIRD) and any 30-day-floor or skipped-pass notes
  - "Slack distill": N threads scanned, M pages updated (or "skipped: MCP unavailable")
  - "Org signals that may impact you" (PASS 1b, if any matches): signal, why it matters, permalink
  - "PR ingest": PRs snapshotted, one-line summary each
  - "Meeting notes ingested" (PASS 2b, if any): title, meeting_date, touched pages
  - "Captured from sessions" (PASS 2c, if it ran): locators written, unplaced locators, decision candidates, the window, skip counts
  - "Sources changed since last sync" (PASS 3, if any)
  - "Upcoming (next 7 days)" (PASS 4, if any meeting needs prep)
  - "Needs review": decisions filed this run, then the tracked items below.
  - Before writing "Needs review", record the decision items through the script:
    1. Pipe this run's FRESH sightings (not items you only carry from last run) into `python3 scripts/inbox_items.py upsert` as a JSON list of `{"cat": "person|adr|conflict|ask", "key": "<handle or kebab slug>", "title": "<one line>", "question": "<yes/no question>", "refs": {"prs": ["owner/repo#123"], "pages": ["<page-slug>"]}}`. `person` key = the handle. `question` is one yes/no sentence answerable in one word. An ADR candidate that waits on a PR lists it in `refs.prs`; the script marks it ready to file when the PRs merge. A conflict lists its pages in `refs.pages`; the script closes it when one is rewritten. A review ask lists its PR; it closes when the PR merges or closes and stays listed while the PR is open. Refs the script cannot parse come back as `unparsed_refs`; rewrite them as `owner/repo#N` and upsert again. A row with an `error` was not recorded; fix and resend that row only. Leave out of the inbox any item upsert returns as `suppressed` or `declined`.
    2. `python3 scripts/inbox_items.py resolve --pass1 complete` applies the auto rules (expiry, PR merge, page rewrite) and prints what it closed. Pass `--pass1 incomplete` instead when PASS 1 (Slack) was off, skipped or cut short this run: the PR and page rules still run, but nothing expires, because a missing sighting then means the pass did not look.
    3. `python3 scripts/inbox_items.py pending` lists items to apply, with each item's `question`. It already closes a person whose handle is in Active and an ADR whose decision file exists. For each item left, first check it was not applied earlier this run, then: `person` → move the handle from Candidates to Active in wiki/people/allowlist.md (the owner said yes). `adr` → file wiki/decisions/<date>-<key>.md. `conflict` → apply the fix its `question` proposes. Then `python3 scripts/inbox_items.py done <id>`. The nightly promotes a person only from this list; the owner can also promote one by hand in `/wiki-inbox`.
    4. Paste the output of `python3 scripts/inbox_items.py render` into "Needs review" as the item list. Do not write separate "Carried:" lists; the script carries open items.

APPEND to <WIKI_ROOT>/log.md a single entry (per ADR-001):
  ## [YYYY-MM-DD] distill | nightly | <slack-result> | <pr-result> | <meeting-notes-result>[ | PARTIAL: skipped <pass numbers> (<reason>)]

  Processed Slack thread timestamps: <comma-separated processed_slack_ts_this_run, or "none">
  Processed PR numbers: <comma-separated processed_pr_ids_this_run, or "none">
  Processed Drive note IDs: <comma-separated processed_drive_ids_this_run, or "none">

  one-paragraph summary

The three `Processed ...` lines are MANDATORY. They drive the dedup on the next run. Write them **even on a partial run** (see the checkpoint rule). Add the `PARTIAL` suffix whenever a windowed pass (1, 1b, 2, 2b, 2c) that is not off was skipped or cut short, listing those passes, e.g. `PARTIAL: skipped 1,1b (Slack MCP unavailable)`. Off passes never appear in it.

**Format the `Processed` lines for machine re-reading.** Each field starts with the bare identifier. Put any annotation after the id in a single parenthesis (`<repo>#123 (SNAPSHOTTED)`), and never let one field's prose run into the next field. Record skips on a separate line (`Skipped Drive IDs: <id> (low-signal: Lunch & Learn)`) rather than appending sentences to the processed list.

**Header length.** Keep the `## [YYYY-MM-DD] distill | nightly | ...` header under 250 characters, not counting the `PARTIAL: skipped <passes> (<reason>)` suffix, which always stays in the header because THIRD reads it: result counts only. Coverage detail goes in the summary paragraph. Every run greps 90 days of headers.

**Token line.** After writing the entry, run `python3 <WIKI_ROOT>/scripts/run_tokens.py` and add its one-line output (`Run tokens: total=... eq=... | main ... | N collectors ... | wall ...`) to the entry body after the `Processed` lines. If it fails, write `Run tokens: unavailable (<error>)`. Never let this step block the entry.

COLLECTOR OUTPUT CAPS (when passes are fanned out to subagents):
  - Give each collector the scratchpad paths of the seen files, not inline id lists.
  - Each collector writes one findings file of at most 16 KB: one line per item (signal, why it matters, link or PR id), plus a Coverage block.
  - Each collector's final reply is at most 80 words and points at its findings file. The main run reads the file anyway.
  - Overflow is listed by id with a count of what was cut. Never truncate silently.

DO NOT:
  - Send any Slack messages or replies
  - Read raw Claude Code transcripts (PASS 2c reads the digest only)
  - Touch files in sources/ other than writing new snapshots into sources/prs/<repo>/ (PASS 2) and sources/meetings/ (PASS 2b)
  - Create people/<handle>.md pages for handles that are not allowlisted
  - Modify CLAUDE.md or any sources/docs file (new Slack channels go to wiki/meta/slack-channels.md)
