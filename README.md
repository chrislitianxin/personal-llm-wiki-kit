<p align="center">
  <img src="docs/assets/hero.svg" alt="personal-llm-wiki-kit: chat threads, pull requests, docs, meeting notes and Claude sessions flow into a wiki kept by Claude, which produces a priority brief, a locator index, cited answers and a morning inbox" width="100%">
</p>

<p align="center">
  <img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-skills_%2B_nightly_task-D97757?style=flat-square">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B_stdlib_only-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Optional Go hook" src="https://img.shields.io/badge/hook-Go_(optional)-00ADD8?style=flat-square&logo=go&logoColor=white">
  <img alt="Pattern" src="https://img.shields.io/badge/pattern-Karpathy_LLM_wiki-7C8CFF?style=flat-square">
  <img alt="License" src="https://img.shields.io/badge/license-MIT--equivalent-8B93C7?style=flat-square">
</p>

<p align="center">
  <a href="#-quick-start"><b>Quick start</b></a> ·
  <a href="INSTALL.md">Install</a> ·
  <a href="ARCHITECTURE.md">Architecture</a> ·
  <a href="#-whats-in-here">What's in here</a> ·
  <a href="docs/reviews/2026-11-effectiveness-review.md">60-day review</a>
</p>

A portable bundle of wiki skills, a nightly scheduled task and a schema template
for running a personal LLM wiki in the style of Andrej Karpathy's pattern. Claude
maintains a synthesis-over-sources knowledge base that cites back to your docs,
chat threads and PRs.

This is one engineer's working setup, packaged to share. The shape transfers; the
content is yours. Replace the Configuration block in the schema and keep the rest.

## ✨ What you get

| | |
|---|---|
| 🌙 **A wiki that updates overnight** | A weekday task reads chat, PRs, meeting notes and your Claude Code sessions, then writes project pages, dated decisions and a morning inbox. |
| 🎯 **"What should I work on?"** | `now.md` is a priority brief regenerated from the latest project state. |
| 🔎 **"Where is X?" in one grep** | `wiki/locators.md` lists where every spec, design doc, artifact, demo recording, benchmark and test result lives. |
| ✅ **Facts that say when they're stale** | `check_volatile.py` checks PR and CI claims against GitHub before a session repeats them. |
| 🔒 **Sensitivity-gated people notes** | People pages are allowlisted, and session capture drops anything about reviews, 1:1s or careers. |
| 📏 **Measured, not guessed** | A held-out eval, a read log of which pages sessions open, and a token line on every nightly run. |

## 🌙 The nightly run

<p align="center">
  <img src="docs/assets/nightly.svg" alt="The nightly run visits each pass in order: Slack, PRs, meetings, sessions, drift, calendar, volatile refresh, now.md, locators, then inbox and log" width="100%">
</p>

Each windowed pass keeps its own window, taken from the last log entry that
completed it. A pass that fails is marked `PARTIAL` and re-reads its gap on the
next run. A pass you never set up is `off` and costs nothing.

## 🧭 How the pieces fit

```mermaid
flowchart LR
    subgraph inputs [Inputs]
        S[Chat threads]
        P[Pull requests]
        D[Docs and TDDs]
        M[Meeting notes]
        C[Claude sessions]
    end

    subgraph root ["$WIKI_ROOT"]
        direction TB
        CL[CLAUDE.md<br/>schema]
        W[wiki/<br/>projects · repos · decisions · people]
        SRC[sources/<br/>immutable snapshots]
        LOG[log.md<br/>append-only]
    end

    subgraph outputs [What you read]
        NOW[now.md<br/>priority brief]
        LOC[locators.md<br/>where is X]
        INB[inbox.md<br/>morning triage]
    end

    inputs -->|wiki-nightly| root
    D -->|wiki-ingest| root
    root --> NOW
    root --> LOC
    root --> INB
    INB -->|wiki-inbox| W
    Q((You)) -->|wiki-query| root
    B[wiki-bootstrap] -.->|first run only| root
```

- **Read:** ask a question and `wiki-query` answers from the pages. "What should I work on" goes to `now.md`, and "where is X" goes to `locators.md`.
- **Write:** a new doc arrives and `wiki-ingest` snapshots it and updates the pages it touches.
- **Daily:** the nightly task runs, and you triage `inbox.md` in the morning.
- **Once:** `wiki-bootstrap` stands the wiki up from your existing docs.

## 🚀 Quick start

See [INSTALL.md](INSTALL.md) for the full steps.

1. Pick a `$WIKI_ROOT` directory.
2. Copy the skills and the scheduled task into Claude Code's config folders.
3. Copy `templates/CLAUDE.md.tmpl` to `$WIKI_ROOT/CLAUDE.md` and replace the Configuration block.
4. Run `/wiki-bootstrap` pointed at your existing docs.

```bash
python3 scripts/lint.py                    # broken links, bad frontmatter, index drift
python3 scripts/build_locators.py          # rebuild the "where is X" registry
python3 scripts/check_volatile.py <page>   # which PR/CI claims on a page are stale
python3 scripts/read_report.py --unread    # pages nobody has opened (needs 4 weeks of reads)
python3 scripts/eval_runs.py compare       # /wiki-eval: which questions flipped since the last run
python3 bench/run.py                       # score the scripts themselves; see bench/README.md
```

<details>
<summary><b>Configuration shortcut</b></summary>

`templates/CLAUDE.md.tmpl` keeps an example Configuration block (pods, channels,
repos, manager structure) inside a `<details>` block near the bottom. Names are
placeholders such as `<PERSON_NAME>`, and the structure is a generic org shape:
several pods, parallel manager tracks, a channel list and a repo list. Swap in
your own pods, channels, repos, names, channel IDs and Slack ID, then delete the
`<details>` wrapper. It takes about 10 minutes.

</details>

<details>
<summary><b>Optional: semantic search with QMD</b></summary>

For a large `sources/` folder, the kit can use [QMD](https://github.com/tobi/qmd)
(local hybrid BM25, vector and LLM rerank, exposed as an MCP server) as a search
layer over `sources/`. It improves `wiki-query`'s source drill-down and avoids
the symlink problem. Without it, the skills fall back to `grep -R`. See INSTALL.md,
"Optional: QMD semantic search".

</details>

## 📦 What's in here

### Skills

| Skill | Purpose | Trigger |
|---|---|---|
| `wiki-bootstrap` | Stand up a new wiki in an empty folder; idempotent BFS over the page link graph. `SETUP.md` covers a fresh machine | `/wiki-bootstrap` (typed only) |
| `wiki-ingest` | Snapshot one source (Confluence, Drive, local file, pasted text) and update the pages it touches | `/wiki-ingest <url>` |
| `wiki-query` | Answer from the wiki, with the sensitivity gate; routes priorities to `now.md` and "where is X" to `locators.md` | `/wiki-query <q>` |
| `wiki-inbox` | Triage the nightly's inbox item by item | `/wiki-inbox` |
| `wiki-capture` | Turn recent Claude Code sessions into artifact locators on project pages, from digests only | nightly PASS 2c, or `/wiki-capture` |
| `wiki-eval` | Held-out eval: fresh read-only agents answer your question set, graded on accuracy, page hit and the sensitivity gate | `/wiki-eval` (typed only) |

### Nightly and templates

| Piece | Purpose |
|---|---|
| `scheduled-tasks/wiki-nightly/` | The weekday task: chat distill, announcement sweep, PR ingest, meeting notes, session capture, drift check, calendar lookahead, volatile refresh, `now.md`, locators, inbox |
| `templates/CLAUDE.md.tmpl` | The wiki schema: hard rules, page templates, workflows |
| `templates/slack-channels.md.tmpl` | Channel rules the nightly scans and appends to; lives at `wiki/meta/slack-channels.md` |

### Tuning the kit

| Piece | Purpose |
|---|---|
| `evals/` | A fictional fixture wiki, 28 questions with regex keys (22 train, 6 holdout), a headless runner and a grader with no LLM, for scoring a change to `wiki-query` or the schema in minutes. `evals/LEDGER.md` records every change tried. See [evals/README.md](evals/README.md) |

<details>
<summary><b>Scripts and hook</b></summary>

| Piece | Purpose | Run |
|---|---|---|
| `scripts/lint.py` | Close-out validator: broken `../sources` links, dangling `[[wikilinks]]`, bad frontmatter, index drift, history splits, empty pages, duplicate slugs, people pages off the allowlist | every write op |
| `scripts/build_locators.py` | Generates `wiki/locators.md`. Optional config in `$WIKI_ROOT/locators.config.json` | nightly, or by hand |
| `scripts/check_volatile.py` | Checks a page's PR and CI claims against GitHub in batched GraphQL calls. Copy `volatile_repos.example.json` to `volatile_repos.json` first. Test: `python3 tests/volatile/run.py` | `python3 scripts/check_volatile.py <page>` |
| `scripts/capture_sessions.py` | Builds the session digest that `wiki-capture` reads; drops sensitive sessions | called by `wiki-capture` |
| `scripts/inbox_items.py` | Inbox items with stable ids, ages and auto-close rules | called by the nightly |
| `scripts/processed_state.py`, `run_tokens.py` | Dedup state rebuilt from the log; per-run token line. See `docs/upgrades/cost.md` | called by the nightly |
| `scripts/archive_log.py` | Moves log entries older than 90 days to `log-archive/` | by hand |
| `hooks/wiki-readlog/` | Optional PostToolUse hook that logs every wiki path a session reads to `state/reads.jsonl`. See [docs/upgrades/readlog.md](docs/upgrades/readlog.md) | `settings.json` |
| `scripts/read_report.py` | Weekly reads per page and session kind; `--unread` lists pages nobody opened | by hand |
| `scripts/eval_runs.py` | Compares `/wiki-eval` runs question by question from `wiki/eval/runs.jsonl`: flips, a sign test, flaky questions | after `/wiki-eval` |
| `bench/run.py` | Deterministic score for the scripts (privacy gate, volatile claims, locators, lint) on fictional fixtures, dev and holdout splits. See [bench/README.md](bench/README.md) | every change; CI |

</details>

## 🏛️ Architecture notes

[ARCHITECTURE.md](ARCHITECTURE.md) covers the design choices: the idempotency
model (log tail plus two state files), sensitivity gating (hard rules #5 and #6),
source-drift detection and the impact-filtered announcement sweep. Read it before
you change anything.

## 📊 Provenance

Built and used daily in a real work wiki for six months. The
[60-day review](docs/reviews/2026-11-effectiveness-review.md) measured it: 22% of
interactive sessions read the wiki, and the held-out eval scored 16/16. Each
upgrade since then has a backtest and a findings doc in
[`docs/upgrades/`](docs/upgrades/).

## License

Personal share. Treat it as MIT-equivalent for your own use.
