# personal-llm-wiki-kit

A portable bundle of the wiki skills + nightly cron + schema template for
running a personal LLM wiki à la Andrej Karpathy's pattern — a
synthesis-over-sources knowledge base maintained by Claude, citing back to
your existing docs/Slack/PRs.

This is **one engineer's working setup**, packaged to share. Shape > content:
the schema is yours, the Configuration block is what you replace.

## What's in here

| Piece | Purpose | Trigger |
|---|---|---|
| `skills/wiki-bootstrap/` | Stand up a brand-new wiki from scratch in an empty dir; idempotent BFS over the page link graph | `/wiki-bootstrap` |
| `skills/wiki-bootstrap/SETUP.md` | Greenfield "fresh-machine" walkthrough — bootstrap from the interview + generate your own nightly cron (complements INSTALL.md's copy-and-edit path) | read once |
| `skills/wiki-ingest/` | Take a single source (Confluence, Drive, local file, pasted text) → snapshot + propagate to touched pages | `/wiki-ingest <url>` |
| `skills/wiki-query/` | Answer a question grounded in the wiki, sensitivity-aware; routes "what should I work on" to the auto-regenerated `now.md` priority brief | `/wiki-query <q>` |
| `skills/wiki-inbox/` | Triage the nightly cron's overnight output item-by-item | `/wiki-inbox` |
| `skills/wiki-eval/` | Held-out eval: fresh read-only agents answer your question set; graded on accuracy, page-hit and the sensitivity gate; logged to `wiki/eval/scores.md` | `/wiki-eval` (typed only) |
| `skills/wiki-capture/` | Turn recent Claude Code sessions into artifact locators on project pages (reads digests from `scripts/capture_sessions.py`, never raw transcripts) | nightly PASS 2c, or `/wiki-capture` |
| `scheduled-tasks/wiki-nightly/` | The cron job — Slack distill + announcement sweep + PR ingest + Drive meeting-notes ingest + drift check + calendar lookahead | runs at 04:09 weekdays |
| `templates/CLAUDE.md.tmpl` | The wiki schema itself — hard rules, page templates, workflows. Replaces the wiki's "constitution" | one-time copy + edit |
| `templates/slack-channels.md.tmpl` | Slack channel rules the nightly scans and appends to (keyword, per-project pattern, backstop IDs, exclusions); lives at `wiki/meta/slack-channels.md` | one-time copy + edit |
| `scripts/build_locators.py` | Generates `wiki/locators.md`: where specs, design docs, claude.ai artifacts, demo recordings, benchmark and test results live. Answers "where is X" with one grep. Config in `locators.config.json` | nightly, or `python3 scripts/build_locators.py` |
| `scripts/check_volatile.py` | Checks a page's PR/CI claims (open, draft, merged, approved, red, green, conflicting) against GitHub in batched GraphQL calls; prints the ones that no longer match and the ones it could not check. Copy `volatile_repos.example.json` to `volatile_repos.json` first. Regression test: `python3 tests/volatile/run.py` | `python3 scripts/check_volatile.py <page>` |
| `scripts/lint.py` | Close-out validator — broken `../sources` links, dangling `[[wikilinks]]`, bad frontmatter enums, index drift, schema-v2 history splits. Wire into every write op (CLAUDE.md "Maintenance hygiene") | `python3 scripts/lint.py` |
| `scripts/processed_state.py`, `run_tokens.py` | Dedup state file rebuilt from the log, per-run token line. See `docs/upgrades/cost.md` | called by the nightly |
| `scripts/archive_log.py` | Moves log entries older than 90 days to `log-archive/` | run by hand |
| `hooks/wiki-readlog/` | Optional PostToolUse hook: logs every wiki path a Claude Code session reads to `state/reads.jsonl`. See [docs/upgrades/readlog.md](docs/upgrades/readlog.md) | installed in `settings.json` |
| `scripts/read_report.py` | Weekly reads per page and session kind from that log; `--unread` lists pages nobody opened | `python3 scripts/read_report.py` |

## How the pieces fit

```
                       ┌─────────────────────────────────────────┐
                       │  YOUR WIKI ROOT (e.g. ~/dev/team/wiki/)  │
                       │  ┌────────────────────────────────────┐ │
                       │  │ CLAUDE.md   (schema — from .tmpl)  │ │
                       │  │ index.md    (catalog)              │ │
                       │  │ log.md      (append-only)          │ │
                       │  │ now.md      (auto priority brief)  │ │
                       │  │ inbox.md    (cron writes; you tri.)│ │
                       │  │ wiki/       (projects/repos/...)   │ │
                       │  │ sources/    (immutable inputs)     │ │
                       │  └────────────────────────────────────┘ │
                       └─────────────────────────────────────────┘
                              ▲           ▲           ▲           ▲
                              │           │           │           │
                  wiki-bootstrap    wiki-ingest   wiki-query    wiki-inbox
                  (greenfield)      (one source)  (read/ans.)   (cron triage)
                                                                       ▲
                                                                       │
                                                              wiki-nightly cron
                                                              (writes inbox.md)
```

**Reading flow**: query → wiki-query (and "what should I work on" → the
auto-regenerated `now.md` priority brief). **Writing flow**: external source arrives →
wiki-ingest. **Daily rhythm**: cron runs overnight → you triage with
wiki-inbox in the morning. **First time only**: wiki-bootstrap to stand it up.

## Quick start

See [INSTALL.md](INSTALL.md). TL;DR:
1. Pick a `$WIKI_ROOT` directory.
2. Copy skills + scheduled-task into Claude Code's config dirs.
3. Copy `templates/CLAUDE.md.tmpl` → `$WIKI_ROOT/CLAUDE.md` and replace the
   Configuration block with your own.
4. Run `/wiki-bootstrap` pointed at your existing docs to seed.

> **Optional — smarter search (QMD):** for a large `sources/` corpus, the kit integrates
> [QMD](https://github.com/tobi/qmd) (local hybrid BM25 + vector + LLM-rerank, exposed as an
> MCP server) as a semantic search layer over `sources/`. It makes `wiki-query`'s source
> drill-down far better than grep and sidesteps the symlink gotcha. Fully optional — the
> skills fall back to `grep -R`. See INSTALL.md "Optional: QMD semantic search".

> **Configuration shortcut:** `templates/CLAUDE.md.tmpl` keeps an example
> Configuration block (pods, channels, repos, manager structure) inside a
> `<details>` block near the bottom — names are placeholders
> (`<PERSON_NAME>` / etc.) and the structure is a generic example org shape
> (a multi-pod org, parallel manager tracks, channel list, repo list). Use it
> as a skeleton: swap in your own org's pods, channels, repos, and the real
> names for your team, swap channel IDs / your own Slack ID + name, then
> delete the `<details>` wrapper. ~10 min vs. rebuilding.

## Architecture notes

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design choices that make this
work: idempotency model (log-tail, no extra state files), sensitivity gating
(ADR-002 hard rules #5 + #6), source-drift detection (ADR-003), and the
impact-filtered announcement sweep (ADR-006). Worth reading before you change
anything.

## Provenance

Built and battle-tested in a real personal work wiki over months of daily use.
Several skills + the schema went through iterative refinement under real
deadline pressure; the cron's idempotency model and the inbox-triage discipline
are the bits that survived contact with real use.

## License

Personal share — treat as MIT-equivalent for your own use.
