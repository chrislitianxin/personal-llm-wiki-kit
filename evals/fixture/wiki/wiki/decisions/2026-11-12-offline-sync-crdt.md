---
date: 2026-11-12
slug: offline-sync-crdt
projects: [offline-sync]
people: [jon-okafor]
sources: []
updated: 2026-11-12
---

# Keep last-writer-wins for offline-sync

> 2026-11-12: keep last-writer-wins for offline-sync; CRDTs deferred.

## Decision
Keep last-writer-wins; defer CRDTs.

## Why this option
The conflict rate is 0.4%, too low to justify the CRDT rewrite.
