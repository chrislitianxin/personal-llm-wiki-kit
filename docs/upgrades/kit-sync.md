# Upgrade: sync the kit with the live wiki (2026-11)

Verdict: the kit at `e41a884` did **not** install and run on a stock Mac. After this branch it does, for everything that runs outside Claude Code. It is synced with the live setup as of 2026-11-26, before the seven parallel upgrades.

## Scope

The kit had one commit (2026-06-16) plus an uncommitted July sync in the checkout. The live wiki kept changing: a `wiki-eval` skill, the `now.md` brief, a 155-line nightly against the kit's 113, schema v2 history files, and fixes to the source-drift check.

Compared, read-only:

| Kit | Live source |
|---|---|
| `skills/wiki-{bootstrap,ingest,query,inbox}/` | `~/.claude/skills/wiki-*/` |
| `skills/wiki-eval/` (missing) | `~/.claude/skills/wiki-eval/` |
| `scheduled-tasks/wiki-nightly/SKILL.md` | `~/.claude/scheduled-tasks/wiki-nightly/SKILL.md` |
| `templates/CLAUDE.md.tmpl` | the wiki's `CLAUDE.md` at its git baseline `8272472` |
| `scripts/lint.py` | the wiki's `scripts/lint.py` at `8272472` |

## Diff classification

Classes: **G** generic improvement, **S** specific to the owner's org, **B** bug fix, **K** kit already ahead.

| Area | Difference | Class | Ported |
|---|---|---|---|
| wiki-bootstrap | Live hardcodes the reference wiki path. Scripts and templates identical. | S | — |
| wiki-bootstrap `SETUP.md` | Kit copy is newer than live. | K | — |
| wiki-inbox, wiki-ingest | Paths, names, Confluence host only. | S | — |
| wiki-query | "Coding tasks — code wins": no wiki reads for coding work by default; four allowed cases; cap of index + 2 pages. | G | yes |
| wiki-eval | Whole skill missing from the kit. | G | yes, question file reduced to a template |
| Nightly | Status vs history rule for split pages. | G | yes |
| Nightly | Read 90 days of the log, not 30. | G | yes |
| Nightly | Parse `Processed …` fields by leading token. | B | yes |
| Nightly | No 24h fallback when no prior run is found; 30-day floor instead. | B | yes |
| Nightly | Report expected vs logged runs; fired-but-empty runs are crashes. | G | yes |
| Nightly | Always write the log entry; mark `PARTIAL`. | B | yes |
| Nightly | Declare caps and deferrals on wide windows. | G | yes |
| Nightly | Write `Processed …` fields id-first. | B | yes |
| Nightly | Backstop channel list moved out of `CLAUDE.md`. The kit told the cron to append to `CLAUDE.md` and also never to modify it. | B | yes, to `wiki/meta/slack-channels.md` |
| Nightly | Per-project channels the user is a member of are scanned in full. | G | yes, pattern made configurable |
| Nightly | Drift check: `sources:` entries are page-relative when they start with `..`. | B | yes |
| Nightly | Hash file is a list of two pairs. | S | — |
| Nightly | `model:` pinned in frontmatter. | S | — |
| Schema | `schema_version: 2`, `history:` field, Status under ~1,500 chars, query step for history files. | G | yes, plus a history-file format section |
| Schema | `log.md` keeps ~90 days; older entries in `log-archive/`. | G | layout line only |
| Schema | `wiki/journal/weekly/` written by a `/standup` skill. | S | — (the skill is not in the kit) |
| `lint.py` | `missing-history-file` and `status-too-long` checks. | G | yes |
| `lint.py` | Kit has `--owner`, `--json`, no hardcoded owner. | K | — |

## Fresh install

`INSTALL.md` steps 1–4 were run with `HOME` pointed at a temp folder, then `scaffold.py`, `gapscan.py`, `checkpoint.py` and `lint.py` against an INSTALL-path wiki and a `scaffold.py` greenfield wiki.

| # | Before this branch | After |
|---|---|---|
| 1 | `scaffold.py` and `gapscan.py` exit 1 on `/usr/bin/python3` 3.9.6 (`str \| None` in signatures). `/wiki-bootstrap` cannot run. | exit 0 on 3.9.6 |
| 2 | An INSTALL-path `CLAUDE.md` lacks the bootstrap marker, so `scaffold.py` reports `managed: false`, seeds nothing, and `checkpoint.py` refuses to regenerate `index.md`. | `managed: true`; seeds 6 files |
| 3 | INSTALL creates no `wiki/people/allowlist.md` or hash baseline. | seeded by `scaffold.py` in step 2 |
| 4 | `<USER_HOME>` left unsubstituted in `wiki-ingest`. | substituted |
| 5 | The nightly carries baked-in placeholder repos, 9 placeholder channels and a placeholder manager list that INSTALL never mentions. | read from `CLAUDE.md` Configuration and `slack-channels.md`; 0 left |
| 6 | Nightly appends to `CLAUDE.md` while forbidding edits to it. | appends to `slack-channels.md` |
| 7 | `lint.py` outside a wiki prints "clean — 0 pages", exit 0. | exit 2 with an error |
| 8 | Two `CLAUDE.md` templates have drifted (467 vs 341 lines). `scaffold.py` renders the bootstrap one, which is still schema v1: no `now.md` brief, no history rules, no announcement-sweep key, and nothing seeds `wiki/meta/slack-channels.md`. A bootstrap-built wiki's nightly runs PASS 1 on DMs and @-mentions only and skips PASS 1b, and says so in the inbox. | not fixed |
| 9 | `checkpoint.py` and nightly PASS 3 store hashes in different shapes. | not fixed |
| 10 | `checkpoint.py` writes `[[slug]]` index entries; `lint.py` expects `wiki/<dir>/<slug>.md`, so every bootstrap-built wiki fails lint. Same bug live. | path links; lint exit 0 |

Not covered: anything that needs Claude Code itself (skill invocation, the `workflow.js` fan-out, the nightly's MCP passes, scheduled-task registration).

## Scrub

Each commit's diff was grepped for the org and product names, the old backend repo prefix, the live allowlist's names and handles, Slack IDs (`C0`, `U0`, `D0` + 6 or more characters), email addresses and macOS home-directory paths. Every commit and the full branch diff came back empty. The name check also matches one English verb that is an allowlisted first name; the new `wiki-eval` text avoids it, and one older use in `CLAUDE.md.tmpl` predates this branch.

## Pre-PR review

An author-side review of the branch kept 11 findings after validation. Fixed in the last commit:
- A `PARTIAL` log entry no longer moves the nightly's window forward, so work a cut-short run skipped is re-pulled next time.
- PASS 1, PASS 2 and calendar prep skip and report when their config still holds placeholders. Before, only PASS 1b did.
- `lint.py` rejects an explicit `--wiki-root` without `index.md`, and a blank `history:` no longer captures the next frontmatter key.
- `SETUP.md` now fills `<WIKI_ROOT>` after copying the skills and copies `lint.py` into the wiki. It and `ARCHITECTURE.md` say 90 days, matching the nightly.

Not fixed: banned-style phrases and a stale "four skills" count in `docs/gbrain-review.md` and `SETUP.md`, which predate this branch; the bootstrap template gap (item 8).

## Left out

- Everything in the S rows above.
- Items 8 and 9.
- `gapscan.py` does not know `type: history`, so a short new history file shows as thin.
- Log rotation: the template names `log-archive/`, but no step moves entries there.
- The seven parallel upgrades (locators, capture, volatile facts, nightly cost, inbox fold, read logging, eval refresh) land in their own PRs on `upgrade/<slug>` branches. Where they change the nightly or the skills, they need to be rebased onto this branch or reconciled after it merges. The eval PR adds `skills/wiki-eval/questions.example.jsonl` next to this branch's `skills/wiki-eval/templates/questions.jsonl`; keep one and point `SKILL.md` at it.
