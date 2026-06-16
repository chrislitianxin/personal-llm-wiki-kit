export const meta = {
  name: 'wiki-bootstrap-fanout',
  description: 'BFS frontier-expansion page generation + adversarial verification for one wiki-bootstrap pass',
  phases: [
    { title: 'Draft', detail: 'one agent per frontier node; discovered [[links]] expand the frontier (BFS)' },
    { title: 'Verify', detail: 'per-page verifier panel: source-link, citation-accuracy, contradiction' },
  ],
}

// ---------------------------------------------------------------------------
// Inputs (passed by the SKILL.md orchestrator as `args`):
//   target        absolute wiki root being built
//   reference     optional reference wiki root (donor; agents may read it)
//   templatesDir  absolute path to this skill's templates/ (agents Read the right .tmpl)
//   contextBundle interview answers + Configuration (owner, domain, repos, allowlist…)
//   frontier      the gapscan report object (missing/thin/stale/dangling + existing_slugs)
//   budgetFloor   stop drafting when remaining output-token budget drops below this
//   maxDepth      BFS depth cap (safety backstop for the discovered-link expansion)
// ---------------------------------------------------------------------------
// `args` may arrive as a JSON string (scriptPath delivery serializes it) or as an
// object — parse defensively so frontier/mode/etc. are never silently dropped to defaults.
const _args = typeof args === 'string' ? JSON.parse(args) : args || {}
const {
  target,
  reference = null,
  templatesDir,
  contextBundle = {},
  budgetFloor = 50000,
  maxDepth = 6,
  // 'greenfield' = empty target, build + fix freely (all content is self-authored
  // this session). 'additive' = a wiki already exists here: only CREATE missing pages
  // and FILL EMPTY sections; pre-existing prose is immutable and is never auto-fixed.
  mode = 'greenfield',
} = _args
// Accept the frontier either FLAT ({existing_slugs, missing, thin, gated}) or as the raw
// gapscan report ({existing_slugs, frontier: {missing, thin, ...}, gated}) — normalize both
// so missing/thin are never undefined (which would silently draft nothing).
const _fr = _args.frontier || {}
const _inner = _fr.frontier || {}
const frontier = {
  existing_slugs: _fr.existing_slugs || [],
  missing: _fr.missing || _inner.missing || [],
  thin: _fr.thin || _inner.thin || [],
  gated: _fr.gated || _inner.gated || {},
}

const DRAFT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['slug', 'path', 'written', 'discovered_links', 'sources_cited', 'confidence'],
  properties: {
    slug: { type: 'string' },
    path: { type: 'string', description: 'path of the page written, relative to the wiki root' },
    written: { type: 'boolean', description: 'true if the page file was created/updated' },
    discovered_links: {
      type: 'array',
      description: '[[wikilinks]] written that should become their own pages',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['type', 'slug'],
        properties: {
          type: { type: 'string', enum: ['project', 'repo', 'concept', 'person', 'decision'] },
          slug: { type: 'string' },
        },
      },
    },
    sources_cited: { type: 'array', items: { type: 'string' }, description: 'source paths cited (relative to wiki root)' },
    confidence: { type: 'number', description: '0-1: how well sources supported the page' },
    notes: { type: 'string' },
  },
}

const VERDICT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['lens', 'verdict', 'issues'],
  properties: {
    lens: { type: 'string' },
    verdict: { type: 'string', enum: ['pass', 'fix'] },
    issues: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['claim', 'detail'],
        properties: { claim: { type: 'string' }, detail: { type: 'string' } },
      },
    },
  },
}

const FIX_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['fixed', 'changes'],
  properties: {
    fixed: { type: 'boolean' },
    changes: { type: 'string', description: 'one-line summary of the bounded edits applied' },
  },
}

const LENSES = [
  {
    key: 'source-link',
    instruction:
      'Check that every factual claim in the page is backed by an inline citation — ' +
      'either a source link (e.g. [TDD](../sources/docs/x/TDD.md)) or a [[wikilink]]. ' +
      'List each unsourced claim as an issue. This enforces hard rule #3.',
  },
  {
    key: 'citation-accuracy',
    instruction:
      'For each cited source on the page, READ that source file and confirm it actually ' +
      'supports the claim it is attached to. List any claim the source does not support ' +
      '(fabrication / overreach) as an issue.',
  },
  {
    key: 'contradiction',
    instruction:
      'Read index.md and the pages this page links to. Check this page does not contradict ' +
      'a sibling page (e.g. status said "shipped" here but "in-development" there). ' +
      'List each contradiction as an issue.',
  },
]

const ctx = typeof contextBundle === 'string' ? contextBundle : JSON.stringify(contextBundle, null, 2)
const refLine = reference ? `A reference wiki you MAY read for structural examples is at: ${reference}\n` : ''

// Derive a page type from a gapscan path like "wiki/projects/foo.md".
function typeFromPath(p) {
  const m = /wiki\/([a-z]+)s?\//.exec(p || '')
  return m ? m[1] : 'concept'
}

function draftPrompt(node) {
  const verb =
    node.mode === 'fill-empty'
      ? 'FILL ONLY THE EMPTY SECTIONS of the existing'
      : node.mode === 'improve'
        ? 'IMPROVE the existing'
        : 'CREATE a new'
  const sources = (node.sources || []).join('\n  - ') || '(none listed — search sources/ for material on this slug)'
  const refs = (node.referenced_by || []).join(', ')
  const step3 =
    node.mode === 'fill-empty'
      ? `Read the existing page at ${target}/${node.path}. Add content ONLY to sections that are ` +
        `currently EMPTY or hold only template placeholder text. You MUST NOT alter, reword, reorder, ` +
        `or delete any sentence that already has real content — this is an ADDITIVE pass over a curated ` +
        `wiki, and overwriting existing prose is forbidden. If every section already has content, change ` +
        `nothing and return written=false.`
      : node.mode === 'improve'
        ? `Read the existing page at ${target}/${node.path} and fill its empty/placeholder sections.`
        : 'Draft the page from the template.'
  return `You are building ONE page of an LLM wiki. ${verb} ${node.type} page for slug "${node.slug}".

Wiki root: ${target}
${refLine}Template to follow EXACTLY: ${templatesDir}/${node.type}.md.tmpl
Reason this page is on the frontier: ${node.reason || 'n/a'}
${refs ? `Referenced by: ${refs}` : ''}
Candidate source files:
  - ${sources}

Deployment context (owner / domain / repos / config):
${ctx}

Do this:
1. Read the template file and the wiki's CLAUDE.md (${target}/CLAUDE.md) for the page format and hard rules.
2. Read the candidate sources, and search ${target}/sources/ for any other material on "${node.slug}".
3. ${step3}
4. EVERY claim must cite a source (a [source](../sources/...) link) or another page ([[slug]]) — hard rule #3.
   Do NOT fabricate. If sources are thin, write only what they support and leave sections sparse; sparse-but-true beats full-but-invented.
5. NEVER create a people/ page (hard rule #5 — those are allowlist-gated and hand-authored). If you reference a person, use [[handle]] and report it as a discovered link of type "person" (it will be routed to the allowlist, not drafted).
6. Before writing, check ${target}/wiki/ for a page with a near-identical slug (a
   singular/plural or hyphenation variant of "${node.slug}", e.g. "...-mutation-..." vs
   "...-mutations-..."). If one exists, do NOT create a duplicate — set written=false, name
   the existing page in notes, and stop. Otherwise write the finished page to
   ${target}/wiki/${node.type}s/${node.slug}.md using your file tools (the page directories are PLURAL: projects/, concepts/, repos/).

Return the structured result: the slug, the relative path you wrote, written=true/false, the [[wikilinks]] you wrote that deserve their own page (discovered_links), the source paths you cited, and a confidence score for how well the sources supported the page.`
}

function verifyPrompt(page, lens) {
  return `You are verifying ONE wiki page through a single lens. Be adversarial — try to find problems.

Page: ${target}/${page.path}
Wiki root: ${target}

Lens: ${lens.key}
${lens.instruction}

Read the page (and whatever sources/sibling pages the lens requires). Return verdict "pass" if the page is clean on this lens, or "fix" with a concrete list of issues (each: the claim, and what's wrong). Default to "fix" only when you have a specific, real problem — not vague unease.`
}

function fixPrompt(page, issues) {
  const list = issues.map((i, n) => `${n + 1}. [${i.lens}] ${i.claim} — ${i.detail}`).join('\n')
  return `Apply BOUNDED fixes to a wiki page. Only address the issues listed — do NOT rewrite the whole page (over-rewriting accurate content causes drift).

Page: ${target}/${page.path}
Wiki root: ${target}

Issues to fix:
${list}

For each issue: add the missing citation, correct the inaccurate claim to match its source, or reconcile the contradiction (prefer the value supported by sources; if genuinely unresolvable, note it in an "## Open questions" bullet rather than guessing). Edit the file in place. Do NOT touch people/ pages or sensitivity:high content. Return whether you fixed it and a one-line summary of the edits.`
}

// --- Build the initial BFS frontier from the gapscan report -----------------
const seen = new Set(frontier.existing_slugs || [])
const queued = new Set()
let queue = []

for (const m of frontier.missing || []) {
  if (m.type === 'person' || m.type === 'decision') continue // gated / event-driven — not auto-drafted
  if (seen.has(m.slug) || queued.has(m.slug)) continue
  queue.push({ ...m, mode: 'create' })
  queued.add(m.slug)
}
for (const t of frontier.thin || []) {
  const type = typeFromPath(t.path)
  if (type === 'person') continue
  // Additive: pre-existing thin pages get EMPTY sections filled only — never a rewrite.
  queue.push({ ...t, type, mode: mode === 'additive' ? 'fill-empty' : 'improve' })
  queued.add(t.slug)
}

const created = [] // new pages this session
const improved = [] // greenfield self-authored pages improved this session
const filled = [] // pre-existing pages we added to (additive fill-empty) — never rewritten
const citedSources = new Set()
const gatedPeople = new Set()

// --- Phase 2: BFS draft (level by level; discovered links expand the queue) -
phase('Draft')
let depth = 0
while (queue.length > 0 && depth < maxDepth && budget.remaining() > budgetFloor) {
  depth++
  const level = queue
  queue = []
  log(`BFS depth ${depth}: drafting ${level.length} page(s); ${Math.round(budget.remaining() / 1000)}k tokens left`)

  const results = (
    await parallel(
      level.map((node) => () =>
        agent(draftPrompt(node), {
          schema: DRAFT_SCHEMA,
          phase: 'Draft',
          label: `draft:${node.type}:${node.slug}`,
        }),
      ),
    )
  ).filter(Boolean)

  for (const r of results) {
    if (!r.written) continue
    const node = level.find((n) => n.slug === r.slug)
    const bucket = node?.mode === 'fill-empty' ? filled : node?.mode === 'improve' ? improved : created
    bucket.push(r.path || r.slug)
    seen.add(r.slug)
    for (const s of r.sources_cited || []) citedSources.add(s)
    for (const link of r.discovered_links || []) {
      if (link.type === 'person') {
        gatedPeople.add(link.slug)
        continue
      }
      if (link.type === 'decision') continue
      if (seen.has(link.slug) || queued.has(link.slug)) continue
      queue.push({ ...link, mode: 'create', reason: `discovered while drafting [[${r.slug}]]` })
      queued.add(link.slug)
    }
  }
}
if (queue.length > 0) {
  log(`stopped with ${queue.length} node(s) still queued (depth=${depth}, budget floor or maxDepth hit)`)
}

// --- Phase 3: verifier panel + bounded fixes --------------------------------
// Self-authored pages (created/improved THIS session) get verify + auto-fix.
// Pre-existing pages we additively filled get verify REPORT-ONLY — their curated
// prose is never auto-edited (the never-overwrite invariant).
phase('Verify')
const toPage = (path) => ({ path, slug: path.split('/').pop().replace(/\.md$/, '') })
const fixablePages = [...created, ...improved].map(toPage)
const reportOnlyPages = filled.map(toPage)
const allToVerify = [...fixablePages, ...reportOnlyPages]
const fixablePaths = new Set(fixablePages.map((p) => p.path))
const unresolved = []
const existingPageIssues = []
let fixCount = 0

if (allToVerify.length > 0 && budget.remaining() > budgetFloor) {
  const verified = (
    await parallel(
      allToVerify.map((pg) => () =>
        parallel(
          LENSES.map((lens) => () =>
            agent(verifyPrompt(pg, lens), {
              schema: VERDICT_SCHEMA,
              phase: 'Verify',
              label: `verify:${lens.key}:${pg.slug}`,
            }),
          ),
        ).then((verdicts) => ({ page: pg, verdicts: verdicts.filter(Boolean) })),
      ),
    )
  ).filter(Boolean)

  // Collect issues per page; auto-fix self-authored pages, report-only for pre-existing.
  const fixThunks = []
  for (const { page, verdicts } of verified) {
    const issues = verdicts
      .filter((v) => v.verdict === 'fix')
      .flatMap((v) => (v.issues || []).map((i) => ({ ...i, lens: v.lens })))
    if (issues.length === 0) continue
    if (!fixablePaths.has(page.path)) {
      existingPageIssues.push({ page: page.path, issues }) // pre-existing — never auto-edited
      continue
    }
    fixThunks.push(() =>
      agent(fixPrompt(page, issues), { schema: FIX_SCHEMA, phase: 'Verify', label: `fix:${page.slug}` }).then(
        (res) => {
          if (res && res.fixed) fixCount++
          else unresolved.push({ page: page.path, issues })
          return res
        },
      ),
    )
  }
  if (fixThunks.length > 0 && budget.remaining() > budgetFloor) {
    await parallel(fixThunks)
  }
}

// --- Return the pass summary (the orchestrator turns this into report.json) -
return {
  mode,
  pages_created: created.length,
  pages_improved: improved.length,
  pages_filled: filled.length,
  created,
  improved,
  filled,
  processed_sources: [...citedSources],
  flagged: {
    people_candidates: [...gatedPeople],
    sensitivity_high: frontier.gated?.sensitivity_high_pages || [],
    unresolved_contradictions: unresolved,
    existing_page_issues: existingPageIssues,
  },
  fixes_applied: fixCount,
  bfs_depth: depth,
  queue_remaining: queue.length,
}
