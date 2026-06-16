---
name: wiki-ingest
description: |
  Ingest a single external source — Confluence page URL, Google Drive file URL,
  local file path, or pasted content — into the personal LLM wiki at
  <WIKI_ROOT>/. Snapshots the source under sources/,
  identifies which project/concept/people pages it touches, and updates them
  per CLAUDE.md templates.

  TRIGGER PHRASES:
    "ingest this"
    "ingest this doc"
    "add this to the wiki"
    "pull this Confluence page"
    "pull this Confluence link"
    "ingest this Confluence"
    "pull this from Drive"
    "ingest this Drive file"
    "ingest this Google Doc"
    "process this PRD"
    "I just got this design doc"
    "add this URL to the wiki"
    "snapshot this page into the wiki"
    "wiki ingest"

  ALSO TRIGGERS ON (implicit — fire even if user doesn't say 'wiki' or 'ingest'):
    - User pastes a Confluence URL (matches https://*.atlassian.net/wiki/*).
    - User pastes a Google Drive / Docs / Sheets URL (matches
      https://drive.google.com/* or https://docs.google.com/*).
    - User pastes a local file path under <USER_HOME>/ with a doc-like
      extension (.md, .txt, .pdf) AND asks the wiki to "remember" or "track" it.
    - User says "here's a new design doc / PRD / TDD" along with a URL or path.

  DO NOT TRIGGER WHEN:
    - User is asking a question about wiki content — that's wiki-query.
    - User is filing a decision they themselves just made — that's wiki-decide.
    - User is summarizing a meeting they just had — that's wiki-capture (preserves
      the meeting transcript + extracts decisions, different shape).
    - User is reviewing what the cron found overnight — that's wiki-inbox.
    - User says "ingest" in a non-wiki context (e.g., "ingest the data into
      the warehouse", "the ingest pipeline").
    - User pastes a URL but is asking what's at that URL (analyze without
      saving) — only fire when intent is to PERSIST to the wiki.
    - User pastes a GitHub PR URL — the nightly cron's Pass 2 already handles
      related PRs; only fire for PRs if the user explicitly asks to ingest now.

  WORKS WITH:
    - Atlassian MCP for Confluence pages (getConfluencePage, getConfluencePageFooterComments, getConfluencePageInlineComments).
    - Google Drive MCP for Drive files (search_files, get_file_metadata, read_file_content).
    - After ingest, may call wiki-decide if the source contains a clear decision
      worth filing as an ADR.
    - Updates .wiki-source-hashes.json baseline (per ADR-003) for any wiki page
      that now cites the new source.
    - Specificity rank (per ADR-004): capture > decide > ingest > query.
      "I had a meeting and got a design doc" → wiki-capture (meeting wraps it).
---

## Paths (single point of change for porting)

`$WIKI_ROOT` = `<WIKI_ROOT>`
`$DOCS_ROOT` = `<DOCS_ROOT>` (symlinked at `$WIKI_ROOT/sources/docs`)

Operational paths below use the `$WIKI_ROOT` / `$DOCS_ROOT` placeholders; expand them
to the absolute paths above when calling tools (Read/Write/Bash need absolute paths).
To relocate the wiki, change only these two lines. (Bare relative paths like
`wiki/projects/<slug>.md` are relative to `$WIKI_ROOT` as described in `$WIKI_ROOT/CLAUDE.md`.)

**Symlink gotcha when checking for collisions:** `sources/docs/` is a symlink to
`$DOCS_ROOT`. `grep -r` and `find` skip symlinks by default — use `grep -R`
(capital) or search `$DOCS_ROOT/` directly when checking whether a doc already
exists under sources.

---

FIRST: Read `$WIKI_ROOT/CLAUDE.md` before doing anything.
The wiki schema, page templates, and hard rules — especially #3 (every claim
has a link), #5 (people allowlist), and #6 (sensitivity-aware querying) — are
defined there. Follow them strictly.

> **Note:** `wiki-decide` and `wiki-capture` are referenced below as handoff targets but are
> **not shipped in this kit** (it ships four skills: query / ingest / inbox / bootstrap). Until
> you build them, handle those cases inline — file the decision / capture the meeting yourself
> using the decision/capture templates in your wiki's `CLAUDE.md`. Do **not** try to invoke them.

## Purpose

Take a single external source — Confluence page, Google Drive file, local
file, or pasted content — and:
1. Snapshot it under `wiki/sources/<type>/<date>-<slug>.md` (immutable)
2. Identify which existing wiki pages this touches (projects, concepts, people, repos)
3. Update touched pages per CLAUDE.md templates
4. Create a new page if the source introduces a project/concept the wiki doesn't yet have
5. Update `.wiki-source-hashes.json` baseline for hash-tracking (ADR-003)
6. Log the operation

## Source-type detection

Match the user's input against these patterns (case-insensitive):

| Pattern | Source type | Where it goes |
|---|---|---|
| `https://*.atlassian.net/wiki/*` | Confluence | `sources/confluence/<YYYY-MM-DD>-<page-slug>.md` |
| `https://docs.google.com/*` or `https://drive.google.com/*` | Google Drive | `sources/drive/<YYYY-MM-DD>-<file-slug>.md` |
| Path starts with `$DOCS_ROOT/` | Existing docs — already symlinked | No copy; just analyze and update wiki pages |
| Other local path | Local doc | Copy or reference into `sources/articles/<YYYY-MM-DD>-<slug>.md` |
| Direct pasted text | Article-style | `sources/articles/<YYYY-MM-DD>-<user-supplied-title>.md` |

If the input is ambiguous, ask the user once: "Is this a Confluence page / Drive file / something else?"

## Behavior — per source type

### Confluence page

1. Extract the page ID from the URL:
   - Standard URL: `https://<your-org>.atlassian.net/wiki/spaces/<SPACE>/pages/<PAGE_ID>/...` → use `<PAGE_ID>`
   - Short URL: `https://<your-org>.atlassian.net/wiki/x/<short-code>` → fetch via `getAccessibleAtlassianResources` to resolve cloudId, then `getConfluencePage` will accept the URL form
2. Call `mcp__7828f4c7-...__getConfluencePage` with the page ID. Set `responseContentFormat: "markdown"` so the content comes back as plain markdown (not ADF JSON).
3. Optionally pull footer comments (`getConfluencePageFooterComments`) and inline comments (`getConfluencePageInlineComments`) — useful for capturing discussion around a design doc.
4. Snapshot to `sources/confluence/<YYYY-MM-DD>-<page-title-kebab>.md` with frontmatter:
   ```yaml
   ---
   type: confluence
   url: <original URL>
   page_id: <ID>
   title: <Confluence page title>
   space: <space key>
   author: <author display name>
   captured: <YYYY-MM-DD>
   ---
   ```
5. Body = the page markdown + a "Comments" section if comments existed.

### Google Drive file

1. Extract file ID from URL:
   - `https://docs.google.com/document/d/<ID>/edit` → `<ID>`
   - `https://drive.google.com/file/d/<ID>/view` → `<ID>`
   - `https://docs.google.com/spreadsheets/d/<ID>/edit` → `<ID>`
2. Call `mcp__60fbfd52-...__get_file_metadata` to confirm the file type and title.
3. Call `mcp__60fbfd52-...__read_file_content` to fetch the content (returns markdown for Google Docs, structured data for Sheets).
4. Snapshot to `sources/drive/<YYYY-MM-DD>-<title-kebab>.md` with frontmatter:
   ```yaml
   ---
   type: google_drive
   file_id: <ID>
   url: <original URL>
   title: <Drive file title>
   mime_type: <e.g., application/vnd.google-apps.document>
   owner: <owner email if visible>
   modified: <last-modified timestamp from Drive>
   captured: <YYYY-MM-DD>
   ---
   ```
5. Body = the content as markdown.

### Local file

1. Read the file with the Read tool.
2. If already under `$DOCS_ROOT/` — it's already a source (symlinked to `sources/docs/`). No copy needed; just analyze and update wiki pages.
3. Otherwise — copy or stub-reference into `sources/articles/<YYYY-MM-DD>-<slug>.md` with the same frontmatter shape (`type: local`, `original_path: ...`).

### Pasted content

Ask the user for a short title if not provided. Save to `sources/articles/<YYYY-MM-DD>-<title-kebab>.md` with `type: pasted`.

## After snapshot — analyze + update

For all source types, after the snapshot exists:

### Step A — Identify touched entities

Read the source. Match its content against the wiki index (`wiki/index.md`):
- **Project mentioned** (matches a known project slug or close synonym) → that project's page
- **Concept mentioned** → relevant concept page (or propose creating one)
- **Allowlisted person quoted or referenced** → consider whether their people page needs an update (per ADR-002 hard rule #6, only update if the source explicitly attributes a position/decision to them)
- **Repo / surface mentioned** → repo page's Recent activity

If the source introduces a NEW project or concept not in the wiki:
- Propose creating a new page. Ask the user before doing so.

### Step B — Apply updates

For each touched page:
- Add the source path to the `sources:` frontmatter list
- Update relevant sections per CLAUDE.md templates (Status, Key decisions, Open questions, etc.)
- Refresh `updated:` frontmatter
- Use the project page template (or concept/person/decision template) — do NOT invent new sections

### Step C — Index + hash baseline + log

- Update `wiki/index.md` if a new page was created
- Update `wiki/.wiki-source-hashes.json`: for each touched page, add the new source to its hash list with current SHA-256 (per ADR-003)
- Append to `wiki/log.md`:
  ```
  ## [YYYY-MM-DD] ingest | <source title>
  
  Saved sources/<type>/<filename>. Touched: [[page-a]], [[page-b]], [[page-c]].
  <one-line summary of what changed>.
  ```

## Sensitivity discipline (ADR-002 hard rule #6)

- If the ingested source contains political/relationship content about an allowlisted person:
  - Update the people page with `sensitivity: high` already set
  - Flag it explicitly in your summary: "this source includes politics-flavored content about [[<person-handle>]]; I've added a note to their page — review before next session"
- If the source is about a non-allowlisted person mentioned 3+ times → add to `wiki/people/allowlist.md` Candidates section, do NOT create a page

## Output to user

After ingest, surface a one-screen summary:
- Saved: `sources/<path>` (size, lines)
- Touched pages: list with brief rationale per page
- Created: any new pages (with template type)
- Suggested followups: drift-recheck on N other pages that reference the same project (run via cron or `wiki-inbox`)

ALWAYS confirm before applying when:
- Creating a new page (project / concept / decision)
- Updating a `sensitivity: high` people page
- The source disagrees with an existing wiki claim — surface the contradiction, let the user pick

## Things to avoid

- Don't fabricate decisions or attributions. If the source doesn't explicitly say "X decided Y", don't write that into a Key decisions section.
- Don't re-ingest a source already in `sources/`. Check filename collision first; if same source, just refresh the analysis pass.
- Don't quote source verbatim more than ~15 words (CLAUDE.md rule).
- Don't auto-create people pages — allowlist is enforced (ADR-002).
- Don't mix this with `wiki-capture`. Capture is for meetings/conversations (multi-attendee context, decisions in-flight). Ingest is for static documents.
- Don't ingest PRs through this skill — the nightly cron handles related PRs (per ADR-001). Only ingest a PR here if user explicitly says so.
