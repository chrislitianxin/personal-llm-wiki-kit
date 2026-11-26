#!/usr/bin/env python3
"""
gapscan.py — the deterministic frontier/state computation for wiki-bootstrap.

Walks a wiki and emits a machine-readable FRONTIER report: what's missing, thin,
stale, orphaned, or dangling, plus which sources are still unprocessed. The
bootstrap workflow consumes this to decide what to draft/fix next, and the gap
count per pass is the convergence signal (a clean report ⇒ converged).

This is intentionally deterministic and side-effect-light: it computes state from
the filesystem + the existing .wiki-source-hashes.json + log.md (no NEW state
file — the report itself is transient, written under scratch/). Contradiction
detection is deliberately left to the LLM verifier pass; gapscan covers what code
can reliably compute.

Usage:
    python gapscan.py --target <wiki-root> [--out <path>] [--stale-days 30]

Writes the report to <target>/scratch/frontier-<ts>.json (and a stable
frontier-latest.json) and prints it to stdout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]")
SECTION_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)
SOURCE_EXTS = {".md", ".txt", ".markdown"}
PAGE_DIRS = ["projects", "repos", "concepts", "decisions", "people"]
NON_PAGE_FILES = {"allowlist.md", "contacts.jsonl", "README.md"}
# docs/ subdirs that are not projects — don't propose project pages for these
NON_PROJECT_DOCS_DIRS = {"eval", "meta", "assets", "images", "img", "archive", "templates", "drafts", "tmp"}

# Verbatim phrases from the page templates — their presence means a stub was
# created but never filled in.
PLACEHOLDER_MARKERS = [
    "2-3 sentences. The user-facing pitch",
    "Where it is right now. One paragraph",
    "One paragraph. Why this repo exists",
    "The thing being described. Plain English",
    "Bullet list of what's in/out",
    "One sentence. The decision itself",
    "How they communicate. Length preferences",
    "What was being decided and why now",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def split_frontmatter(text: str) -> tuple[dict, str]:
    """Parse simple `key: value` frontmatter between leading --- fences."""
    fm: dict = {}
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            raw = text[3:end].strip("\n")
            body = text[end + 4 :]
            for line in raw.splitlines():
                if ":" in line and not line.lstrip().startswith("#"):
                    k, _, v = line.partition(":")
                    fm[k.strip()] = v.strip()
    return fm, body


def section_bodies(body: str) -> dict[str, str]:
    """Map each `## Heading` to the text beneath it (until the next ## or EOF)."""
    out: dict[str, str] = {}
    matches = list(SECTION_RE.finditer(body))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        out[m.group(1).strip()] = body[start:end].strip()
    return out


def is_empty_section(text: str) -> bool:
    s = text.strip()
    return s == "" or s in {"...", "-", "- ...", "TBD", "_(none yet)_"} or len(s) < 12


def parse_days(updated: str) -> int | None:
    """Days since `updated:` (YYYY-MM-DD), or None if unparseable."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", updated or "")
    if not m:
        return None
    try:
        d = datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - d).days


def edit_distance(a: str, b: str) -> int:
    """Levenshtein distance, with an early-out — we only care about small distances."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 99
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def near_existing(slug: str, existing: set) -> str | None:
    """An existing slug that's a likely variant of `slug` (singular/plural, hyphenation,
    small typo), or None. Used so we propose a NEW page only when no near-duplicate exists —
    e.g. 'campaign-mutations-skill-v2' vs an existing 'campaign-mutation-skill-v2'."""
    if len(slug) < 5:  # too short to fuzzy-match safely
        return None
    for e in existing:
        if e != slug and edit_distance(slug, e) <= 2:
            return e
    return None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _flatten_pairs(pairs: dict) -> dict:
    """ADR-003 'pairs' map {'<page> | <source>': {source, sha256, ...}} → {source: sha256}.
    The source content-hash is the same across pages that cite it, so collapsing by source
    is exactly the {source_path: sha} baseline scan_sources compares against."""
    out = {}
    for v in pairs.values():
        if isinstance(v, dict) and isinstance(v.get("source"), str) and isinstance(v.get("sha256"), str):
            out[v["source"]] = v["sha256"]
    return out


def load_hashes(path: Path) -> dict:
    """Load the source-hash baseline tolerantly, returning {source_path: sha}.

    Handles both wiki-bootstrap's own flat dict and the ADR-003 cron baseline
    (a list of [key, value] pairs with a 'pairs' map keyed by 'page | source').
    Anything unrecognized degrades to {} ('nothing processed yet') instead of crashing.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text() or "{}")
    except json.JSONDecodeError:
        return {}
    top: dict = {}
    if isinstance(data, dict):
        top = data
    elif isinstance(data, list):
        for it in data:  # [key, value] pairs (Object.entries style)
            if isinstance(it, (list, tuple)) and len(it) == 2:
                top[it[0]] = it[1]
    else:
        return {}
    if isinstance(top.get("pairs"), dict):  # ADR-003 shape
        return _flatten_pairs(top["pairs"])
    return {k: v for k, v in top.items() if isinstance(v, str)}  # flat {source: sha}


def collect_pages(wiki_dir: Path) -> dict[str, dict]:
    """slug -> {path, type, fm, body, sections} for every real page."""
    pages: dict[str, dict] = {}
    for sub in PAGE_DIRS:
        d = wiki_dir / sub
        if not d.is_dir():
            continue
        for p in d.glob("*.md"):
            if p.name in NON_PAGE_FILES:
                continue
            text = p.read_text(errors="replace")
            fm, body = split_frontmatter(text)
            pages[p.stem] = {
                "path": str(p.relative_to(wiki_dir.parent)),
                "type": sub.rstrip("s"),
                "fm": fm,
                "body": body,
                "sections": section_bodies(body),
            }
    return pages


def scan_sources(target: Path, hashes: dict) -> tuple[list, list]:
    """Return (processed, unprocessed) source identifiers vs the hash baseline."""
    processed, unprocessed = [], []
    src = target / "sources"
    if not src.exists():
        return processed, unprocessed
    for root, _, files in os.walk(src, followlinks=True):
        for fn in files:
            fp = Path(root) / fn
            if fp.suffix.lower() not in SOURCE_EXTS:
                continue
            try:
                # Relative to target WITHOUT resolving — sources/docs is often a
                # symlink, and resolving would escape the wiki root.
                rel = str(fp.relative_to(target))
            except ValueError:
                rel = str(fp)
            digest = sha256(fp)
            ident = f"{rel}@{digest[:12]}"
            if hashes.get(rel) == digest:
                processed.append(ident)
            else:
                unprocessed.append(ident)
    return processed, unprocessed


def parse_allowlist_candidates(wiki_dir: Path) -> list[str]:
    p = wiki_dir / "people" / "allowlist.md"
    if not p.exists():
        return []
    text = p.read_text(errors="replace")
    m = re.search(r"##\s+Candidates(.*)", text, re.DOTALL)
    if not m:
        return []
    return [
        line.strip("- ").strip()
        for line in m.group(1).splitlines()
        if line.strip().startswith("- ")
    ]


def collect_people_handles(wiki_dir: Path) -> set:
    """Person handles known to the wiki — from people/*.md filenames, kebab tokens in
    allowlist.md (a people-only file, incl. Candidates), and handle/slug fields in
    contacts.jsonl. Used so dangling [[person]] links are NOT misclassified as missing
    concept pages: people are allowlist-gated and never auto-created (hard rule #5)."""
    handles: set = set()
    pd = wiki_dir / "people"
    if not pd.is_dir():
        return handles
    for p in pd.glob("*.md"):
        if p.name not in NON_PAGE_FILES:
            handles.add(p.stem)
    allow = pd / "allowlist.md"
    if allow.exists():
        handles.update(re.findall(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+", allow.read_text(errors="replace")))
    contacts = pd / "contacts.jsonl"
    if contacts.exists():
        for line in contacts.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            for key in ("handle", "slug"):
                if isinstance(obj.get(key), str) and obj[key]:
                    handles.add(obj[key])
    return handles


def main() -> int:
    ap = argparse.ArgumentParser(description="Compute the wiki gap frontier.")
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", help="Explicit output path (default: scratch/frontier-<ts>.json).")
    ap.add_argument("--stale-days", type=int, default=30)
    ap.add_argument(
        "--no-write",
        action="store_true",
        help="Read-only: print the frontier to stdout and write NOTHING (safe to analyze an existing wiki).",
    )
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    wiki_dir = target / "wiki"
    if not wiki_dir.is_dir():
        print(f"error: no wiki/ under {target} — run scaffold.py first", file=sys.stderr)
        return 2

    hashes = load_hashes(target / ".wiki-source-hashes.json")

    pages = collect_pages(wiki_dir)
    slugs = set(pages)
    people_handles = collect_people_handles(wiki_dir)

    # Inbound link counts + all referenced targets.
    inbound: dict[str, int] = {s: 0 for s in slugs}
    referenced: dict[str, set] = {}
    for slug, page in pages.items():
        for tgt in LINK_RE.findall(page["body"]):
            tgt = tgt.strip()
            referenced.setdefault(tgt, set()).add(slug)
            if tgt in inbound:
                inbound[tgt] += 1

    # --- thin ---
    thin = []
    for slug, page in pages.items():
        if page["type"] == "person":
            continue  # people pages are hand-authored / gated, not auto-thin-fixed
        empties = [h for h, b in page["sections"].items() if is_empty_section(b)]
        has_marker = any(mk in page["body"] for mk in PLACEHOLDER_MARKERS)
        if has_marker or len(empties) >= 2 or len(page["body"].strip()) < 200:
            reason = []
            if has_marker:
                reason.append("unfilled template placeholders")
            if empties:
                reason.append(f"{len(empties)} empty sections: {', '.join(empties[:4])}")
            if len(page["body"].strip()) < 200:
                reason.append("very short body")
            thin.append({"path": page["path"], "slug": slug, "reason": "; ".join(reason)})

    # --- stale ---
    stale = []
    for slug, page in pages.items():
        days = parse_days(page["fm"].get("updated", ""))
        if days is not None and days > args.stale_days:
            stale.append(
                {"path": page["path"], "slug": slug, "updated": page["fm"].get("updated"), "days": days}
            )

    # --- orphans (no inbound links; index/people excluded) ---
    # Decisions (ADRs) and people are naturally terminal nodes — excluding them keeps
    # orphan-flagging focused on projects/repos/concepts that genuinely lack inbound links.
    orphans = [
        {"path": pages[s]["path"], "slug": s}
        for s in slugs
        if inbound.get(s, 0) == 0 and pages[s]["type"] not in ("person", "decision")
    ]

    # --- dangling links + missing-concept candidates ---
    dangling, missing, slug_mismatches = [], [], []
    for tgt, refs in referenced.items():
        if tgt in slugs:
            continue
        is_person = tgt in people_handles
        # date-prefixed targets are decisions; people are allowlist-gated (never a concept).
        dangling.append(
            {"slug": tgt, "referenced_by": sorted(refs), "count": len(refs), "is_person": is_person}
        )
        if len(refs) >= 3 and not is_person and not re.match(r"\d{4}-\d{2}-\d{2}", tgt):
            near = near_existing(tgt, slugs)
            if near:  # a near-variant page already exists — don't propose a duplicate
                slug_mismatches.append(
                    {"candidate": tgt, "existing": near, "kind": "concept-link", "count": len(refs)}
                )
            else:
                missing.append(
                    {
                        "type": "concept",
                        "slug": tgt,
                        "reason": f"referenced by {len(refs)} pages, no page",
                        "referenced_by": sorted(refs),
                    }
                )

    # --- missing projects: a sources/docs/<slug> dir with no project page ---
    docs = target / "sources" / "docs"
    if docs.exists():
        for child in sorted(docs.iterdir() if docs.is_dir() else []):
            # skip hidden config dirs and known non-project doc folders (eval, meta, ...)
            if child.name.startswith(".") or child.name in NON_PROJECT_DOCS_DIRS:
                continue
            if not (child.is_dir() and child.name not in slugs):
                continue
            near = near_existing(child.name, slugs)
            if near:  # e.g. docs 'campaign-mutations-skill-v2' vs page 'campaign-mutation-skill-v2'
                slug_mismatches.append(
                    {"candidate": child.name, "existing": near, "kind": "project-docs-dir"}
                )
                continue
            files = [
                str(f.relative_to(target))  # no resolve(): docs/ may be a symlink
                for f in child.rglob("*")
                if f.is_file() and f.suffix.lower() in SOURCE_EXTS
            ][:10]
            missing.append(
                {
                    "type": "project",
                    "slug": child.name,
                    "reason": f"sources/docs/{child.name} has no project page",
                    "sources": files,
                }
            )

    processed, unprocessed = scan_sources(target, hashes)

    sensitivity_high = [
        pages[s]["path"] for s in slugs if pages[s]["fm"].get("sensitivity") == "high"
    ]

    report = {
        "wiki_root": str(target),
        "schema_version": 1,
        "generated": utc_now(),
        "existing_slugs": sorted(slugs),
        "metrics": {
            "pages_total": len(pages),
            "thin": len(thin),
            "orphans": len(orphans),
            "stale": len(stale),
            "dangling_links": len(dangling),
            "missing": len(missing),
            "slug_mismatches": len(slug_mismatches),
            "unprocessed_sources": len(unprocessed),
        },
        "frontier": {
            "missing": missing,
            "thin": thin,
            "stale": stale,
            "dangling_links": dangling,
            "orphans": orphans,
            "slug_mismatches": slug_mismatches,
        },
        "processed_sources": processed,
        "unprocessed_sources": unprocessed,
        "gated": {
            "people_candidates": parse_allowlist_candidates(wiki_dir),
            "sensitivity_high_pages": sensitivity_high,
        },
    }

    payload = json.dumps(report, indent=2)
    if not args.no_write:
        out = (
            Path(args.out).expanduser()
            if args.out
            else target / "scratch" / f"frontier-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload)
        (target / "scratch" / "frontier-latest.json").write_text(payload)

    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
