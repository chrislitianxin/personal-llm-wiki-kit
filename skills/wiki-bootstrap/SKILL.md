---
name: wiki-bootstrap
description: |
  PURPOSE: Stand up a brand-new LLM wiki from scratch in an empty directory and loop
  it to convergence — an idempotent, domain-portable greenfield bootstrap. It scans a
  source corpus, interviews for the rest, then fans out (BFS over the page link graph)
  to draft and adversarially verify pages, re-running until the gap scan comes back
  clean. It reproduces the proven wiki schema (CLAUDE.md + page templates) with a
  freshly-generated Configuration block, so it works for any team/project/domain.

  TRIGGER PHRASES (use this skill whenever the user says any of these, even loosely):
    "bootstrap a wiki" / "wiki bootstrap" / "/wiki-bootstrap"
    "build a wiki from scratch" / "build the wiki for the first time"
    "stand up a new wiki" / "create a new wiki" / "initialize a wiki" / "scaffold a wiki"
    "set up a wiki for <project / team / domain>"
    "loop on the wiki to make it better" / "converge the wiki" / "keep improving the wiki"
    "rebuild my wiki from these docs"

  ALSO TRIGGERS ON (implicit — fire even if the user doesn't say 'bootstrap'):
    - User points at an empty / near-empty directory plus a folder of docs (PRDs, TDDs,
      design docs) and wants a knowledge wiki built out of them.
    - User wants to replicate the existing wiki's structure for a different team,
      project area, or domain.
    - User asks to flesh out / fill in a freshly-created wiki that is still mostly empty.

  DO NOT TRIGGER WHEN:
    - User wants to ingest ONE source into an already-built wiki → that's wiki-ingest.
    - User is asking a question about wiki content → that's wiki-query.
    - User is triaging the nightly cron's overnight output → that's wiki-inbox.
    - User wants to rewrite / re-lint the existing wiki's CURATED PROSE in place — out of
      scope; this skill NEVER overwrites existing content. (It CAN additively extend an
      existing wiki — create missing pages + fill empty sections — but for a single-source
      update prefer wiki-ingest, and for triaging cron output prefer wiki-inbox.)

  WORKS WITH:
    - Reuses wiki-ingest's source-type detection during the scan.
    - Obeys the reference wiki's conventions: log-tail idempotency (the log is the record; any state file is rebuilt from it),
      source-hash skip, the 5-block skill-description format, and the people-allowlist +
      sensitivity gates (hard rules #5/#6).
    - Invokes the Workflow tool (workflow.js) for the fan-out. Invoking THIS skill is the
      orchestration opt-in — you do not need the user to separately say "use a workflow".
---

## Paths

```
$SKILL_DIR  = ~/.claude/skills/wiki-bootstrap
$TARGET     = the wiki root being built — ASK the user if not provided
$REFERENCE  = unset by default. Optional: another wiki to copy structure from.
              Never the wiki being built. Leave it unset unless the user names one.
```

Expand these to absolute paths when calling tools (Read/Write/Bash need absolute paths).

## FIRST

- If `$TARGET/CLAUDE.md` already exists (a re-run / topping-up), **read it** — that is the
  schema in force for this wiki, and you must follow it.
- Otherwise you are building greenfield; read `$SKILL_DIR/templates/CLAUDE.md.tmpl` so you
  know the schema, hard rules, and page formats you are about to instantiate.

## What this skill is

A greenfield builder. Point it at an empty (or sparse) directory and a pile of source docs;
it produces a complete, well-formed wiki and then loops to make it as complete and correct
as the sources allow. It is **idempotent**: re-running never duplicates and each pass moves
the wiki toward a fixed point (a clean gap scan). The deterministic scripts own scaffolding,
gap detection, and the close-out; the Workflow fan-out owns the page synthesis and
verification — where the model's judgment actually adds value.

Two things never bend, because they are the wiki's trust contract:
- **People are allowlist-gated (hard rule #5).** Never auto-create `wiki/people/*.md`.
  People discovered while drafting are routed to the allowlist's Candidates section for the
  user to approve.
- **Sensitivity is gated (hard rule #6).** `sensitivity:high` content is never auto-written
  or auto-rewritten; it is surfaced for manual review.

There is **no git** anywhere — the wiki is plain local markdown. The revert net is a
filesystem snapshot taken before each pass (`scratch/snapshots/<ts>/`), pruned to the last N.

## SAFETY — never overwrite, ever

The hard invariant: **this skill never overwrites or rewrites pre-existing content.** It only
creates new pages and fills genuinely-empty sections. Enforced at two layers:
- `scaffold.py` writes every file create-if-missing, so existing files (CLAUDE.md, pages,
  seeds) are never clobbered, and it snapshots the wiki before each pass as a backstop.
- The fan-out only auto-fixes pages it CREATED this session; pre-existing pages are filled
  additively (empty sections only) and otherwise get report-only verification.

### Modes (auto-detected by scaffold)
- **greenfield** — `$TARGET` is empty: build the whole wiki; verify + fix freely (all content
  is self-authored this session).
- **additive** — a wiki already exists at `$TARGET`: create only missing pages, fill only empty
  sections, never touch existing prose. `scaffold.py` reports `"mode": "additive"` and whether
  the wiki is `"managed": true` (this skill created it) or foreign (e.g. your real wiki).

Read the `mode` from scaffold's output and pass it through to `workflow.js` (step 7) so it
enforces the additive constraints. The only hard refusal is `--target` == `--reference` (the
donor is read-only). Pass `--reference "$REFERENCE"` only when `$REFERENCE` is set and differs
from `$TARGET`; otherwise omit the flag, and pass `null` as `reference` to `workflow.js`.

### Confirm before additively writing into a wiki you didn't create
If scaffold reports `mode: additive` with `managed: false` (a foreign or hand-curated wiki,
whose `CLAUDE.md` lacks the bootstrap marker), STOP and confirm with the user before the fan-out
runs — show the planned new pages (frontier `missing` + `thin`) and state plainly that nothing
existing will be modified. That wiki is normally maintained by wiki-ingest + the nightly cron +
wiki-inbox; only proceed additively when the user wants it.

## Procedure (one pass = phases 0–4; repeat until converged)

### Phase 0 — Target & sources
1. Determine `$TARGET`. If the user didn't give one, ask for the absolute path.
2. Find the user's source corpus (a docs folder, exported Confluence, etc.). Make it visible
   to the scan by symlinking or copying it under `$TARGET/sources/` — e.g.
   `ln -s <docs-dir> $TARGET/sources/docs`. Sources are immutable; a symlink is ideal.

### Phase 1 — Interview (do this before scaffolding CLAUDE.md, so the config is real)
3. Ask the user **only** for what a scan can't infer. On a re-run where `$TARGET/CLAUDE.md`
   already carries real config, skip this.
   - owner identity + role; the domain / org context
   - team / pod structure
   - repos in scope (and confirm the source roots you symlinked)
   - which `people_candidates` to approve onto the allowlist (never create pages without approval)
   - sensitivity defaults
4. Compose a markdown **Configuration block** from the answers and write
   `/tmp/wb-config.json`: `{"owner": "...", "domain": "...", "config_block": "<markdown>"}`.

### Phase 0b — Scaffold + scan
5. Scaffold (snapshots first if this is a re-run; creates the tree, CLAUDE.md with the real
   config, and the seed files — never clobbering existing pages):
   ```
   python3 $SKILL_DIR/scripts/scaffold.py --target "$TARGET" --config /tmp/wb-config.json
   # add --reference "$REFERENCE" only if it is set and is not $TARGET
   ```
   Read the `"mode"` and `"managed"` fields from scaffold's JSON output. If `mode` is `additive`
   and `managed` is `false` (a foreign wiki), pause for the confirmation in the SAFETY section
   before continuing. (scaffold never overwrites; it only hard-refuses if `--target` == `--reference`.)
6. Compute the frontier:
   ```
   python3 $SKILL_DIR/scripts/gapscan.py --target "$TARGET"
   ```
   Read `$TARGET/scratch/frontier-latest.json`. If `metrics.missing` and `metrics.thin` are
   both 0 on a re-run, the wiki is already converged — skip to "Done".

### Phase 2–3 — Fan-out pass (Workflow)
7. Invoke the **Workflow** tool with `scriptPath: "$SKILL_DIR/workflow.js"` and `args`:
   ```json
   {
     "target": "<abs $TARGET>",
     "reference": "<abs $REFERENCE or null>",
     "mode": "<greenfield | additive — from scaffold's output>",
     "templatesDir": "<abs $SKILL_DIR/templates>",
     "contextBundle": { "owner": "...", "domain": "...", "config_block": "...", "interview_notes": "..." },
     "frontier": <the parsed contents of frontier-latest.json>,
     "budgetFloor": 50000,
     "maxDepth": 6
   }
   ```
   Pass the frontier as an actual JSON object, not a string. The workflow drafts every
   frontier node (BFS — pages it discovers become new nodes in the same run), then runs a
   per-page verifier panel (source-link / citation-accuracy / contradiction) and applies
   bounded fixes. It returns a pass summary.

   *Spend.* The fan-out spends liberally on verification — that is where tokens buy quality.
   It does NOT elaborate beyond what sources support (that causes drift). If the user scoped
   a token budget for the turn (e.g. "+2M"), the Workflow's budget enforces it; `budgetFloor`
   is the per-pass reserve below which drafting stops.

### Phase 4 — Checkpoint
8. Build `/tmp/wb-report.json` from the workflow's returned summary, adding `pass` (the pass
   number) and `exit_reason`, and `tokens` if you know the spend. Keep the workflow's
   `processed_sources` and `flagged`. Then:
   ```
   python3 $SKILL_DIR/scripts/checkpoint.py --target "$TARGET" --report /tmp/wb-report.json --prune 5 --mode "<greenfield | additive>"
   ```
   On a wiki this skill OWNS (greenfield, or additive+managed) this regenerates `index.md`,
   appends the `log.md` entry (processed-set so the next run dedups), updates the source-hash
   baseline, prunes snapshots, and prints the spend report.

   **Foreign/additive wikis are protected** (additive + no `wiki-bootstrap` marker in CLAUDE.md,
   e.g. a hand-curated wiki): checkpoint will NOT regenerate `index.md` and will NOT rewrite
   `.wiki-source-hashes.json` — clobbering them would destroy curation or corrupt the ADR-003
   baseline. It still appends the log entry and prunes snapshots, so YOU (the orchestrator) must
   update `index.md` **additively**: add only the new pages' entries in the wiki's existing
   catalog format/section, alphabetically, touching nothing else. (`--mode` is optional —
   checkpoint auto-detects from CLAUDE.md — but pass it to be explicit.)

### Convergence (the outer loop)
9. Re-run `gapscan.py`. Stop when **any** of these holds, and present the final spend report:
   - the frontier is clean (no `missing`, no `thin`), or
   - two consecutive passes changed nothing (dry), or
   - the token budget ceiling was reached (report what remains).
   Otherwise increment the pass number and return to step 7 for another fan-out pass. Each
   pass is cheap when little is left — a near-converged pass spawns only a few agents.

## Done — what to tell the user
Surface the checkpoint's spend report plus the two things that need a human:
- **People candidates** added to `wiki/people/allowlist.md` (none get a page until approved).
- **`sensitivity:high`** pages and any **unresolved contradictions** the verifiers flagged.
Then point them at `$TARGET/index.md` as the entry point and note that ongoing maintenance is
`wiki-ingest` + the nightly cron + `wiki-inbox`, exactly like the reference wiki.

## Notes on idempotency & re-runs
- `scaffold.py` only creates files that are missing, so re-running never overwrites authored
  pages. The snapshot it takes first is the revert net.
- `gapscan.py` computes the processed-source set from `.wiki-source-hashes.json`; a source
  whose content hash is unchanged is skipped, so re-runs don't re-draft from stale inputs.
- The frontier report under `scratch/` is transient (regenerated every run) — it is not state.
