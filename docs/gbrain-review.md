# What to take from gbrain

A comparative review of [garrytan/gbrain](https://github.com/garrytan/gbrain) against
this kit, and a prioritized list of what's worth grafting on.

Reviewed at `v0.42.72.1` (commit `2e55450`): ~269k lines of TypeScript, ~1030 test
files, ~80 `doctor` health checks, 60+ markdown skills, PGLite (default) or
Postgres + pgvector, an MCP server, and a `gbrain` CLI. It is a *product*; this
kit is a *schema plus four skills*. That size gap is the frame for everything
below — most of gbrain is not transferable, but the parts that are cost us tens
of lines each.

Both systems cite the same origin (Karpathy's LLM wiki). They diverge on one
axis: gbrain moved the source of truth into a database and generates markdown
from it; we keep markdown *as* the source of truth and treat search as an
optional accelerator. That divergence is correct for both — theirs is a 186K-page
brain, ours is ~50 pages where grep is fine. gbrain's own docs agree: *"At
moderate scale, grep works well."*

---

## Tier 1 — take these

### 1. Compiled truth + timeline (two-layer pages)

**The idea.** Every page splits at a standalone `---`. Above the line is
*compiled truth*: always current, **rewritten** on every update. Below is the
*timeline*: dated, sourced, **append-only, never edited**. Corrections are new
entries, not edits.

**Why it matters here.** Our pages are single-layer. Every ingest and distill
pass rewrites `## Status` and `## Key decisions` wholesale, so the evidence
behind a claim only survives in git. "What's true now" and "how we learned it"
are the two questions the wiki gets asked, and right now the second one requires
git archaeology. A per-page timeline colocates the evidence with the synthesis,
so an LLM reading `projects/<slug>.md` sees both without a second lookup.

It also composes with hard rule #1 (Slack is distill-only): a timeline entry is
a distilled one-liner *with* provenance, which is exactly the shape that rule
wants. Today distilled Slack facts have nowhere to land except prose.

**Cost.** A `---` + `## Timeline` block appended to the project / concept /
repo / person templates in `templates/CLAUDE.md.tmpl` and
`skills/wiki-bootstrap/templates/*.tmpl`, plus one rule:

> Compiled truth REWRITES. Timeline APPENDS. Never edit a timeline entry — file
> a correction as a new entry. Every claim above the line should trace to an
> entry below it.

Entry format, matching our existing citation style:

```markdown
## Timeline
- **2026-05-24** | Slack #<channel> (distilled) — <person> confirmed staged
  rollout; QA gate moved to phase 2.
- **2026-05-12** | [TDD-phase2.md](../sources/docs/<slug>/TDD-phase2.md) —
  Design landed. Two options considered → [[2026-05-12-<slug>-rollout-staged]].
```

**Watch out for:** REWRITE means rewrite. The failure mode gbrain calls out is
appending a new paragraph to compiled truth and leaving the stale one beside it.

---

### 2. A filing resolver with explicit disambiguation rules

**The idea.** gbrain's single most emphatic structural claim: every piece of
knowledge lands in *exactly one* directory, decided by a numbered decision tree
with tie-breaker rules for the pairs that actually get confused, and an `inbox/`
escape hatch — where landing in the inbox is itself the signal that the schema
needs a new type. Their `RESOLVER.md` is read before any page is created. Each
directory also has a local README answering both "what goes here" *and* "what
does NOT go here".

**Why it matters here.** We document five page types but never say how to choose
between them. The genuinely ambiguous pairs in our schema:

- **concept vs. project** — is anyone building it? → project. Is it a durable
  idea you'd explain to a new hire? → concept.
- **decision page vs. a `## Key decisions` bullet** — are there options
  considered and consequences worth preserving? → its own dated page. Otherwise
  a bullet that links its source.
- **repo vs. concept** — does it map 1:1 to a git repo? → repo. Is it an
  architecture that spans repos? → concept.
- **project vs. decision** — a project is ongoing state; a decision is a dated,
  closed choice.
- **concept vs. project page section** — if it's only meaningful inside one
  project, it's a section, not a page.

Without these written down the LLM guesses, and different passes guess
differently. That is precisely the rot mode gbrain names: *"the same fact lives
in three places with three different versions, nobody knows which is current."*

**Cost.** ~40 lines: a `## Filing resolver` section in `templates/CLAUDE.md.tmpl`
with the numbered tree, the disambiguation pairs above, and:

> When nothing fits, put it in `inbox.md` and flag it. A page that can't be
> filed is a signal the schema needs a new type — not a reason to invent one
> silently.

Also worth stating as a hard rule: **read the resolver before creating any page.**

---

### 3. Move the deterministic lint checks out of prose and into `lint.py`

**The idea.** gbrain's sharpest engineering principle (from
`docs/ethos/THIN_HARNESS_FAT_SKILLS.md`) is the latent/deterministic split:
*latent space is where judgment lives; deterministic is where trust lives; the
worst systems put the wrong work on the wrong side.* Their `doctor` has ~80
deterministic checks and a composite score; judgment-shaped work stays in
skills.

**Why it matters here.** Our `CLAUDE.md.tmpl` § Lint currently asks the LLM to
find, in one breath: contradictions between pages (genuinely latent), *and*
orphan pages, stale `updated:` frontmatter, and missing cross-references (purely
mechanical). The mechanical ones are instructions the LLM may or may not follow
on any given run. `scripts/lint.py` already exists and implements none of them.

**Concretely, add to `lint.py`:**

| Check | Rule |
|---|---|
| `orphan-page` | page has zero inbound `[[wikilinks]]` from any other page |
| `stale-page` | `updated:` older than N days (default 90) and no source touched since |
| `missing-xref` | body mentions a known page slug in plain text but never links it |
| `duplicate-candidate` | two people pages sharing a name token or an `aka:` value |
| `unsourced-page` | a project/decision page with an empty `sources:` list |

And a composite score, so the nightly has a number to move. gbrain weights
theirs 35 embed / 25 link density / 15 timeline density / 15 orphans / 10 dead
links (`src/commands/doctor.ts`), with `fail` = −20 and `warn` = −5 off a
100 baseline. Ours would drop the embedding term: link density / timeline
density / orphans / dead links / index coverage.

Then trim § Lint in `CLAUDE.md.tmpl` down to what actually needs judgment —
contradictions and "concepts mentioned in 3+ pages without their own page" —
and have it run `lint.py` for the rest.

**Related, and cheap:** gbrain also has a *remediation loop* — `doctor
--remediate --target-score 90 --max-usd 5` walks a dependency-ordered fix plan,
re-checking the score between steps and refusing to spend past a cap. The
transferable part isn't the machinery, it's the shape: **a health check that
emits an ordered, bounded fix plan beats one that emits a list.**

---

### 4. Epistemic labeling on people pages

**The idea.** gbrain flags the context sections of person pages — beliefs,
motivations, communication style, assessment — as *"the highest-value parts of
the system but also the most prone to hallucination."* Their rules:

- Every claim carries a source **type**: `observed` (you saw it), `self-described`
  (they said it), `inferred` (you're reading between lines).
- **Confidence tracks interaction count.** One meeting = low. Five = high.
- **Never generalize from a single data point.** One frustrated meeting is a
  timeline entry, not a trait.
- **Recency matters** — date the claim; a belief from two years ago may not hold.
- **The user's corrections override everything.**

**Why it matters here.** Our people template has `## Style & tone`,
`## Relationship`, and `## Politics / nav notes` — the same three
hallucination-prone sections — with zero sourcing discipline. And our stakes are
arguably higher: these are real coworkers, hard rule #6 exists because this
content nearly leaked into a public Slack reply once, and the user makes actual
decisions off "he's territorial about the gateway." An unsourced claim there is
worse than no claim.

**Cost.** A sourcing convention in the person template:

```markdown
## Style & tone
- Prefers short replies, opens with "hey" — observed, 6 Slack threads,
  2026-01 → 2026-05. confidence: high
- Dislikes being @-here'd outside work hours — inferred from 2 deferrals.
  confidence: low
```

Plus a `confidence:` frontmatter field and a rule that any claim in these
sections without a source type is a lint warning.

---

### 5. Corrections are a first-class workflow

**The idea.** *"Corrections are the highest-value data. If the user corrects the
agent about a person, company, deal, or decision — it gets written to the brain
immediately. No batching, no deferring."*

**Why it matters here.** We have four workflows (ingest / distill / query /
brief) and six `log.md` kinds. None of them is "the user just told me the wiki
is wrong." Today that correction lands in a chat transcript and evaporates. It
is, by a wide margin, the highest-signal input the wiki ever receives — it's the
only one that comes from the person the wiki is *for*.

**Cost.** A `### Correct` workflow in `CLAUDE.md.tmpl` (write immediately, add a
timeline entry with `Source: user, direct correction, <date>`, never batch into
the nightly) and a `correct` kind in the `log.md` enum.

---

## Tier 2 — worth doing

**Contradiction verdicts that understand time.** Our § Lint asks for
"contradictions between pages (e.g., one says shipped, another says
in-development)." That check will cry wolf constantly, because a wiki about
active projects is *full* of legitimate change over time. gbrain hit this and
fixed it with a six-value verdict enum: `no_contradiction | contradiction |
temporal_supersession | temporal_regression | temporal_evolution |
negation_artifact`, plus a severity rubric (`low` = naming/format, `medium` =
factual values that may be stale, `high` = identity/structural claims). This is
free — it's a prompt-level distinction, no infrastructure. Take the enum and the
rubric; skip the LLM-judge pipeline and the Wilson intervals. Keep our
report-don't-auto-fix posture, which matches theirs (`auto-supersession.ts`
carries a *"NEVER auto-applies"* invariant), but add their improvement: each
finding ships a **paste-ready resolution action**, not just a description.

**Coverage ownership.** *"Each entity type and signal source has exactly one
owner skill. Two skills creating the same page = coverage violation."* We don't
state this, and both `wiki-ingest` and `wiki-nightly` can create project pages.
Either that's intentional (say so) or it's a latent conflict. Write the
ownership table down.

**A dedup protocol before page creation.** gbrain treats `aliases` as identity
infrastructure and requires an alias search before creating any page —
*"entity identity is the first real failure mode."* Our person template already
flags the problem ("important when same person appears with multiple names
across Jira/Slack/Calendar") but prescribes no protocol. Add one: search
existing slugs, then `grep -R` all `aka:` values, then create. On a match, add
the variant to `aka:` — never create a second page.

**`llms.txt` for the kit.** gbrain ships `llms.txt` (a 68-line documentation map
with raw URLs) and `llms-full.txt` (the same map with core docs inlined for
single-fetch ingestion). For a kit whose whole purpose is being forked and
installed *by an agent*, this is directly applicable — our `INSTALL.md` is
human-shaped. Their fork instruction is a nice touch: regenerate with your own
URL base before publishing.

**A skill-or-code decision table in `ARCHITECTURE.md`.** Their version, verbatim
in spirit: *does the agent need to think, adapt, or ask questions → skill. Same
input always produces same output → code. Lookup, list, or status check → code.*
This is the rule that decides whether a new kit behavior goes in a SKILL.md or
in `lint.py`, and we currently decide it ad hoc.

**The growth rule.** Garry Tan's operating rule for his own agent: *"You are not
allowed to do one-off work. Do it manually the first time on 3 to 10 items. Show
me the output. If I approve, codify it into a skill file. If it should run
automatically, put it on a cron. The test: if I have to ask you for something
twice, you failed."* That is exactly how this kit's four skills came to exist;
writing it into `ARCHITECTURE.md` makes it the stated growth model rather than
an accident.

---

## Tier 3 — interesting, probably not

**Lint your own skills.** gbrain's `skill_brain_first` doctor check
(`src/core/skill-brain-first.ts`) scans every SKILL.md for external-lookup
patterns and verifies a brain-first callout appears *before* the first external
call — with an explicit `brain_first: exempt` frontmatter opt-out and a typo
hint. It's a linter for instructions rather than data. We have the identical
rule in the global `CLAUDE.md` ("<product> work — consult the wiki first") and zero
enforcement. Clever, but it's a solution scaled to 60+ skills; with four, the
principle is what matters: **make the discipline checkable, not aspirational.**

**Enrichment tiers.** Tier 1 (full pipeline) / Tier 2 (web + cross-ref) /
Tier 3 (source extraction only), escalating on relationship signal. The privacy
half doesn't map — our allowlist is a hard gate for good reason. The *cost*
half does: don't run deep synthesis on every touched page every night; scale
effort to signal.

**Extraction-prompt rules from their eval.** gbrain ran their claim extractor
over 28,256 pages and scored the output cross-modally (6.8/10 overall;
attribution the worst dimension at 6.5). Their prompt fixes transfer to our
distill pass: *holder ≠ subject* (["X believes Y about Z"] is not ["Z is Y"]),
*atomic claims* (split compound claims), *amplification ≠ endorsement*,
*self-reported ≠ verified*, *no false precision*, and the **"so what" test** —
skip anything that doesn't change a decision.

**Access policy as its own file.** Their `ACCESS_POLICY.md` tiers by *audience*
(Full / Work / Family / None). Ours gates by *page sensitivity × query intent*,
which is a better fit for a single-user work wiki — but the idea of hoisting the
policy out of hard rule #6 into a file that gets read before responding in any
shared context is worth considering. Especially the never-quote-into-a-shared-
artifact clause, which is currently buried in a sub-bullet.

**Page lifecycle states.** Active / Dormant / Archived / Graduated, with a
dormancy sweep at 6 months. We have `status:` on projects only, and no sweep.
Minor, but `graduated` (old page links to the successor) is a shape we lack.

---

## Don't take these

**The database.** PGLite/Postgres + pgvector, embeddings, hybrid search,
reranking, an entity registry, an event ledger, a fact store, a relationship
graph. All correct for 186K pages. All overkill for 50, and every one of them
adds a sync step that can silently fail — gbrain has *eight* doctor checks whose
only job is catching stale embeddings. We already have the right answer (grep +
`index.md`, with QMD as an optional accelerator).

**Schema packs and the type-taxonomy migration.** gbrain's `docs/architecture/
type-taxonomy.md` documents a production brain that accreted **94 distinct page
types** in 9 clusters of redundancy, and the eight-phase migration built to
collapse them to 14. Read it as a cautionary tale, not a template. Our lesson is
the inverse: **keep five types; if we need finer grain, use a frontmatter
subtype, never a new directory.**

**The enrichment API fleet.** Crustdata, Proxycurl, Exa, Happenstance,
Circleback. Wrong domain — that's investor-network enrichment. Our equivalents
(Confluence, Drive, Jira, PRs, Slack) are already wired.

**60+ skills and the machinery to survive them.** They needed a compressed
resolver, a three-tier always-loaded/routed/dormant architecture, a
`skills.lock.json` tamper manifest, and a `functional-area-resolver` skill whose
entire job is shrinking the routing table. `docs/guides/scaling-skills.md` is a
warning label. We have four skills; the routing is Claude Code's `description`
field, which is the resolver gbrain describes wanting.

**Their people-page depth.** What They Believe / What Motivates Them /
Assessment / Trajectory / Hobby Horses / Network. That's a VC's briefing sheet
on founders. For a coworker wiki under sensitivity gating, depth is *liability*
— the more inferred psychology on the page, the worse a leak is. Our narrower
set is a deliberate choice. Take the epistemic labeling (Tier 1 #4), not the
sections.

---

## Where we're already ahead

Worth recording so we don't regress toward gbrain on these:

**Log-tail idempotency beats a state file.** gbrain's cron design rule #4 says
*"track what it's already processed in a state file like
`meeting-notes-state.json`."* We shipped that, watched it desync after a crash
mid-run, and replaced it with reconstruct-from-`log.md` (ADR-001, recorded in
`ARCHITECTURE.md`). For a git-backed single-user wiki, no state file means no
state-file rot, no migration story, no race. Don't adopt their version.

**The allowlist is enforceable; their entry criteria are prose.** gbrain asks
*"does the user benefit from this entry existing?"* — a judgment call the LLM
makes at 3am. We have a file the LLM may not write past, with candidates queued
for manual promotion. Ours holds under autonomy; theirs doesn't.

**Sensitivity gating keyed to query intent.** gbrain gates by audience tier. We
gate by what was actually asked — naming a person unlocks their politics
section; a generic pod question doesn't. For a work wiki that's the sharper cut.

**Portability.** gbrain is a product you install. This is a schema plus four
skills you fork, with a `wiki-bootstrap` that stands up a new domain from
scratch. Different goal, and the reason most of gbrain doesn't apply.

---

## Suggested order

1. Compiled truth + timeline in the page templates (Tier 1 #1)
2. Filing resolver in `CLAUDE.md.tmpl` (Tier 1 #2)
3. Deterministic checks into `lint.py` + composite score (Tier 1 #3)
4. Corrections workflow + `correct` log kind (Tier 1 #5)
5. Epistemic labeling on people pages (Tier 1 #4)
6. Contradiction verdict enum + severity rubric (Tier 2)

1–2 are schema changes and should land together with a `schema_version` bump
(per ADR-005). 3 is standalone. 4–6 are prose additions to `CLAUDE.md.tmpl`.

## Sources

Read at `v0.42.72.1`. Everything cited above was verified in the repo:

- `docs/GBRAIN_RECOMMENDED_SCHEMA.md` — MECE directories, compiled truth +
  timeline, enrichment pipeline, entry criteria, the resolver, lint checklist
- `docs/guides/compiled-truth.md` — the two-layer page contract
- `docs/guides/operational-disciplines.md` — the five non-negotiables
- `docs/guides/brain-first-lookup.md` — check the brain before any external call
- `docs/contradictions.md` — verdict enum, severity rubric, resolution commands
- `docs/architecture/type-taxonomy.md` — the 94→14 type collapse
- `docs/takes-vs-facts.md` — hot/cold split, extraction-prompt learnings
- `docs/ethos/THIN_HARNESS_FAT_SKILLS.md` — latent vs deterministic, skill-or-code
- `docs/guides/scaling-skills.md`, `docs/guides/push-context.md`, `llms.txt`
- `src/commands/doctor.ts` — ~80 checks, the 35/25/15/15/10 composite
- `src/core/skill-brain-first.ts` — the skills linter
- `templates/{SOUL,USER,HEARTBEAT,ACCESS_POLICY}.md.template`
