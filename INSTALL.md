# INSTALL — personal-llm-wiki-kit

Five steps. Assumes you're on macOS with Claude Code desktop (≥ 2.1.x).

## 1. Pick a wiki root

```bash
export WIKI_ROOT=~/dev/<your-org>/wiki        # pick your path
export DOCS_ROOT=~/dev/<your-org>/docs        # where your PRDs/TDDs live (optional)
mkdir -p "$WIKI_ROOT"/{wiki/{projects,repos,concepts,people,decisions,meta},sources}
```

If you have an existing docs corpus, symlink it so the skills can read it
transparently:

```bash
ln -s "$DOCS_ROOT" "$WIKI_ROOT/sources/docs"
```

## 2. Install the schema

```bash
cp templates/CLAUDE.md.tmpl "$WIKI_ROOT/CLAUDE.md"
$EDITOR "$WIKI_ROOT/CLAUDE.md"
```

Edit the **Configuration** block (near the bottom) — replace every
`<placeholder>` with your own data:
- your name, Slack ID, role, manager, skip-level
- your team / pod structure
- the Slack channel patterns the cron should scan
- the announcement channels to sweep impact-filtered
- the repos in scope for PR ingest

The reference example config is preserved in a `<details>` block below the
placeholders for shape reference — delete it once your own block is filled.

Then seed the files the skills expect (`index.md`, `log.md`,
`wiki/people/allowlist.md`, the source-hash baseline, `.gitignore`, and the
`sources/` subfolders). `scaffold.py` creates only what is missing and never
overwrites your `CLAUDE.md`:

```bash
python3 skills/wiki-bootstrap/scripts/scaffold.py --target "$WIKI_ROOT" --no-snapshot
```

Do not delete the marker comment at the top of `CLAUDE.md`. Without it,
`/wiki-bootstrap` handles the wiki as a foreign one. It seeds no files, does
not regenerate `index.md`, and stops to ask before writing pages.

Copy the scripts into your wiki. The skills' close-out gate runs
`$WIKI_ROOT/scripts/lint.py`; the nightly runs `processed_state.py` and
`run_tokens.py`; `archive_log.py` is run by hand (see `docs/upgrades/cost.md`).

```bash
mkdir -p "$WIKI_ROOT/scripts" && cp scripts/*.py "$WIKI_ROOT/scripts/"
```

Copy the inbox item tracker the nightly uses for "Needs review", and keep its
state file out of git (it holds candidate names):

```bash
cp scripts/inbox_items.py scripts/test_inbox_items.py "$WIKI_ROOT/scripts/"
printf 'state/inbox-items.json*\n' >> "$WIKI_ROOT/.gitignore"
```

To check PR state for short refs like `api#123`, map them in
`$WIKI_ROOT/state/inbox-config.json`: `{"repos": {"api": "my-org/api-service"}}`.

Optional: the locator registry (`wiki/locators.md`, the Locate workflow). Without the script the
nightly skips PASS 6 and the Locate workflow goes straight to its fallback searches. To install,
copy the script and, if your recordings or test results live outside `$DOCS_ROOT`, write a
`locators.config.json` (keys are documented at the top of the script). The script reads claude.ai
artifact titles from session transcripts and drops every session whose prompts match its
sensitivity filter (people, reviews, careers); a `scripts/capture_sessions.py` next to it replaces
the built-in filter. Its cache lives in `~/.cache/wiki-locators/<wiki folder>-<hash>/`, one folder per wiki,
and is discarded whenever the filter's source changes.

```bash
cp scripts/build_locators.py "$WIKI_ROOT/scripts/"
python3 "$WIKI_ROOT/scripts/build_locators.py"   # first run parses session transcripts 40 s at a time
```

Copy the volatile-facts checker too, and fill in its repo config (your GitHub
owner, the aliases you write before `#N`, and optional number ranges for bare `#N`).
wiki-query and the nightly call it at `$WIKI_ROOT/scripts/check_volatile.py`:

```bash
cp scripts/check_volatile.py "$WIKI_ROOT/scripts/"
cp scripts/volatile_repos.example.json "$WIKI_ROOT/scripts/volatile_repos.json"
$EDITOR "$WIKI_ROOT/scripts/volatile_repos.json"
```

> **Note on `<WIKI_ROOT>` / `<DOCS_ROOT>` in the template:** the Layout
> diagram and a few documentation references use these as *abstract names*
> for the paths, not literal placeholders to substitute. Leave them as
> `<WIKI_ROOT>` / `<DOCS_ROOT>` in the schema file — they're explaining what
> those paths mean, not telling the reader to expand them in-place.

## 3. Install the skills

```bash
mkdir -p ~/.claude/skills
for skill in wiki-bootstrap wiki-ingest wiki-query wiki-inbox wiki-eval wiki-capture; do
  cp -R "skills/$skill" ~/.claude/skills/
done
```

Each skill's SKILL.md has a `$WIKI_ROOT` / `$DOCS_ROOT` definition at the top —
replace `<WIKI_ROOT>` / `<DOCS_ROOT>` with your actual absolute paths:

```bash
for f in ~/.claude/skills/wiki-{ingest,query,inbox,bootstrap,eval,capture}/SKILL.md; do
  sed -i '' "s|<WIKI_ROOT>|$WIKI_ROOT|g; s|<DOCS_ROOT>|$DOCS_ROOT|g; s|<USER_HOME>|$HOME|g" "$f"
done
```

## 4. Install the nightly cron

```bash
mkdir -p ~/.claude/scheduled-tasks
cp -R scheduled-tasks/wiki-nightly ~/.claude/scheduled-tasks/
sed -i '' "s|<WIKI_ROOT>|$WIKI_ROOT|g; s|<DOCS_ROOT>|$DOCS_ROOT|g" \
  ~/.claude/scheduled-tasks/wiki-nightly/SKILL.md
```

Then **register it as a scheduled task** in Claude Code:
1. Open Claude Code → Tasks (or Scheduled) panel
2. Create a new task pointing at `~/.claude/scheduled-tasks/wiki-nightly/SKILL.md`
3. Cron: `0 4 * * 1-5` (weekdays at 04:00 local)
4. **Set `permissionMode: "bypassPermissions"`** — without this, the cron will
   silently hang on permission prompts the first time it tries to call a tool
   not in the pre-approved list. (Found the hard way; see ADR in your wiki's
   log once it's running.)

The nightly runs several ingest passes; each is **skipped (and noted in the inbox)
if its connector is absent**, so connect only what you want it to use: **Slack MCP**
(distill + announcement sweep), **Google Drive MCP** (meeting-notes ingest — distills
"Notes by Gemini"-style docs), **Calendar MCP** (lookahead), and the **`gh` CLI** for
PR ingest (`gh auth status`).

The nightly takes its repos, announcement channels and calendar-prep people from the
**Configuration** block of your `CLAUDE.md`, and its Slack channel rules from
`wiki/meta/slack-channels.md`. Create that file and fill in your product keyword,
per-project channel pattern and backstop list (pin your high-signal, especially
private, channels with their IDs):

```bash
cp templates/slack-channels.md.tmpl "$WIKI_ROOT/wiki/meta/slack-channels.md"
$EDITOR "$WIKI_ROOT/wiki/meta/slack-channels.md"
```

A pass whose config still holds `<placeholders>` is skipped and reported in the inbox.

## 5. Bootstrap the wiki

```
/wiki-bootstrap
```

Point it at your `$DOCS_ROOT`. It will scan, interview you for the rest, then
fan out (BFS over the page link graph) drafting + adversarially verifying
pages until a gap scan comes back clean. Plan ~30 min for a first pass on a
~30-doc corpus.

> **Greenfield alternative:** for a fresh machine with no existing docs pipeline,
> [`skills/wiki-bootstrap/SETUP.md`](skills/wiki-bootstrap/SETUP.md) walks the
> interview-driven bootstrap end to end (and how to generate your own nightly cron
> instead of copying the one in step 4).

## Smoke test (5 minutes, after install)

Verifies each piece works before you depend on it.

1. **Skills are loaded.** Open a Claude Code session and type `/wiki-q` —
   you should see `/wiki-query` autocomplete. Also try `/wiki-ingest`,
   `/wiki-inbox`, `/wiki-bootstrap`. If any are missing, re-check step 3.

2. **Schema is readable.** Run `/wiki-query "what's in this wiki?"` — Claude
   should read your `CLAUDE.md`, `index.md`, and reply with whatever
   structure you've set up (or "wiki is empty" if you skipped bootstrap).
   If it errors on file-not-found, check that `$WIKI_ROOT/CLAUDE.md` and
   `$WIKI_ROOT/index.md` exist (step 2).

3. **Ingest works.** Find any Confluence page you have access to, run
   `/wiki-ingest <url>`. Expected output: a new file under
   `$WIKI_ROOT/sources/confluence/<date>-<slug>.md` + a log entry in
   `$WIKI_ROOT/log.md`. If Atlassian MCP isn't configured, the skill will
   tell you which connector to enable.

4. **Cron is wired.** Open Claude Code → Scheduled panel. The `wiki-nightly`
   task should appear with the right cron expression and your `$WIKI_ROOT`
   in the prompt. **Critical**: hover/click to verify `permissionMode` is
   set — if it shows blank or "Default", the task will silently no-op (see
   ARCHITECTURE.md § Cron-mode permission hazard). Fix in the desktop UI or
   edit `~/Library/Application Support/Claude/claude-code-sessions/<id>/scheduled-tasks.json`
   directly.

5. **Cron actually fires (optional).** Set the task to a one-time `fireAt`
   2 minutes in the future. After it fires, check:
   - `$WIKI_ROOT/inbox.md` was created/updated
   - `$WIKI_ROOT/log.md` has a new `## [YYYY-MM-DD] distill | nightly | ...` entry
   - A new transcript appeared in `~/.claude/projects/`. If `lastRunAt` updated
     but neither file changed, the permission mode is still wrong.

## Measure it (optional)

`/wiki-eval` runs a held-out question set against the wiki with fresh read-only
agents and grades accuracy, page-hit and the people-page sensitivity gate. The first
run copies an example `questions.jsonl` into `$WIKI_ROOT/wiki/eval/` and stops: write
10–20 real questions with answer keys yourself, then run it. It costs about 360K
subagent tokens per question, so it only runs when typed.

To change the kit's own skills or schema, measure with the fixture eval instead: it needs
no wiki and no keys of yours, and a run costs about $0.35 with haiku. See
[evals/README.md](evals/README.md).

## Daily flow

- **Morning**: `/wiki-inbox` to triage what the cron found overnight.
- **As docs land**: `/wiki-ingest <url>` (Confluence, Drive, local path, or
  pasted text). Updates touched pages and logs; the nightly baselines the new source.
- **Anytime**: `/wiki-query <q>` to ask a question. Cites pages + sources.
- **After any change**: `python3 "$WIKI_ROOT/scripts/lint.py"` to catch broken links,
  bad frontmatter enums, and index drift before they accumulate (the skills run this at
  close-out, but it's a cheap manual sanity check too). Exit 0 = clean.

## Optional: read log hook

Logs every wiki path a Claude Code session reads (Read, Grep, Glob, Bash) to
`$WIKI_ROOT/state/reads.jsonl`, so `scripts/read_report.py` can show which pages are used.
Paths only, never contents. Needs Go. Setup and findings: [docs/upgrades/readlog.md](docs/upgrades/readlog.md).

## Optional: slacker followups cron

If you also use the slacker skill (separate from this kit), you can add a
twice-daily light-scan cron. See the wiki's `followups.md` for shape; reuses
the same `permissionMode: "bypassPermissions"` pattern.

## Optional: QMD semantic search over `sources/`

For a large `sources/` corpus, add [QMD](https://github.com/tobi/qmd) — a local, fully
on-device hybrid (BM25 + vector + LLM-rerank) markdown search engine with an MCP server.
It makes `wiki-query`'s source drill-down far better than keyword grep and sidesteps the
`sources/docs` symlink gotcha (it indexes the resolved files). **Fully optional** — every
skill falls back to `grep -R` if QMD isn't present.

```bash
# 1. install (public npm registry; ~2GB of local models download on first `qmd embed`)
npm install -g @tobilu/qmd          # add --registry=https://registry.npmjs.org if you proxy npm

# 2. index sources — qmd does NOT follow symlinks, so add the docs target as its own collection
qmd collection add "$WIKI_ROOT/sources" --name wiki-sources
qmd collection add "$DOCS_ROOT"          --name docs

# 3. build embeddings (one-time ~2GB model pull) + smoke test
qmd embed
qmd query "a question you know the answer to"

# 4. register the MCP server (user scope) so the skills can call its query/get tools
claude mcp add --scope user qmd -- qmd mcp
```

If the `claude` CLI errors (e.g. a Node-version incompat), register manually instead — add to
`~/.claude.json` under a top-level `"mcpServers"` key:

```json
"mcpServers": { "qmd": { "command": "qmd", "args": ["mcp"] } }
```

The MCP tools (`query`/`get`) go live after a Claude Code **restart** (MCP servers load at
startup). Keep the index fresh: the nightly cron runs `qmd update && qmd embed` at close-out
(see the wiki `CLAUDE.md` "Maintenance hygiene" section, which all skills read first).

## Troubleshooting

**The nightly cron's `lastRunAt` updates but no work happens.**
Check `permissionMode` in `~/Library/Application Support/Claude/claude-code-sessions/<id>/scheduled-tasks.json`.
If it's `null`, the cron hangs on the first unapproved tool. Set to
`"bypassPermissions"` (requires the desktop app to be killed + restarted to
re-read the file).

**`/wiki-query` says "page not found".**
Check `$WIKI_ROOT/index.md` — it's the catalog the skill reads first. If empty,
re-run `/wiki-bootstrap`.

**Source drift flags keep re-firing on a page.**
The nightly's drift pass stores the new hash when it flags a pair, so a repeat
flag usually means the source changed again. If it did not, compare the
modification time of `.wiki-source-hashes.json` with the last nightly run: an
older file means the drift pass did not write it back. Do not edit the file by hand.
