# Index

> Catalog of every wiki page with a one-line gloss. Read this first.

## Brief
- [now](now.md) — priority brief, generated 2026-12-17.

## Projects
- [[route-planner]] — In-development; turn-by-turn route planning on vector tiles. Blocked on the map-tile vendor contract.
- [[route-planner.history]] — Dated status entries for route-planner, newest first.
- [[offline-sync]] — Shipped 2026-10; offline edits sync when the device reconnects.
- [[alerts-v2]] — Planning; rule-based delay alerts for drivers. Spec in review.
- [[billing-export]] — Paused 2026-12-01; CSV and Parquet invoice exports for finance.

## Repos
- [[beacon-api]] — Beacon backend (Go): routing, sync, alerts endpoints.
- [[beacon-web]] — Beacon web app (TypeScript): map UI and settings.

## Concepts
- [[beacon-team-structure]] — Pods, leads and who works on what.
- [[vector-tiles]] — How Beacon renders maps from vector tiles.

## Decisions
- [[2026-10-28-route-planner-vector-tiles]] — 2026-10-28: vector tiles chosen over raster for route-planner.
- [[2026-11-12-offline-sync-crdt]] — 2026-11-12: keep last-writer-wins for offline-sync; CRDTs deferred.
- [[2026-12-01-pause-billing-export]] — 2026-12-01: billing-export paused; Ledger staff moved to route-planner.

## People
- [[mira-chen]] — Lead, Wayfinding pod.
- [[jon-okafor]] — Lead, Ledger pod.
- [[allowlist]] — Who may have a people page.

## Meta
- [[locators]] — Generated registry of where specs, recordings and results live.
- [[slack-channels]] — Channels the nightly scans.
