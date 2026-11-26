# Fresh Wiki Setup — for a new machine

Stand up your own LLM wiki from scratch using the `wiki-*` skills, on a machine that has
**no reference wiki** and none of the kit author's personal config. Everything below was
verified against the skill's actual code: it bootstraps entirely from the skill's own bundled
templates, and **no personal paths, channels, repos, or people leak into your wiki**.

This is the "greenfield, interview-driven" path. If you prefer the mechanical
copy-and-edit path (copy the kit files, `sed` your paths in, register the cron), see
[INSTALL.md](../../INSTALL.md) instead — the two are complementary.

You only need two things: the **skill directories** (below) and this file.

---

## 1. Prerequisites

The wiki skills must be present under `~/.claude/skills/`:

```bash
ls ~/.claude/skills | grep wiki
# expect: wiki-bootstrap  wiki-eval  wiki-inbox  wiki-ingest  wiki-query
```

From this kit, copy the skills and fill in the wiki path (the skills read `<WIKI_ROOT>/CLAUDE.md` first):

```bash
export WIKI_ROOT=~/dev/<team>/wiki DOCS_ROOT=~/dev/<team>/docs
for s in wiki-bootstrap wiki-ingest wiki-query wiki-inbox wiki-eval; do cp -R "skills/$s" ~/.claude/skills/; done
for f in ~/.claude/skills/wiki-{ingest,query,inbox,bootstrap,eval}/SKILL.md; do
  sed -i '' "s|<WIKI_ROOT>|$WIKI_ROOT|g; s|<DOCS_ROOT>|$DOCS_ROOT|g; s|<USER_HOME>|$HOME|g" "$f"
done
```

Then:
- Pick an **empty** directory for the wiki — e.g. `~/dev/<team>/wiki`.
- Gather your source docs (PRDs / TDDs / design docs / exported Confluence) into **one folder**.

> **Why no reference wiki is needed.** `scaffold.py` only uses `--reference` for a
> "must not equal target" safety check — it never *reads* it. `workflow.js` defaults
> `reference` to `null` and pulls every page template from the skill's own bundled
> `templates/`. So you bootstrap entirely from the copied skill, with `reference: null`.
> All domain-specific content flows through three template placeholders (`{{OWNER}}`,
> `{{DOMAIN}}`, `{{CONFIG_BLOCK}}`) filled by the Phase-1 interview — nothing else is baked in.

---

## 2. Bootstrap the wiki

Paste this into Claude Code. Fill the `<…>` blanks; delete any inline answer you'd rather be
interviewed for.

```
/wiki-bootstrap

Stand up a brand-new, greenfield LLM wiki for me from scratch.

IMPORTANT — this is a fresh machine with NO reference/donor wiki. Build entirely
from the skill's own bundled templates/. Pass reference as null; do NOT try to
read any other wiki as a reference path (scaffold.py and workflow.js work from
templates/ alone — the reference is optional and never read for content).

Target wiki root (must be empty): <ABS PATH, e.g. ~/dev/<team>/wiki>
My source docs are at: <ABS PATH to your docs folder>
  → symlink that under <target>/sources/ before scanning (sources are immutable).

Phase-1 interview answers (ask me only for anything I left blank):
- Owner: <name / handle / role>
- Domain / org context: <what this wiki covers — team, product area, mandate>
- Team / pod structure: <managers, leads, pods — or "infer from docs / ask me">
- Repos in scope: <repo names, in ingest-priority order>
- Source roots: <the docs folder above; note if exported Confluence / Drive / local>
- People to allowlist now: <names — or "none; route all discovered people to
  Candidates for my approval">
- Sensitivity defaults: keep the skill default (people/ and decisions/ are
  sensitivity:high — never auto-write or auto-rewrite them).

Then run the full loop: scaffold → gapscan → Workflow fan-out (draft + adversarially
verify every page against its sources) → checkpoint, repeating until the gap scan is
clean or two passes are dry. Spend liberally on verification, but do NOT elaborate
beyond what my sources support. When done, show me: the spend report, the People
candidates awaiting my approval, any sensitivity:high pages or unresolved
contradictions, and the path to <target>/index.md.
```

---

## 3. What to expect — and what needs you

- **People pages are never auto-created.** Discovered people land in
  `wiki/people/allowlist.md` → Candidates for you to approve; a later pass then creates the pages.
- **`sensitivity:high` content is surfaced, not written** — you review it manually.
- **`wiki/people/` and `wiki/decisions/` are gitignored by default** (privacy). If you intend to
  sync the wiki, adjust the generated `.gitignore` deliberately.
- The bootstrap is **idempotent** — re-running never duplicates; each pass moves toward a clean
  gap scan. A filesystem snapshot is taken before each pass as the revert net (no git).
- Entry point when done: **`<target>/index.md`**.

---

## 4. Ongoing upkeep

After bootstrap, maintain the wiki with the other skills:

| Skill | Use it to |
|---|---|
| `/wiki-ingest` | Pull **one** new source (Confluence / Drive / local doc) into the wiki. |
| `/wiki-query` | Ask questions and get answers grounded in the wiki. |
| `/wiki-inbox` | Triage the overnight output from the `wiki-nightly` cron (see appendix). |

Copy the linter in once, from this kit: `mkdir -p "$WIKI_ROOT/scripts" && cp scripts/lint.py "$WIKI_ROOT/scripts/"`.
Then lint anytime: `python3 "$WIKI_ROOT/scripts/lint.py"` (broken links, dangling wikilinks, bad
frontmatter, index drift).

---

## Appendix (optional): set up your own `wiki-nightly` cron

`wiki-nightly` keeps the wiki fresh unattended: Slack distill → announcement sweep →
related-PR ingest → Drive meeting-notes ingest → source-drift check → calendar lookahead, all
written to `inbox.md` for `/wiki-inbox` to triage.

It is **a separate scheduled task, not one of the copied skills.** You have two ways to stand
it up:

- **Copy + fill (simplest — the kit ships a genericized copy):** follow
  [INSTALL.md](../../INSTALL.md) step 4 — copy `scheduled-tasks/wiki-nightly/`, `sed` your
  `<WIKI_ROOT>` in, then fill the `<placeholder>` channels/repos in your wiki's `CLAUDE.md`
  Configuration block and in `wiki/meta/slack-channels.md` (copy it from
  `templates/slack-channels.md.tmpl`). The task reads those, not baked-in lists.
- **Regenerate your own (below):** if you'd rather not copy the shipped task, generate one
  pointed at your wiki, deriving all config from the `CLAUDE.md` bootstrap already wrote for you.

**Prerequisites**
- Your wiki is bootstrapped (its `CLAUDE.md` Configuration block names *your* channels, repos,
  source roots, and team — the task reads these).
- MCPs connected for the passes you want: **Slack** (distill + announcements), **Google Drive**
  (meeting-notes ingest), **Calendar** (lookahead). PR ingest uses the **`gh`** CLI — confirm
  with `gh auth status`. Any pass whose MCP is missing is skipped and noted in the inbox.
- Two limits to understand before relying on it:
  - **It only fires if the machine is awake** at the scheduled time (local cron, not cloud).
  - **Interactively-authed MCPs (Slack/Calendar/Drive) are absent in a fully headless cron run** — so
    it's most reliable when you're logged in, and a manual run is always lossless (the task is
    gap-aware and self-heals a skipped night).

**Generate it** — paste into Claude Code *after* bootstrap finishes:

```
Create a scheduled task called "wiki-nightly" that maintains MY wiki at <ABS PATH to your wiki root>.

Model it on the wiki-nightly pattern (see this kit's scheduled-tasks/wiki-nightly/SKILL.md),
but adapt everything to my wiki — do NOT hardcode anyone else's path, channels, repos, or names.
Specifically:
- Read <my wiki>/CLAUDE.md FIRST and drive all config (Slack channels, repos in scope,
  source roots, team/people for calendar prep) from its Configuration block — not from
  baked-in lists.
- Passes, in order: (1) Slack distill — distill-only, never store raw; exhaustive channel
  discovery via slack_search_channels (paginate fully, public+private), matching my project
  keyword(s) as a substring, unioned with the known-channels backstop in
  wiki/meta/slack-channels.md (the task appends new channels there, never to CLAUDE.md); (2)
  impact-filtered announcement sweep over my org's cross-cutting channels; (3) related-PR
  ingest via gh for my repos (authored-by-me or I'm a reviewer); (3b) Drive meeting-notes
  ingest — distill auto-generated meeting notes (e.g. "Notes by Gemini"), never store raw
  transcripts; (4) source-drift check (SHA-256 vs <my wiki>/.wiki-source-hashes.json);
  (5) calendar lookahead (next 7 days, prep-worthy meetings only). Skip any pass whose MCP
  is unavailable.
- Idempotency: read the last 90 days of my log.md, build seen-sets from the "Processed ..."
  lines (Slack ts, PR ids, Drive note ids), dedup, and use a gap-aware lookback window (start
  from the last complete distill entry, not a fixed 24h; a 30-day floor if none is found) so a
  skipped night self-heals. Write the log entry even on a partial run, marked PARTIAL.
- Honor my CLAUDE.md hard rules: people pages are allowlist-gated, sensitivity:high is never
  auto-written, never send Slack messages, never modify CLAUDE.md or sources/docs.
- Write the morning summary to <my wiki>/inbox.md and append the mandatory log.md entry with
  the three "Processed ..." lines.

Schedule it weekdays at 4 AM local (cron: 0 4 * * 1-5). Show me the task before enabling it.
```

> **Cron-mode gotcha:** set the task's `permissionMode` to `"bypassPermissions"` or it will
> silently hang on the first unapproved tool call. See [INSTALL.md](../../INSTALL.md) step 4 and
> [ARCHITECTURE.md](../../ARCHITECTURE.md) § Cron-mode permission hazard.

Then triage each morning's output with `/wiki-inbox`.
