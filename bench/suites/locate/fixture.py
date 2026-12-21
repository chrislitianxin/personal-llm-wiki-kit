"""Builds the locate suite's fixture: a fictional home folder with a wiki, a docs
tree, demo recordings and a test workspace. Every name is made up.

Each file is (path relative to HOME, days before 2026-12-15, text). The shapes copy
the misses in docs/upgrades/locators.md and docs/upgrades/capture.md: a folder
past the 25-doc cap, docs deeper than 4 levels, typed docs under skipped folder
names (reference/, evidence/), docs typed only by their title, recordings with
generic file names, and project pages that link out.
"""
import json
import os
import time

BASE = time.mktime((2026, 12, 15, 12, 0, 0, 0, 0, -1))
D = "dev/acme/docs"


def md(title, body="Notes."):
    return f"# {title}\n\n{body}\n"


FILES = [
    # wiki
    ("wiki/CLAUDE.md", 60, md("Wiki schema")),
    ("wiki/index.md", 60, md("Index")),
    ("wiki/wiki/people/allowlist.md", 60, "# People allowlist\n\n## Active\n\n- U01 dana-reyes \"Dana Reyes\" — EM\n"),
    ("wiki/wiki/projects/offline-sync.md", 30, "---\nslug: offline-sync\ntype: project\n---\n# Offline sync\n\n"
     "Design review notes in [Offline sync review](https://acme.atlassian.net/wiki/spaces/ENG/pages/111/Offline+sync+review).\n"),
    ("wiki/wiki/projects/route-planner.md", 30, "---\nslug: route-planner\ntype: project\n---\n# Route planner\n\n"
     "Mocks: [Route planner mocks](https://www.figma.com/file/AbC123/Route-planner-mocks).\n"),
    ("wiki/wiki/projects/alerts-v2.md", 30, "---\nslug: alerts-v2\ntype: project\n---\n# Alerts v2\n"),
    ("wiki/wiki/projects/billing-migration.md", 30, "---\nslug: billing-migration\ntype: project\n---\n# Billing migration\n"),
    ("wiki/wiki/projects/search-relevance.md", 30, "---\nslug: search-relevance\ntype: project\n---\n# Search relevance\n"),
    ("wiki/wiki/projects/ledger-export.md", 30, "---\nslug: ledger-export\ntype: project\n---\n# Ledger export\n"),
    # docs: offline-sync, the plain case
    (f"{D}/offline-sync/design.md", 40, md("Offline sync design")),
    (f"{D}/offline-sync/spec.md", 41, md("Offline sync spec")),
    (f"{D}/offline-sync/bench/results.md", 20, md("Offline sync benchmark results")),
    (f"{D}/offline-sync/proposals/conflict-resolution.md", 25, md("Conflict resolution RFC")),
    (f"{D}/offline-sync/proposals/queue-compaction.md", 24, md("Queue compaction proposal")),
    # docs: route-planner, 30 newer typed docs push older ones past the cap
    *[(f"{D}/route-planner/rfcs/rfc-{i:03d}-plan.md", 5 + i, md(f"Route planner RFC {i:03d} plan")) for i in range(1, 31)],
    (f"{D}/route-planner/specs/eta-spec.md", 90, md("ETA prediction spec")),
    (f"{D}/route-planner/specs/traffic-feed-spec.md", 95, md("Traffic feed spec")),
    # docs: billing-migration, deeper than four folders
    (f"{D}/billing-migration/2026/q4/cutover/plan/cutover-plan.md", 15, md("Billing cutover plan")),
    (f"{D}/billing-migration/2026/q4/cutover/plan/rollback/rollback-runbook.md", 14, md("Billing rollback runbook")),
    (f"{D}/billing-migration/README.md", 50, md("Billing migration")),
    # docs: search-relevance, typed docs under skipped folder names
    (f"{D}/search-relevance/reference/ranking-spec.md", 35, md("Ranking spec")),
    (f"{D}/search-relevance/evidence/ab-test-results.md", 33, md("A/B test results")),
    (f"{D}/search-relevance/overview.md", 36, md("Search relevance overview")),
    # docs: ledger-export, typed only by the title inside
    (f"{D}/ledger-export/drafts/csv-columns.md", 12, md("Ledger export TDD: CSV columns")),
    (f"{D}/ledger-export/drafts/s3-layout.md", 11, md("S3 layout design")),
    (f"{D}/ledger-export/README.md", 40, md("Ledger export")),
    # docs: alerts-v2, a demo recording inside the docs folder
    (f"{D}/alerts-v2/test-strategy.md", 22, md("Alerts v2 test strategy")),
    (f"{D}/alerts-v2/demo/alerts-demo.mp4", 10, ""),
    # recordings in ~/Movies
    ("Movies/demo-recording/route-planner-reroute.mp4", 8, ""),
    ("Movies/demo-recording/2026-12-01 14-03-22.mov", 14, ""),
    ("Movies/demo-recording/2026-12-01 14-03-22.video.json", 14, json.dumps({"title": "Offline sync airplane-mode demo"})),
    ("Movies/demo-recording/2026-12-09 09-12-40.mov", 6, ""),
    ("Movies/demo-recording/2026-12-09 09-12-40.video.json", 6, json.dumps({"title": "Ledger export download demo"})),
    # test workspace
    ("dev/acme/test-workspace/test-strategies/alerts-v2-escalation.md", 21, md("Alerts v2 escalation test strategy")),
    ("dev/acme/test-workspace/test-runs/alerts-v2/run-7/REPORT.md", 9, md("Alerts v2 run 7 report")),
]

CONFIG = {
    "docs_root": "~/" + D,
    "video_dirs": ["~/Movies/demo-recording"],
    "results_roots": [{"path": "~/dev/acme/test-workspace", "label": "test-workspace",
                       "subdirs": {"test-strategies": "test-strategy", "test-runs": "test-results"}}],
    "aliases": [["alerts-v2", "alerts"], ["ledger-export", "ledger"], ["offline-sync", "offline|airplane"],
                ["route-planner", "route|reroute"]],
}


def build(home):
    for rel, days, text in FILES:
        p = os.path.join(home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        t = BASE - days * 86400
        os.utime(p, (t, t))
    with open(os.path.join(home, "wiki", "locators.config.json"), "w") as fh:
        json.dump(CONFIG, fh)
    os.makedirs(os.path.join(home, ".claude", "projects"), exist_ok=True)
    return os.path.join(home, "wiki")
