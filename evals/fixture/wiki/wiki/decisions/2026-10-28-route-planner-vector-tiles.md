---
date: 2026-10-28
slug: route-planner-vector-tiles
projects: [route-planner]
people: [mira-chen]
sources:
  - sources/docs/route-planner/design.md
updated: 2026-10-28
---

# Vector tiles for route-planner

> 2026-10-28: vector tiles chosen over raster for route-planner.

## Decision
Use vector tiles, not raster tiles, for [[route-planner]].

## Options considered
- A: raster tiles from the current provider
- B: vector tiles from Tessellate

## Why this option
Vector tiles are about 60% smaller over the wire, which matters on driver data plans, and restyling (night mode, route highlight) needs no re-render on the server.

## Consequences
Needs a new vendor contract with Tessellate.
