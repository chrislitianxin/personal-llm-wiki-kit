---
name: wiki-query
description: |
  Answer questions about your personal work by reading the personal LLM
  wiki at <WIKI_ROOT>/. The wiki has 30+ project pages,
  5 repo pages, 4 concept pages, 27 allowlisted people, and dated ADR decisions
  — all with citations back to source docs in <DOCS_ROOT>.

  TRIGGER PHRASES (use this skill whenever the user says any of these, even loosely):
    "what's the status of [project/feature]"
    "what did we decide about X"
    "who owns Y"
    "remind me about Z"
    "find the decision where..."
    "what's in the wiki about..."
    "according to the wiki..."
    "what's the latest on [project]"
    "is X shipped yet"
    "what's blocking [project]"
    "tell me about [project name / concept / person]"
    "what do I know about [topic]"
    "summarize project X"
    "who's in [pod name]"
    "what's the team structure"
    "what's the GA timeline"
    "where did we leave off on..."
    "what was that thing about..."
    "what should I work on" / "what am I working on" / "what to focus on (today)"
    "what's my (top) priority right now" / "my current priorities"
    "refresh my priorities" / "regenerate now.md"  (force-refresh)
    "where is the spec / TDD / design doc for X" / "pull up the doc on X"
    "find the artifact / demo video / recording for X" / "do we have a benchmark on X"
    "where are the test results / test strategy for X"

  ALSO TRIGGERS ON (implicit — fire even if user doesn't say 'wiki'):
    - User mentions a known project slug (<project-slug>, <project-slug>, <project-slug>,
      <project-slug>, <project-slug>, <product>-graphs, <product>-versions, <project-slug>, <project-slug>,
      <project-slug>, <project-slug>, <project-slug>, <project-slug>,
      <project-slug>, <project-slug>, <project-slug>, <project-slug>,
      superpowers, <project-slug>, devx, <product>-studio-ga, <concept-slug>-refactor,
      refactor, <project-slug>, architecture, <project-slug>) and asks a
      status/scope/decision/blocking question.
    - User names an allowlisted person and asks "should I", "what do I need to
      know before", "how should I approach", or similar.
    - User asks "what's the deal with X" or other casual lookup phrasing.

  DO NOT TRIGGER WHEN:
    - User is searching code ("grep", "find this function", "where is X defined",
      "search the codebase") — that's a code search, not wiki.
    - User is doing a web search ("google", "look up online", "search the web").
    - User is FILING NEW content ("we just decided", "I had a meeting", "ingest
      this doc") — those go to wiki-decide / wiki-capture / wiki-ingest.
    - User explicitly invokes a different skill.
    - User is doing CODING WORK — implementing a feature, fixing a bug, reviewing
      a diff, writing a test, debugging a failure, reading a stack trace. Code is
      the source of truth for what the system does, and it is newer than the wiki.
      Read the code. The only exception is the narrow case in "Coding tasks"
      below, and even then it is a targeted lookup, not a wiki tour.
    - User asks "what's in the inbox" / "morning wiki" — that's wiki-inbox.

  WORKS WITH:
    - Reads wiki/index.md first, then candidate pages, then sources/ if needed.
    - Respects ADR-002 hard rule #6: people-page politics text is summarized at
      higher abstraction unless the user explicitly names the person.
    - Can offer to file synthesis as a new page or ADR — hand off to wiki-decide
      on user confirmation.
    - Pairs with wiki-inbox when user wants to drill into something the cron
      surfaced overnight.
---

## Paths (single point of change for porting)

`$WIKI_ROOT` = `<WIKI_ROOT>`
`$DOCS_ROOT` = `<DOCS_ROOT>` (symlinked at `$WIKI_ROOT/sources/docs`)

Operational paths below use the `$WIKI_ROOT` / `$DOCS_ROOT` placeholders; expand them
to the absolute paths above when calling tools (Read/Write/Bash need absolute paths).
To relocate the wiki, change only these two lines. (Bare relative paths like
`wiki/projects/<slug>.md` are relative to `$WIKI_ROOT` as described in `$WIKI_ROOT/CLAUDE.md`.)

### Searching across `sources/` — follow symlinks

`$WIKI_ROOT/sources/docs/` is a **symlink** to `$DOCS_ROOT`. `grep -r` (lowercase)
and `find` **do not follow symlinks by default** and will silently skip the entire
`docs/` subtree — including PRDs, TDDs, and design docs.

When searching across `$WIKI_ROOT/sources/`:
- Use `grep -R` (capital R) — follows symlinks.
- Or search the symlink target directly: `grep -r ... $DOCS_ROOT/`.
- Or pass `find -L $WIKI_ROOT/sources` to traverse symlinks.

Same applies if the user asks "find the original doc" and the path is under
`sources/docs/` — that file lives in `$DOCS_ROOT/` and writes go there (the
symlink is transparent for reads/writes, but search tools are not).

---

FIRST: Read `$WIKI_ROOT/CLAUDE.md` before doing anything.
The wiki schema, page templates, and hard rules — especially #5 (people
allowlist) and #6 (sensitivity-aware querying) — are defined there. Follow them
strictly.

## Purpose

Answer questions grounded in the personal LLM wiki. The wiki is a
synthesis layer over `$DOCS_ROOT` (PRDs/TDDs), Slack (distilled, not
stored raw), and PR snapshots. It implements Karpathy's LLM Wiki pattern.

## Coding tasks — code wins

The wiki is a synthesis of docs, Slack, and PR snapshots. It is always at least
as old as the code and sometimes wrong. For anything you can answer by reading
the repo, read the repo.

**Default for a coding task: do not open the wiki.** Bug fix, feature work, diff
review, test, debugging — go to the code. A ticket id in the prompt does not by
itself justify a wiki read.

Open the wiki for a coding task only when you need something the repo cannot
tell you, and you have a specific question for it:
- A decision that constrains the implementation ("we rejected X because Y") and
  the reason is not in the code or the commit history.
- Cross-repo ownership — which of the repos in CLAUDE.md "Configuration → Repos
  in scope" is supposed to hold this change.
- In-flight work that would collide with yours, or a rollout/feature-gate state
  that is not represented in the checked-in config.
- Links to the PRD/TDD when the ticket's requirements are genuinely ambiguous.

**Hard cap when you do read it: index + at most 2 pages, then stop.** Do not
grep across `wiki/`, do not drill into `sources/`, do not run a semantic search,
do not open a design doc. If two pages don't answer it, the wiki doesn't have it —
go to the code. (Measured over 14 days of use: the one invocation that was pure
waste spent 13 calls searching wiki, sources, semantic search and a design doc
before touching the repo, and the answer came entirely from code.)

Treat every claim as dated and verify it against the code before building on it.
Say which parts came from the wiki and which you confirmed in code. If the two
disagree, the code is right and the page is stale — offer to fix the page.

## Behavior

### Step 0 — Orient-me route (priorities query → `now.md`)
If the question is the "orient me" archetype — *what should I work on / what am I working
on / what to focus on / what's my priority right now* (or an explicit *refresh my
priorities* / *regenerate now.md*) — route to the **`Brief` workflow in `$WIKI_ROOT/CLAUDE.md`**
instead of the generic index→pages path:
1. Read `$WIKI_ROOT/now.md` and run the **freshness check** (CLAUDE.md → Brief). A
   force-refresh phrase always counts as STALE.
2. **STALE** → regenerate `now.md` via the Brief derivation (overwrite + log a `brief`
   entry), then answer from it. **FRESH** → answer directly from the cached `now.md`.
3. Answer = the brief's Top/Co-priority + the one-line `## Method` freshness note; cite
   `[[now]]`. If the underlying pages are stale (no recent nightly — see `inputs_as_of`),
   say so and suggest running the nightly maintenance task.
4. Skip Steps 1–3 below (you already have the synthesis). **Always** append a `query` log
   entry (orient-me queries are the signal this feature exists to serve). If you
   regenerated, the `brief` entry is logged in addition by the Brief workflow.

For every OTHER question, continue with Step 0b.

### Step 0b — Locate route ("where is X")
If the question asks where something is — *pull up / find / where is / do we have* a spec,
TDD, design doc, artifact, demo video or recording, benchmark, test strategy or results,
PR snapshot, docs folder — follow the **Locate workflow in `$WIKI_ROOT/CLAUDE.md`** and skip
Steps 1–6. That workflow owns the grep, the miss path and the single `query | locate:` log entry;
do not write a second log entry.

### Step 1 — Read the index
Open `$WIKI_ROOT/index.md`. It catalogs every page
with a one-line summary. Match the user's question against titles and summaries
to identify 1-4 candidate pages.

### Step 2 — Read candidate pages
For each candidate, read the full file. Pages have YAML frontmatter (status,
owner, dates, sources, sensitivity) — use it. Cross-references between pages
use `[[page-slug]]` wikilinks (Obsidian style).

Volatile facts (PR open/draft/merged/approved, CI red/green, conflicts): before you
state one as current, run `python3 $WIKI_ROOT/scripts/check_volatile.py --all <page>` on
each page you quote (about 5 s a page). Report GitHub's state, not the page's. Offer to
fix a printed line only when it sits in a current-state block (Status, Open questions,
`now.md`); a dated history entry records what was true on its date, so leave it. Lines
printed as `unchecked` and exit 3 mean GitHub gave no usable answer for those claims;
exit 2 means the script itself failed. In both cases give the page's claim with its
as-of date and say it is unverified. Gate on/off, rollout % and ticket status cannot be
checked this way: give them with their as-of date.

### Step 3 — Drill into sources only if needed
If the wiki page answers the question, stop there. Only follow `sources:`
paths when the user asks for a level of detail the synthesis abstracts away
(e.g., "what was the exact wire contract" might need the source README).

**Optional — QMD semantic search over `sources/`.** If you've set up the QMD search
layer (see INSTALL.md "Optional: QMD semantic search"), prefer its `query` MCP tool to
find which source doc covers something — hybrid BM25+vector+rerank beats keyword grep,
and it indexes the *resolved* `docs/` symlink (no false negatives). Without QMD, use
`grep -R` (capital R — `grep -r` skips the `sources/docs` symlink) or read `sources:`
paths directly. QMD is an accelerator, never a hard dependency.

### Step 4 — Cite everything
Format conventions:
- Internal: `[[page-slug]]`
- Source files: `[filename](relative/path/to/source.md)`
- ADRs: `[ADR-001](wiki/decisions/2026-05-25-001-cron-idempotency-mechanism.md)`
- Pages: `[<project-slug>](wiki/projects/<project-slug>.md)`

### Step 5 — Sensitivity discipline (ADR-002 hard rule #6)
For pages with `sensitivity: high` (all `wiki/people/<handle>.md` by default):
- **Query explicitly names the person** (e.g., "tell me about <PERSON_NAME>", "what
  should I know before my 1:1 with <PERSON_NAME>") → include politics/relationship
  text from those sections.
- **Query is generic** (e.g., "what's happening in <pod-a> pod") →
  summarize at higher abstraction. Cite the page so user can drill in (`see
  [[<person-handle>]]`). Do NOT quote politics-section text verbatim.

**NEVER** paste politics/relationship text into a shared artifact (PR
description, Slack draft, external doc) without explicit user confirmation.

### Step 6 — Offer to file synthesis back
If the answer is itself wiki-worthy (a comparison, a timeline, a decision
summary), ask: "Want me to file this as a new concept page or ADR?" If yes,
file it yourself following the decision/concept page template in your wiki's
`CLAUDE.md` — there is **no** separate `wiki-decide` skill in this kit, so don't
try to invoke it.

### Step 7 — Log the query
Append to `$WIKI_ROOT/log.md`:
```
## [YYYY-MM-DD] query | <one-line question>
```

## Output format

Markdown answer with inline citations. Conventions:
- Lead with the answer (don't bury it under method)
- 1-2 sentences direct answer
- Key supporting details with citations
- "See also" links to adjacent pages
- For "not in the wiki" answers: state plainly, suggest which source might have
  it. Don't fabricate.

## Things to avoid

- Don't quote source docs verbatim more than ~15 words (CLAUDE.md rule).
- Don't list every page that mentions the topic — pick 2-3 most relevant.
- Don't refuse to answer because of sensitivity — summarize at the right level
  instead.
- Don't re-derive answers from raw sources when a wiki page already has the
  synthesis. The wiki exists so you don't have to.
- Don't load the entire wiki — read index first, then targeted pages only.
- Don't front-load a coding task with wiki reads "for context". Read the code
  first; go to the wiki only when a specific question survives reading it.
