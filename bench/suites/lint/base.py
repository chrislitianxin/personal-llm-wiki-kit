"""A small clean wiki (fictional): lint.py must report nothing on it.

Cases in cases.jsonl apply file operations on top of this base. Paths are relative
to the wiki root.
"""
PROJECT = """---
slug: {slug}
type: project
status: in-development
updated: 2026-12-10
sources:
  - ../../sources/docs/{slug}/design.md
---
# {title}

## Status

Building the sync engine. Owner: [[dana-reyes]]. Decision: [[2026-11-02-queue-choice]].
Design in [design](../../sources/docs/{slug}/design.md).
"""

BASE = {
    "index.md": "# Index\n\n## Projects\n\n- [Offline sync](wiki/projects/offline-sync.md)\n"
                "- [Route planner](wiki/projects/route-planner.md)\n\n## Concepts\n\n"
                "- [Sync protocol](wiki/concepts/sync-protocol.md)\n\n## Repos\n\n"
                "- [sync-server](wiki/repos/sync-server.md)\n",
    "CLAUDE.md": "# Schema\n",
    "log.md": "# Log\n",
    "now.md": "---\ngenerated: 2026-12-15T06:00\ncontributing_pages: [offline-sync, route-planner]\n---\n"
              "# Now\n\n1. Ship [[offline-sync]] phase 2.\n",
    "wiki/projects/offline-sync.md": PROJECT.format(slug="offline-sync", title="Offline sync"),
    "wiki/projects/route-planner.md": PROJECT.format(slug="route-planner", title="Route planner"),
    "wiki/concepts/sync-protocol.md": "---\nslug: sync-protocol\ntype: concept\nupdated: 2026-12-01\n---\n"
                                      "# Sync protocol\n\nUsed by [[offline-sync]].\n",
    "wiki/decisions/2026-11-02-queue-choice.md": "---\nslug: 2026-11-02-queue-choice\ntype: decision\n"
                                                 "updated: 2026-11-02\n---\n# Queue choice\n\nFor [[offline-sync]].\n",
    "wiki/people/allowlist.md": "# People allowlist\n\n## Active\n\n- U01 dana-reyes \"Dana Reyes\" — EM\n"
                                "- U02 priya-nair \"Priya Nair\" — engineer\n\n## Candidates\n\n",
    "wiki/people/dana-reyes.md": "---\nslug: dana-reyes\ntype: person\nsensitivity: high\n"
                                 "relationship_tier: cordial\nupdated: 2026-12-01\n---\n# Dana Reyes\n\nEM.\n",
    "wiki/repos/sync-server.md": "---\nrepo: sync-server\nlanguage: go\npurpose: sync backend\nrelated_projects: [offline-sync]\n"
                                 "worktrees: []\nupdated: 2026-12-01\n---\n# sync-server\n\nBackend for [[offline-sync]].\n",
    "wiki/meta/slack-channels.md": "---\nslug: slack-channels\ntype: meta\nupdated: 2026-12-01\n---\n# Channels\n",
    "sources/docs/offline-sync/design.md": "# Offline sync design\n",
    "sources/docs/route-planner/design.md": "# Route planner design\n",
    "sources/meetings/2026-11-01 Design sync.md": "# Design sync notes\n",
}
