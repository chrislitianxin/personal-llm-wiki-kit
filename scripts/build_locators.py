#!/usr/bin/env python3
"""Build wiki/locators.md: where specs, TDDs, design docs, artifacts, demo
recordings, benchmark reports, test strategies/results and PR snapshots live.

Stdlib only. Idempotent: the output depends only on what is on disk (plus the
caches under ~/.cache/wiki-locators/), and the file is rewritten only when its
body changes.

Usage:
  python3 scripts/build_locators.py                 # write wiki/locators.md
  Paths and project aliases come from $WIKI_ROOT/locators.config.json (see configure()).
  python3 scripts/build_locators.py --as-of 2026-10-15 --json out.json
                                                    # entries that existed then
  python3 scripts/build_locators.py --artifacts-list FILE
                                                    # refresh the claude.ai list cache

The claude.ai artifact list comes from two places:
  1. ~/.cache/wiki-locators/artifacts-list.txt — the text an Artifact
     `action: list, scope: all` call returns. A session with the Artifact tool
     refreshes it; the script cannot call claude.ai itself.
  2. Session transcripts under ~/.claude/projects — every Artifact publish and
     every Claude Docs create, with its URL. Parsed incrementally; per-file
     results are cached in ~/.cache/wiki-locators/transcripts.json.
"""
import argparse, glob, html, json, os, re, subprocess, sys, time
from datetime import datetime

HOME = os.path.expanduser("~")
CACHE = os.environ.get("WIKI_LOCATORS_CACHE") or os.path.join(HOME, ".cache", "wiki-locators")
TRANSCRIPTS = os.path.join(HOME, ".claude", "projects")

DOC_EXT = {".md", ".html", ".pdf", ".docx"}
VIDEO_EXT = {".mp4", ".mov", ".webm"}
SKIP_DIRS = {"node_modules", ".git", "runs", "corpus", "pairs", "raw", "data", "fixtures", "out", "src", "tools",
             "scripts", "replays", "dist", "build", "__pycache__", ".venv", "venv", "assets", "images", "img",
             "screenshots", "shots", "frames", "clips", "logs", "cache", "evidence", "reference"}
TYPED = re.compile(r"(spec|tdd|prd|design|architecture|plan|roadmap|strateg|result|report|verdict|bench|"
                   r"ablation|review|handoff|hand-off|brief|notes|readme|runbook|summary|findings|analysis|"
                   r"decision|proposal|rfc|demo|script|changelog)", re.I)
DOCS_CAP = 25          # doc entries per docs/<folder>, typed + newest first
TICKET = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{2,6}\b")   # Jira-style keys tie files to projects
PR_CAP = 3             # PR snapshots and PR links listed per project

# Set by configure() from $WIKI_ROOT/locators.config.json. Every key is optional:
# {
#   "docs_root": "~/dev/<org>/docs",            default: $WIKI_ROOT/sources/docs, resolved
#   "video_dirs": ["~/Movies/demo-recording"],   folders holding demo recordings (two levels deep)
#   "demo_globs": ["~/dev/*/.demo/*/demo.mp4"],  extra glob patterns for recordings
#   "results_roots": [{"path": "~/dev/<org>/test-workspace", "label": "test-workspace",
#                      "subdirs": {"test-strategies": "test-strategy", "test-runs": "test-results"}}],
#   "skip_dirs": ["bench-runs"],                 more folder names to skip under docs_root
#   "folder_project": {"<docs folder>": "<project slug>"},
#   "aliases": [["<project slug>", "<regex matched against titles and paths>"]]
# }
DOCS, VIDEO_DIRS, DEMO_GLOBS, RESULTS_ROOTS = "", [], [], []
FOLDER_PROJECT, ALIASES = {}, []

def configure(root):
    global DOCS, VIDEO_DIRS, DEMO_GLOBS, RESULTS_ROOTS, FOLDER_PROJECT, ALIASES
    p = os.path.join(root, "locators.config.json")
    cfg = json.load(open(p)) if os.path.isfile(p) else {}
    x = lambda v: os.path.expanduser(v)
    DOCS = x(cfg.get("docs_root") or os.path.realpath(os.path.join(root, "sources", "docs")))
    VIDEO_DIRS = [x(d) for d in cfg.get("video_dirs", [os.path.join(HOME, "Movies")])]
    DEMO_GLOBS = [x(g) for g in cfg.get("demo_globs", [])]
    RESULTS_ROOTS = [dict(r, path=x(r["path"])) for r in cfg.get("results_roots", [])]
    SKIP_DIRS.update(cfg.get("skip_dirs", []))
    FOLDER_PROJECT = cfg.get("folder_project", {})
    ALIASES = [tuple(a) for a in cfg.get("aliases", [])]

def iso(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

def born(path):
    st = os.stat(path)
    return iso(getattr(st, "st_birthtime", st.st_mtime))

def tilde(p):
    return "~" + p[len(HOME):] if p.startswith(HOME) else p

def read_head(path, n=6000):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(n)
    except OSError:
        return ""

def title_of(path):
    ext = os.path.splitext(path)[1].lower()
    head = read_head(path) if ext in (".md", ".html") else ""
    if ext == ".md":
        m = re.search(r'^title:\s*"?(.+?)"?\s*$', head, re.M) or re.search(r"^#\s+(.+)$", head, re.M)
    elif ext == ".html":
        m = re.search(r"<title>(.*?)</title>", head, re.I | re.S) or re.search(r"<h1[^>]*>(.*?)</h1>", head, re.I | re.S)
    else:
        m = None
    t = html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(1))).strip() if m else ""
    return t[:120] or os.path.splitext(os.path.basename(path))[0]

def classify(path, default="doc"):
    p = path.lower()
    name = os.path.basename(p)
    ext = os.path.splitext(p)[1]
    if ext in VIDEO_EXT: return "video"
    if "test-strateg" in p or re.search(r"test[-_ ]plan|strategy", name): return "test-strategy"
    if re.search(r"test-runs|test-artifacts", p) or re.search(r"result|verdict", name): return "test-results" if "bench" not in p else "benchmark"
    if re.search(r"bench|ablation|calib", p): return "benchmark"
    if re.search(r"\btdd\b|tdd[-_.]", name): return "tdd"
    if re.search(r"\bprd\b|prd[-_.]", name): return "prd"
    if re.search(r"spec", name): return "spec"
    if re.search(r"design|architecture|\bsdd\b", name): return "design"
    if re.search(r"plan|roadmap", name): return "plan"
    if re.search(r"review", name): return "review"
    if re.search(r"handoff|hand-off|brief", name): return "handoff"
    if re.search(r"demo|script", name) and ext == ".md": return "demo-script"
    return default

# ---------------------------------------------------------------- project map

def load_projects(root):
    """slug -> (sources set, ticket set) from wiki/projects/*.md."""
    out = {}
    for fp in glob.glob(os.path.join(root, "wiki", "projects", "*.md")):
        slug = os.path.basename(fp)[:-3]
        if slug.endswith(".history"):
            continue
        text = read_head(fp, 400000)
        srcs = set(os.path.normpath(os.path.join(os.path.dirname(fp), s))
                   for s in re.findall(r"^\s*-\s+(\.\./\S+)\s*$", text.split("\n---", 1)[0], re.M))
        tickets = set(m.upper() for m in TICKET.findall(text))
        out[slug] = {"sources": srcs, "tickets": tickets, "text": text}
    return out

class Mapper:
    def __init__(self, projects):
        self.projects = projects
        self.slugs = set(projects)
        self.src_map = {}
        for slug, p in projects.items():
            for s in p["sources"]:
                self.src_map.setdefault(s, slug)
        counts = {}
        for slug, p in projects.items():
            for t in p["tickets"]:
                counts.setdefault(t, {}).setdefault(slug, 0)
                counts[t][slug] += p["text"].count(t)
        self.ticket = {t: max(c, key=c.get) for t, c in counts.items()}
        folder_counts = {}
        for slug, p in projects.items():
            for f in re.findall(r"sources/docs/([^/\s)]+)/", p["text"]):
                folder_counts.setdefault(f, {}).setdefault(slug, 0)
                folder_counts[f][slug] += 1
        self.folder = {f: max(c, key=c.get) for f, c in folder_counts.items()}
        self.aliases = [(s, re.compile(r, re.I)) for s, r in ALIASES]

    def docs_folder(self, folder):
        if folder in self.slugs: return folder
        if folder in FOLDER_PROJECT: return FOLDER_PROJECT[folder]
        return self.folder.get(folder, "docs/" + folder)

    def guess(self, text):
        for t in TICKET.findall(text):
            if t.upper() in self.ticket: return self.ticket[t.upper()]
        for slug, rx in self.aliases:
            if rx.search(text): return slug
        low = text.lower().replace("_", "-").replace(" ", "-")
        for slug in sorted(self.slugs, key=len, reverse=True):
            if "-" in slug and slug in low: return slug
        return None

# ---------------------------------------------------------------- collectors

def E(type_, title, where, date, project, origin, extra=None):
    d = {"type": type_, "title": title, "where": where, "date": date, "project": project, "origin": origin}
    if extra: d.update(extra)
    return d

def walk_docs(mapper):
    out = []
    if not os.path.isdir(DOCS): return out
    for folder in sorted(os.listdir(DOCS)):
        base = os.path.join(DOCS, folder)
        if not os.path.isdir(base) or folder.startswith(("_", ".")) or folder in SKIP_DIRS: continue
        proj = mapper.docs_folder(folder)
        out.append(E("folder", f"docs/{folder}", tilde(base) + "/", born(base), proj, "docs"))
        docs, vids, subcount = [], [], {}
        for cur, dirs, files in os.walk(base):
            depth = cur[len(base):].count(os.sep)
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and depth < 4
                             and not re.match(r"(run|stream|eval)-?\d+$|ablation-", d))
            for fn in files:
                fp = os.path.join(cur, fn)
                ext = os.path.splitext(fn)[1].lower()
                if ext in VIDEO_EXT:
                    vids.append(fp); continue
                if ext not in DOC_EXT or fn.startswith(".") or fn.endswith(".src.html"): continue
                if depth >= 1:
                    sub = os.path.relpath(cur, base).split(os.sep)[0]
                    subcount[sub] = subcount.get(sub, 0) + 1
                if depth == 0 or TYPED.search(fn):
                    docs.append(fp)
        def rank(fp):
            typed = classify(fp) != "doc" or bool(re.match(r"readme", os.path.basename(fp), re.I))
            return (0 if typed else 1, -os.stat(fp).st_mtime)
        docs.sort(key=rank)
        for fp in docs[:DOCS_CAP]:
            out.append(E(classify(fp), title_of(fp), tilde(fp), born(fp), proj, "docs"))
        if len(docs) > DOCS_CAP:
            out.append(E("folder", f"{len(docs) - DOCS_CAP} more docs in docs/{folder}", tilde(base) + "/",
                         born(base), proj, "docs", {"more": True}))
        for sub, n in sorted(subcount.items()):
            if n >= 3:
                d = os.path.join(base, sub)
                out.append(E("folder", f"docs/{folder}/{sub} ({n} docs)", tilde(d) + "/", born(d), proj, "docs"))
        for fp in vids:
            out.append(E("video", video_title(fp), tilde(fp), born(fp), proj, "docs"))
    return out

def video_title(fp):
    stem = re.sub(r"\.(mp4|mov|webm)$", "", fp)
    meta = stem + ".video.json"
    if os.path.isfile(meta):
        try:
            t = json.load(open(meta)).get("title")
            if t: return t
        except (OSError, ValueError):
            pass
    return os.path.basename(stem)

def walk_videos(mapper):
    out, seen = [], set()
    cands = []
    for d in VIDEO_DIRS:
        for depth_glob in ("*", "*/*"):
            cands += glob.glob(os.path.join(d, depth_glob))
    for pat in DEMO_GLOBS:
        cands += glob.glob(pat)
    for fp in sorted(cands):
        if os.path.splitext(fp)[1].lower() not in VIDEO_EXT or ".raw." in fp or fp in seen: continue
        seen.add(fp)
        t = video_title(fp)
        if fp.endswith("/demo.mp4"): t = os.path.basename(os.path.dirname(fp)) + " (sa-demo-video)"
        out.append(E("video", t, tilde(fp), born(fp), mapper.guess(fp + " " + t), "video"))
    return out

def walk_workspace(mapper):
    out = []
    for r in RESULTS_ROOTS:
        out += walk_results_root(mapper, r["path"], r.get("label") or os.path.basename(r["path"]), r.get("subdirs", {}))
    return out

def walk_results_root(mapper, WS, label, subdirs):
    out = []
    if not os.path.isdir(WS): return out
    for fn in sorted(os.listdir(WS)):
        fp = os.path.join(WS, fn)
        if fn.endswith((".md", ".html")):
            out.append(E(classify(fp, "doc"), title_of(fp), tilde(fp), born(fp), mapper.guess(fn) or label, "workspace"))
    for sub, kind in subdirs.items():
        base = os.path.join(WS, sub)
        if not os.path.isdir(base): continue
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            proj = mapper.guess(name) or label
            if os.path.isfile(d):
                if d.endswith((".md", ".html")):
                    out.append(E(kind, title_of(d), tilde(d), born(d), mapper.guess(name + " " + title_of(d)) or proj, "workspace"))
                continue
            files = []
            for cur, dirs, fs in os.walk(d):
                if cur[len(d):].count(os.sep) >= 2: dirs[:] = []
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                files += [os.path.join(cur, f) for f in fs if f.endswith((".md", ".html")) and not f.startswith(".")
                          and not f.endswith(".src.html")]
            runs = sorted({os.path.relpath(os.path.dirname(f), d).split(os.sep)[0] for f in files if "run-" in f})
            note = f"; runs: {', '.join(runs[-4:])}" if runs else ""
            out.append(E("folder", f"{sub}/{name}{note}", tilde(d) + "/", born(d), proj, "workspace", {"kind": kind}))
            reports = [f for f in files if os.path.basename(f) in ("report.html", "REPORT.md", "SUMMARY.md")]
            keep = [f for f in files if f not in reports and (kind != "test-results")]
            for f in sorted(reports, key=os.path.getmtime)[-1:] + sorted(keep, key=os.path.getmtime)[-4:]:
                out.append(E(kind, title_of(f), tilde(f), born(f), proj, "workspace"))
    return out

def walk_sources(root, mapper):
    out, prs = [], {}
    sdir = os.path.join(root, "sources")
    for sub in sorted(os.listdir(sdir)):
        if sub == "docs": continue
        for fp in sorted(glob.glob(os.path.join(sdir, sub, "**", "*.md"), recursive=True)):
            head = read_head(fp, 3000)
            fm = head.split("\n---", 1)[0] if head.startswith("---") else ""
            url = (re.search(r"^url:\s*(\S+)", fm, re.M) or [None, None])[1]
            rec = (re.search(r"^recording:\s*(\S+)", fm, re.M) or [None, None])[1]
            date = (re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(fp)) or [None, born(fp)])[1]
            norm = os.path.normpath(fp)
            proj = mapper.src_map.get(norm) or mapper.guess(os.path.basename(fp) + " " + fm[:600])
            where = os.path.relpath(fp, root) + (f" · {url}" if url else "")
            t = title_of(fp)
            if rec:
                out.append(E("video", f"Recording: {t}", rec, date, proj, "sources"))
            if sub in ("meetings", "articles"):
                continue
            if sub == "prs":
                prs.setdefault(proj or "unsorted", []).append(E("pr", t, where, date, proj, "sources"))
                continue
            typ = {"confluence": "confluence", "meetings": "meeting", "articles": "article",
                   "jira": "jira", "drive": "drive-doc", "reviews": "review"}.get(sub, sub)
            out.append(E(typ, t, where, date, proj, "sources"))
    for proj, items in prs.items():
        items.sort(key=lambda e: e["date"], reverse=True)
        for e in items[:PR_CAP]:
            out.append(e)
        if len(items) > PR_CAP:
            out.append(E("pr", f"{len(items) - PR_CAP} older PR snapshots", "sources/prs/ (grep the ticket key)",
                         items[PR_CAP]["date"], proj if proj != "unsorted" else None, "sources", {"more": True}))
    return out

LINK = re.compile(r"\[([^\]]{3,160})\]\((https?://[^)\s]+)\)")
LINK_TYPES = [(r"atlassian\.net/wiki", "confluence"), (r"docs\.google\.com/document", "google-doc"),
              (r"docs\.google\.com/(spreadsheets|presentation)", "google-sheet"), (r"drive\.google\.com", "drive-file"),
              (r"claude\.ai/(code/)?artifact", "artifact"), (r"figma\.com", "figma"), (r"github\.com/.+/pull/\d+", "pr")]

def project_links(projects):
    out, seen = [], set()
    for slug, p in sorted(projects.items()):
        prs = []
        for text, url in LINK.findall(p["text"]):
            typ = next((t for rx, t in LINK_TYPES if re.search(rx, url)), None)
            if not typ or (slug, url) in seen: continue
            seen.add((slug, url))
            e = E(typ, text.strip("`* "), url, "", slug, f"wiki/projects/{slug}.md")
            (prs if typ == "pr" else out).append(e)
        out += prs[-PR_CAP:]
    return out

# ---------------------------------------------------------------- artifacts

STATE_VERSION = 2
GENERIC = {"index", "deck", "status", "page", "main", "report", "draft", "app", "out", "view", "readme"}
ART_URL = re.compile(r"https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9-]{10,}")

def parse_artifact_list(text):
    """Lines like '- (mine, Docs) Title — https://claude.ai/artifact/X — updated 2026-11-06'."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*-\s+\(([^)]*)\)\s+(.+?)\s+—\s+(https://claude\.ai/\S+)(?:\s+—\s+updated\s+(\d{4}-\d{2}-\d{2}))?", line)
        if m:
            kind = m.group(1)
            out[m.group(3)] = {"title": m.group(2).strip(), "kind": kind, "updated": m.group(4) or "",
                               "shared": kind.startswith("shared")}
    return out

class OutOfTime(Exception):
    pass

def scan_transcript(path, deadline=None):
    """Artifact publishes, list results and Claude Docs creates in one transcript.
    Raises OutOfTime when the deadline passes; the file is retried next run."""
    timeout = max(1.0, deadline - time.time()) if deadline else 120
    try:
        res = subprocess.run(["grep", "-F", "-e", "claude.ai/", "-e", '"name":"Artifact"', "-e", "__batch", path],
                             capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise OutOfTime
    except OSError:
        return []
    pending, recs = {}, []
    for line in res.stdout.splitlines():
        if deadline and time.time() > deadline:
            raise OutOfTime
        if len(line) > 2_000_000 and '"name":"Artifact"' not in line and "__batch" not in line and "tool_use_id" not in line[:2000]:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        ts = (e.get("timestamp") or "")[:10]
        cwd = e.get("cwd") or ""
        for b in (e.get("message") or {}).get("content") or []:
            if not isinstance(b, dict): continue
            if b.get("type") == "tool_use":
                name, inp = b.get("name", ""), b.get("input") or {}
                if name.endswith("Artifact") and inp.get("action") == "list" and inp.get("scope", "mine") in ("mine", "all"):
                    pending[b["id"]] = {"kind": "list"}
                elif name.endswith("Artifact") and inp.get("action", "publish") == "publish" and not inp.get("asset"):
                    pending[b["id"]] = {"title": inp.get("title"), "file": inp.get("file_path"), "kind": "artifact"}
                elif name.endswith("__batch") and isinstance(inp.get("container"), dict) and (inp["container"].get("create") or {}).get("name"):
                    pending[b["id"]] = {"title": inp["container"]["create"]["name"], "file": None, "kind": "claude-doc"}
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                c = b.get("content")
                t = c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))
                if pending[b["tool_use_id"]]["kind"] == "list":
                    pending.pop(b["tool_use_id"])
                    for url, v in parse_artifact_list(t).items():
                        recs.append({"url": url, "title": v["title"], "ts": ts, "kind": "listed",
                                     "list_kind": v["kind"], "updated": v["updated"], "cwd": cwd, "file": ""})
                    continue
                m = ART_URL.search(t)
                if not m or "refused" in t[:200].lower(): continue
                p = pending.pop(b["tool_use_id"])
                title = p["title"]
                if not title and p["file"]:
                    stem = os.path.splitext(os.path.basename(p["file"]))[0]
                    if os.path.isfile(p["file"]) and p["file"].endswith(".html"):
                        title = title_of(p["file"])
                    elif stem.lower() in GENERIC:
                        title = os.path.basename(os.path.dirname(p["file"])) + "/" + stem
                    else:
                        title = stem
                recs.append({"url": m.group(0), "title": title or "", "ts": ts, "kind": p["kind"],
                             "cwd": cwd, "file": p["file"] or ""})
    return recs

def save_state(state_p, state):
    tmp = state_p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, state_p)

def transcript_artifacts(budget_s=40.0):
    """Parse new or grown transcripts, newest first, until budget_s runs out
    (0 = no limit, None = read the cache only). Leftovers wait for the next run."""
    os.makedirs(CACHE, exist_ok=True)
    state_p = os.path.join(CACHE, "transcripts.json")
    try:
        state = json.load(open(state_p))
    except (OSError, ValueError):
        state = {}
    if state.get("__version__") != STATE_VERSION:
        state = {"__version__": STATE_VERSION}
    todo = []
    for fp in glob.glob(os.path.join(TRANSCRIPTS, "*", "*.jsonl")):
        st = os.stat(fp)
        sig = f"{st.st_size}:{int(st.st_mtime)}"
        if state.get(fp, {}).get("sig") != sig:
            todo.append((st.st_mtime, fp, sig))
    todo.sort(reverse=True)
    if budget_s is None:
        todo = []
    t0, done = time.time(), 0
    deadline = t0 + budget_s if budget_s else None
    for _, fp, sig in todo:
        try:
            state[fp] = {"sig": sig, "recs": scan_transcript(fp, deadline)}
        except OutOfTime:
            break
        done += 1
        if done % 200 == 0:
            save_state(state_p, state)
    save_state(state_p, state)
    pending = len(todo) - done
    by_url = {}
    listed = {}
    for fp, s in state.items():
        if fp == "__version__": continue
        for r in s.get("recs", []):
            if r["kind"] == "listed":
                cur = listed.get(r["url"])
                first = min(d for d in (r["ts"], (cur or {}).get("first")) if d) if (r["ts"] or cur) else ""
                if not cur or r["ts"] >= cur["ts"]:
                    listed[r["url"]] = dict(r, first=first)
                else:
                    cur["first"] = first
                continue
            cur = by_url.get(r["url"])
            if not cur:
                by_url[r["url"]] = dict(r, first=r["ts"], last=r["ts"])
            else:
                cur["first"] = min(d for d in (cur["first"], r["ts"]) if d) if (cur["first"] or r["ts"]) else ""
                if r["ts"] >= cur["last"]:
                    cur["last"] = r["ts"]
                    if r["title"]: cur["title"] = r["title"]
    return by_url, listed, (done, pending), time.time() - t0

def artifact_entries(mapper, listing, mined):
    out = []
    listed_titles = {v["title"].lower() for v in listing.values()}
    urls = set(listing) | {u for u, m in mined.items() if (m.get("title") or "").lower() not in listed_titles}
    for url in sorted(urls):
        L, M = listing.get(url), mined.get(url)
        mt = (M or {}).get("title") or ""
        if M and mt.lower() in GENERIC and M.get("file"):
            mt = os.path.basename(os.path.dirname(M["file"])) + "/" + mt
        title = (L or {}).get("title") or mt or url.rsplit("/", 1)[-1]
        kind = (L or {}).get("kind", "")
        typ = "claude-doc" if ("Docs" in kind or (M or {}).get("kind") == "claude-doc") else \
              "claude-design" if "Design" in kind else "artifact"
        firsts = [d for d in ((M or {}).get("first"), (L or {}).get("first")) if d]
        date = min(firsts) if firsts else (L or {}).get("updated") or ""
        upd = max((L or {}).get("updated", ""), (M or {}).get("last", ""))
        note = []
        if L and L.get("shared"): note.append("shared with you")
        if (M and not L) or (L and L.get("stale")): note.append("unlisted")
        if upd and upd != date: note.append(f"updated {upd}")
        proj = mapper.guess(title + " " + (M or {}).get("file", ""))
        out.append(E(typ, title, url + (f" ({'; '.join(note)})" if note else ""), date, proj, "artifact",
                     {"url": url, "listed": bool(L)}))
    return out

# ---------------------------------------------------------------- render

TYPE_ORDER = ["spec", "tdd", "prd", "design", "plan", "claude-doc", "artifact", "claude-design", "test-strategy",
              "test-results", "benchmark", "video", "demo-script", "review", "handoff", "confluence", "google-doc",
              "google-sheet", "drive-file", "drive-doc", "figma", "meeting", "jira", "article", "pr", "doc", "folder"]

def render(entries, meta):
    groups = {}
    for e in entries:
        groups.setdefault(e["project"] or "unsorted", []).append(e)
    proj_names = sorted(g for g in groups if g in meta["slugs"])
    order = proj_names + sorted(g for g in groups if g not in meta["slugs"] and g != "unsorted") + \
        [g for g in ("unsorted",) if g in groups]
    counts = {}
    for e in entries:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    lines = ["---", "slug: locators", "type: generated", f"generated: {meta['generated']}",
             f"entries: {len(entries)}", f"artifact_list_as_of: {meta['list_as_of'] or 'missing'}",
             "generator: scripts/build_locators.py", "---", "",
             "# Locators", "",
             "> Generated registry of where things live: specs, TDDs, design docs, claude.ai artifacts and Docs, demo "
             "recordings, benchmark reports, test strategies and runs, PR snapshots. Grouped by project. Rebuilt nightly.", "",
             "Do not edit by hand. Rebuild with `python3 scripts/build_locators.py`.", "",
             "Search it before searching the disk: `grep -i '<word>' locators.md`. Each line is "
             "`type · title — where · date`. `where` is a path (`~` = home), a URL, or both.", "",
             "`unlisted` marks a claude.ai URL seen in a session transcript but missing from the current artifact "
             "list: it is in another org, renamed, or deleted.", "",
             "Not covered: code in the repos, Slack threads and files, session transcripts as a whole, Confluence "
             "and Drive pages no wiki page links, and claude.ai artifacts from another org that were never opened "
             "on this machine.", "",
             "Counts: " + ", ".join(f"{t} {counts[t]}" for t in TYPE_ORDER if t in counts) + ".", ""]
    for g in order:
        items = groups[g]
        label = f"[[{g}]]" if g in meta["slugs"] else g
        lines += [f"## {label}", ""]
        items.sort(key=lambda e: (TYPE_ORDER.index(e["type"]) if e["type"] in TYPE_ORDER else 99,
                                  bool(e.get("more")), "".join(chr(0x10FFFF - ord(c)) for c in (e["date"] or "0"))))
        for e in items:
            t = e["title"].replace("|", "/").replace("\n", " ")
            lines.append(f"- {e['type']} · {t} — {e['where']}" + (f" · {e['date']}" if e["date"] else ""))
        lines.append("")
    return "\n".join(lines)

# ---------------------------------------------------------------- main

def build(root, as_of=None, budget_s=40.0, quiet=False):
    configure(root)
    projects = load_projects(root)
    mapper = Mapper(projects)
    list_p = os.path.join(CACHE, "artifacts-list.txt")
    listing, list_as_of = {}, ""
    if os.path.isfile(list_p):
        listing = parse_artifact_list(open(list_p, encoding="utf-8").read())
        list_as_of = iso(os.stat(list_p).st_mtime)
    try:
        mined, seen_lists, (n_new, n_left), secs = transcript_artifacts(None if as_of else budget_s)
    except OSError as ex:
        print(f"warning: transcript scan skipped: {ex}", file=sys.stderr)
        mined, seen_lists, n_new, n_left, secs = {}, {}, 0, 0, 0.0
    for url, r in seen_lists.items():
        cur = listing.get(url)
        if not cur:
            listing[url] = {"title": r["title"], "kind": r["list_kind"], "updated": r["updated"],
                            "shared": r["list_kind"].startswith("shared"), "first": r["first"], "stale": True}
        elif r["first"]:
            cur["first"] = r["first"]
    entries = walk_docs(mapper) + walk_videos(mapper) + walk_workspace(mapper) + walk_sources(root, mapper) + \
        project_links(projects) + artifact_entries(mapper, listing, mined)
    seen, uniq = set(), []
    for e in entries:
        k = (e["type"], e["where"].split(" ")[0], e["title"])
        if k in seen: continue
        seen.add(k); uniq.append(e)
    if as_of:
        uniq = [e for e in uniq if not e["date"] or e["date"] <= as_of]
    if not quiet:
        print(f"entries={len(uniq)} transcripts_parsed={n_new} left_for_next_run={n_left} ({secs:.1f}s) artifacts_listed={len(listing)} "
              f"artifacts_mined={len(mined)}", file=sys.stderr)
    return uniq, {"slugs": set(projects), "list_as_of": list_as_of}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wiki-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--as-of", help="keep entries dated on or before YYYY-MM-DD (backtests)")
    ap.add_argument("--json", help="also write entries as JSON to this path")
    ap.add_argument("--artifacts-list", help="text of an Artifact list call; replaces the cached list")
    ap.add_argument("--transcript-budget", type=float, default=40.0,
                    help="seconds to spend parsing new transcripts (0 = no limit); the rest wait for the next run")
    ap.add_argument("--dry-run", action="store_true", help="print the page instead of writing it")
    a = ap.parse_args()
    if a.artifacts_list:
        os.makedirs(CACHE, exist_ok=True)
        text = open(a.artifacts_list, encoding="utf-8").read()
        if not parse_artifact_list(text):
            sys.exit("no artifact lines found in --artifacts-list; cache left as is")
        with open(os.path.join(CACHE, "artifacts-list.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    entries, meta = build(a.wiki_root, a.as_of, a.transcript_budget)
    if a.json:
        json.dump(entries, open(a.json, "w"), indent=1)
    if a.as_of:
        return
    out_p = os.path.join(a.wiki_root, "wiki", "locators.md")
    meta["generated"] = datetime.now().strftime("%Y-%m-%dT%H:%M")
    page = render(entries, meta)
    if a.dry_run:
        print(page); return
    body = lambda s: re.sub(r"^generated: .*$", "", s, count=1, flags=re.M)
    old = read_head(out_p, 10**8) if os.path.isfile(out_p) else ""
    if body(old) != body(page):
        tmp = out_p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(page)
        os.replace(tmp, out_p)
        print(f"wrote {out_p} ({len(page)//1024} KB)", file=sys.stderr)
    else:
        print("unchanged", file=sys.stderr)

if __name__ == "__main__":
    main()
