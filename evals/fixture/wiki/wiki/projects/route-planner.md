---
slug: route-planner
status: in-development
owner: Sam Rivera
team: Beacon
started: 2026-09
shipped:
related_repos: [beacon-api, beacon-web]
related_concepts: [vector-tiles]
history: route-planner.history
sources:
  - sources/docs/route-planner/design.md
updated: 2026-12-10
---

# Route Planner

> In-development; turn-by-turn route planning on vector tiles. Blocked on the map-tile vendor contract.

## What it is
Drivers get a planned route with turn-by-turn steps, drawn on [[vector-tiles]].

## Status
As of 2026-12-10. Tile fetcher merged (beacon-api#412). The turn list UI is beacon-web#88, open and in review (as of 2026-12-10). The blocker is the map-tile vendor contract with Tessellate: the legal redline went out 2026-12-03 and has no reply yet. Ledger pod engineers joined on 2026-12-01 ([[2026-12-01-pause-billing-export]]). Dated entries are in [[route-planner.history]].

## Key decisions
- 2026-10-28: vector tiles over raster — see [[2026-10-28-route-planner-vector-tiles]]

## Open questions
- Does the Tessellate contract allow offline tile caching?

## People
- [[mira-chen]] (pod lead)

## Artifacts
- 2026-12-05 benchmark: tile fetch latency — `<WS>/docs/route-planner/bench/tile-latency-2026-12-05.md`

## Sources
- [design](../../sources/docs/route-planner/design.md)
