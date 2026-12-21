#!/usr/bin/env python3
"""
Wiki consistency linter — the close-out gate for the personal-llm-wiki-kit.

Catches the mechanical failure modes that recur when an LLM maintains a wiki:
broken `../sources` links, dangling `[[wikilinks]]`, invalid frontmatter enums,
index drift, schema-v2 history splits, empty pages, missing or unclosed frontmatter,
a `slug:` that disagrees with the file name, an invalid `updated:` date, two pages
sharing a slug, and people pages for handles not on the allowlist (hard rule 5). Wire it into the ingest / distill /
bootstrap close-out (see CLAUDE.md "Maintenance hygiene") so autonomous passes
self-validate.

Usage:
  python3 scripts/lint.py [--wiki-root /path/to/wiki] [--owner <handle>] [--json]

Exit code 0 = clean, 1 = issues found, 2 = no wiki at the given or discovered root.
Without --wiki-root, the root is found by walking up from the cwd, then by
assuming this file sits at <wiki-root>/scripts/lint.py.

Notes:
- Follows symlinks (sources/docs/ is typically a symlink — the `grep -r` gotcha
  that produces false negatives; this walker uses followlinks=True).
- `--owner` marks the wiki owner's handle as link-exempt ONLY if you choose to
  give the owner a people page. The recommended convention is the opposite —
  owner = plain text, no page — in which case omit `--owner` so a live
  `[[owner]]` link gets flagged. Examples inside backticks are always skipped.
"""
import os, re, sys, json, argparse
from urllib.parse import quote, unquote

STATUS_ENUM = {"planning", "in-development", "shipped", "paused", "archived"}
TIER_ENUM = {"close-ally", "friendly-collaborator", "cordial", "watch"}
PAGE_DIRS = ("projects", "repos", "concepts", "people", "decisions", "meta")
# Page types with a frontmatter template in CLAUDE.md: each page needs a closed block with slug and updated.
FM_DIRS = ("projects", "repos", "concepts", "people", "decisions")
# Files in a page folder that are not pages: the allowlist and folder READMEs.
NON_PAGE_FILES = ("allowlist.md", "README.md")
DATE_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")

def is_wiki_root(d):
    return os.path.isdir(os.path.join(d, "wiki")) and os.path.isfile(os.path.join(d, "index.md"))

def find_wiki_root(start):
    cur = os.path.abspath(start)
    while cur != "/":
        if is_wiki_root(cur):
            return cur
        cur = os.path.dirname(cur)
    installed = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return installed if is_wiki_root(installed) else None

def read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()

def split_frontmatter(text):
    if text.startswith("---"):
        m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
        if m:
            return m.group(1), text[m.end():]
    return "", text

def page_slugs(root):
    slugs = set()
    for d in PAGE_DIRS:
        dd = os.path.join(root, "wiki", d)
        if os.path.isdir(dd):
            slugs |= {fn[:-3] for fn in os.listdir(dd) if fn.endswith(".md")}
    return slugs

def allowlisted_handles(root):
    """Handles on the people allowlist — a wikilink to one is valid even with no page."""
    p = os.path.join(root, "wiki", "people", "allowlist.md")
    if not os.path.isfile(p):
        return set()
    handles = set()
    for line in read(p).split("## Candidates")[0].splitlines():
        # Same line format as capture_sessions.ALLOWLIST_LINE: any id, or none, before the handle.
        m = re.match(r'^\s*[-*]\s+(?:(\S+)\s+)?([a-z][\w.@-]*)\s+"([^"]+)"', line)
        if m:
            handles.add(m.group(2))
    return handles

def history_slug(value):
    v = value.strip().strip("\"'")
    v = v.rsplit("/", 1)[-1]
    return v[:-3] if v.endswith(".md") else v

def blank_fences(text):
    """Same text with fenced code blanked out, so offsets still index the original."""
    return re.sub(r"^(```|~~~).*?^\1[^\n]*$",
                  lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.DOTALL | re.MULTILINE)

def section_bodies(text, names):
    heads = list(re.finditer(r"^##[ \t]+(.+?)[ \t]*$", blank_fences(text), re.MULTILINE))
    out = []
    for i, h in enumerate(heads):
        title = h.group(1)
        if any(re.match(rf"{n}\b", title, re.IGNORECASE) for n in names):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            out.append((title, text[h.end():end].strip()))
    return out

def md_files(root):
    out = [os.path.join(root, "index.md")]
    for d in PAGE_DIRS:
        for cur, _, files in os.walk(os.path.join(root, "wiki", d), followlinks=True):
            out += [os.path.join(cur, fn) for fn in files if fn.endswith(".md")]
    return [p for p in out if os.path.isfile(p)]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wiki-root", default=None)
    ap.add_argument("--owner", action="append", default=[],
                    help="owner handle(s) to treat as link-exempt (only if owner has a page)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    root = args.wiki_root or find_wiki_root(os.getcwd())
    if not root or not is_wiki_root(root):
        print(f"error: no wiki found (need wiki/ and index.md); pass --wiki-root. Looked at: {root or os.getcwd()}",
              file=sys.stderr)
        return 2

    slugs = page_slugs(root)
    handles = allowlisted_handles(root)
    valid_link = slugs | handles | set(args.owner)
    issues = []

    rel_link = re.compile(r"\]\(<?(\.\./[^)>]+\.md)>?\)")
    stems = {}
    for d in PAGE_DIRS:
        dd = os.path.join(root, "wiki", d)
        for fn in (os.listdir(dd) if os.path.isdir(dd) else []):
            if fn.endswith(".md") and fn not in NON_PAGE_FILES:
                stems.setdefault(fn[:-3], []).append(f"wiki/{d}/{fn}")
    linked = set()
    wl = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")

    for fp in md_files(root):
        rel = os.path.relpath(fp, root)
        text = read(fp)
        fm, _ = split_frontmatter(text)
        base = os.path.dirname(fp)

        # 0. page hygiene: empty files, frontmatter, the people allowlist (hard rule 5)
        parts = rel.split(os.sep)
        sub = parts[1] if len(parts) > 2 and parts[0] == "wiki" else ""
        name = os.path.basename(fp)
        if not text.strip():
            issues.append(("empty-page", rel, "no content; delete it or write the page"))
            continue
        if sub in FM_DIRS and name not in NON_PAGE_FILES:
            if not fm:
                why = "unclosed --- block" if text.startswith("---") else "no frontmatter block"
                issues.append(("missing-frontmatter", rel, why))
            else:
                # People pages carry name:, not slug:; repo pages carry repo:. Decision files are <date>-<slug>.md.
                key = "(?:slug|repo)" if sub == "repos" else "slug"
                slug_m = re.search(rf"^{key}:[ \t]*[\"']?([^\s\"']+)", fm, re.MULTILINE)
                stem = name[:-3]
                allowed = {stem, re.sub(r"^\d{4}-\d{2}-\d{2}-(?:\d{3}-)?", "", stem)} if sub == "decisions" else {stem}
                if not slug_m:
                    if sub in ("projects", "repos", "concepts"):
                        issues.append(("missing-frontmatter", rel, "repo:" if sub == "repos" else "slug:"))
                elif slug_m.group(1) not in allowed:
                    issues.append(("slug-mismatch", rel, f"{slug_m.group(0).split(':')[0]}: {slug_m.group(1)} but file is {name}"))
                up = re.search(r"^updated:[ \t]*[\"']?([^\s\"']*)", fm, re.MULTILINE)
                if not up:
                    issues.append(("missing-frontmatter", rel, "updated:"))
                elif not DATE_RX.match(up.group(1)):
                    issues.append(("bad-date", rel, f"updated: {up.group(1)}"))
        if sub == "people" and name not in NON_PAGE_FILES and name[:-3] not in handles | set(args.owner):
            issues.append(("people-not-allowlisted", rel, f"{name[:-3]} is not on wiki/people/allowlist.md"))

        # 1. relative markdown links resolve (percent-encoded and <angle> forms too)
        for m in rel_link.finditer(text):
            if not os.path.exists(os.path.normpath(os.path.join(base, unquote(m.group(1))))):
                issues.append(("broken-link", rel, m.group(1)))

        # 2. frontmatter `sources:` list entries resolve
        for sm in re.finditer(r"^\s*-\s+(\.\./\S+)\s*$", fm, re.MULTILINE):
            if not os.path.exists(os.path.normpath(os.path.join(base, sm.group(1)))):
                issues.append(("broken-source", rel, sm.group(1)))

        # 3. wikilinks resolve — skip [[...]] inside backtick code spans (docs examples)
        scan = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
        scan = re.sub(r"`[^`\n]*`", "", scan)
        for m in wl.finditer(scan):
            slug = m.group(1).strip()
            linked.add(slug)
            if slug not in valid_link:
                issues.append(("dangling-wikilink", rel, slug))

        # 4. frontmatter enums
        sm = re.search(r"^status:\s*(\S+)", fm, re.MULTILINE)
        if sm and "/projects/" in fp and sm.group(1) not in STATUS_ENUM:
            issues.append(("bad-status-enum", rel, sm.group(1)))
        tm = re.search(r"^relationship_tier:\s*(\S+)", fm, re.MULTILINE)
        if tm and tm.group(1) not in TIER_ENUM:
            issues.append(("bad-tier-enum", rel, tm.group(1)))

        # 4b. split pages (schema v2) keep Status / Recent activity as current state only
        hm = re.search(r"^history:[ \t]*(\"[^\"\n]*\"|'[^'\n]*'|[^\s#]+)", fm, re.MULTILINE)
        hslug = history_slug(hm.group(1)) if hm else ""
        if hslug:
            if hslug not in slugs:
                issues.append(("missing-history-file", rel, hslug))
            for title, sec in section_bodies(text, ("Status", "Recent activity")):
                if len(sec) > 3000:
                    issues.append(("status-too-long", rel, f"'## {title}' is {len(sec)} chars; move dated entries to {hslug}.md"))

    # 5. index coverage — every project/repo/concept page appears in index.md
    idx = read(os.path.join(root, "index.md")) if os.path.isfile(os.path.join(root, "index.md")) else ""
    idx_targets = {unquote(m.group(1)) for m in re.finditer(r"\]\(<?(wiki/[^)>]+?\.md)>?\)", idx)}
    for d in ("projects", "repos", "concepts"):
        dd = os.path.join(root, "wiki", d)
        if os.path.isdir(dd):
            for fn in sorted(os.listdir(dd)):
                path = f"wiki/{d}/{fn}"
                if fn.endswith(".md") and path not in idx_targets and path not in idx:
                    issues.append(("index-missing", "index.md", f"{d}/{fn[:-3]}"))

    # 5b. wiki/... path links in index.md resolve
    for target in sorted(idx_targets):
        if not os.path.isfile(os.path.join(root, target)):
            issues.append(("broken-link", "index.md", target))

    # 6. now.md (root-level auto-generated priority brief) — targeted checks, skip if absent.
    #    It's a generated artifact (like inbox.md), not swept by md_files(); freshness is the
    #    read-time check's job, so lint only validates structure here.
    now_path = os.path.join(root, "now.md")
    if os.path.isfile(now_path):
        ntext = read(now_path)
        nfm, _ = split_frontmatter(ntext)
        if not re.search(r"^generated:\s*\S", nfm, re.MULTILINE):
            issues.append(("now-missing-frontmatter", "now.md", "generated:"))
        cm = re.search(r"^contributing_pages:\s*\[([^\]]*)\]", nfm, re.MULTILINE)
        if not cm:
            issues.append(("now-missing-frontmatter", "now.md", "contributing_pages:"))
        else:
            for cp in (s.strip() for s in cm.group(1).split(",") if s.strip()):
                if cp not in slugs:
                    issues.append(("now-bad-contributing-page", "now.md", cp))
        # wikilinks resolve (strip code spans, same as the page scan)
        nscan = re.sub(r"```.*?```", "", ntext, flags=re.DOTALL)
        nscan = re.sub(r"`[^`\n]*`", "", nscan)
        for m in wl.finditer(nscan):
            slug = m.group(1).strip()
            linked.add(slug)
            if slug not in valid_link:
                issues.append(("dangling-wikilink", "now.md", slug))
        # relative markdown links resolve (now.md is at root → links are root-relative)
        for m in re.finditer(r"\]\(([^)]+\.md)\)", ntext):
            tgt = m.group(1)
            if tgt.startswith("http"):
                continue
            if not os.path.exists(os.path.normpath(os.path.join(root, tgt))):
                issues.append(("broken-link", "now.md", tgt))

    for stem, paths in sorted(stems.items()):
        if len(paths) > 1 and stem in linked:
            # A page links [[stem]], which cannot say which of these pages it means.
            issues.append(("duplicate-slug", paths[0], f"{stem} is also {', '.join(paths[1:])}"))

    if args.json:
        print(json.dumps([{"kind": k, "file": f, "detail": d} for k, f, d in issues], indent=2))
    elif not issues:
        print(f"✓ wiki lint clean — {len(slugs)} pages, {len(handles)} allowlisted handles, 0 issues")
    else:
        by_kind = {}
        for k, f, d in issues:
            by_kind.setdefault(k, []).append(f"{f}  →  {d}")
        print(f"✗ {len(issues)} issue(s):\n")
        for k in sorted(by_kind):
            print(f"## {k} ({len(by_kind[k])})")
            for line in by_kind[k]:
                print(f"  {line}")
            print()
    return 1 if issues else 0

if __name__ == "__main__":
    sys.exit(main())
