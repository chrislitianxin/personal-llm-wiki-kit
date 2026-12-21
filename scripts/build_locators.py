#!/usr/bin/env python3
"""Build wiki/locators.md: where specs, TDDs, design docs, artifacts, demo
recordings, benchmark reports, test strategies/results and PR snapshots live.

Stdlib only. The page is rewritten only when an entry changes.

Usage:
  python3 scripts/build_locators.py                    # write wiki/locators.md
  python3 scripts/build_locators.py --as-of 2026-10-15 --json out.json
                                                       # entries dated on or before then
  python3 scripts/build_locators.py --artifacts-list FILE
                                                       # refresh the claude.ai list cache, then build

Paths and project aliases come from $WIKI_ROOT/locators.config.json (keys below).

The claude.ai artifact list comes from two places:
  1. <cache>/artifacts-list.txt: the text an Artifact `action: list, scope: all`
     call returns. The script cannot call claude.ai itself.
     <cache> is ~/.cache/wiki-locators/<wiki folder>-<hash of its path>/, or
     $WIKI_LOCATORS_CACHE when set.
  2. Session transcripts under ~/.claude/projects (top-level and subagent):
     every Artifact publish, Artifact list result and Claude Docs create.
     Parsed incrementally into <cache>/transcripts.json. Sessions whose prompts
     match the sensitivity filter contribute nothing. The cache records a hash
     of the filter source and the names it reads from the people allowlist;
     any change to either discards it and rescans.

Exit codes: 0 built (or unchanged), 1 failed (page left as it was), 3 another
build holds the lock, 4 the session filter would read another wiki's people
allowlist.
"""
import argparse, fcntl, glob, hashlib, html, json, os, re, shutil, subprocess, sys, tempfile, time
from datetime import datetime

for _i, _arg in enumerate(sys.argv):
    if _arg.startswith("--wiki-root="):
        os.environ["WIKI_ROOT"] = _arg.split("=", 1)[1]
    elif _arg == "--wiki-root" and _i + 1 < len(sys.argv):
        os.environ["WIKI_ROOT"] = sys.argv[_i + 1]

HOME = os.path.expanduser("~")
CACHE_BASE = os.path.join(HOME, ".cache", "wiki-locators")
CACHE = ""  # set by set_cache(); one folder per wiki root so two wikis never share records
TRANSCRIPTS = os.environ.get("WIKI_LOCATORS_TRANSCRIPTS") or os.path.join(HOME, ".claude", "projects")
UNASSIGNED = "(unassigned)"

DOC_EXT = {".md", ".html", ".pdf", ".docx"}
VIDEO_EXT = {".mp4", ".mov", ".webm"}
SKIP_DIRS = {"node_modules", ".git", "runs", "corpus", "pairs", "raw", "data", "fixtures", "out", "src", "tools",
             "scripts", "replays", "dist", "build", "__pycache__", ".venv", "venv", "assets", "images", "img",
             "screenshots", "shots", "frames", "clips", "logs", "cache"}
# Walked, but their docs rank after the rest of the folder: typed docs live here too ("reference/ranking-spec.md").
SOFT_SKIP_DIRS = {"evidence", "reference"}
SKIP_DIR_RX = re.compile(r"(run|stream|eval)-?\d+$|ablation-")
# Word-bounded so "inspect", "explanation", "preview" do not match.
W = lambda rx: r"(?<![a-z])(" + rx + r")(?![a-z])"
TYPED = re.compile(W(r"specs?|specification|tdd|prd|sdd|design|architecture|plans?|roadmap|strategy|results?|"
                     r"reports?|verdict|bench|benchmarks?|ablation|reviews?|handoff|hand-off|brief|notes|readme|"
                     r"runbook|summary|findings|analysis|decisions?|proposal|rfc|demo|script|changelog"), re.I)
DOCS_CAP = 25          # doc entries per docs/<folder>, typed + newest first
PR_CAP = 3             # PR snapshots and PR links listed per project
TICKET = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{2,6}\b")

# Every key of locators.config.json is optional:
# {
#   "docs_root": "~/dev/<org>/docs",            default: $WIKI_ROOT/sources/docs, resolved
#   "video_dirs": ["~/Movies/demo-recording"],   folders holding demo recordings (two levels deep)
#   "demo_globs": ["~/dev/*/.demo/*/demo.mp4"],  extra glob patterns for recordings
#   "results_roots": [{"path": "~/dev/<org>/test-workspace", "label": "test-workspace",
#                      "subdirs": {"test-strategies": "test-strategy", "test-runs": "test-results"}}],
#   "skip_dirs": ["bench-runs"],                 more folder names to skip under docs_root
#   "skip_dir_regex": "kit-\\d+$",               more folder-name patterns to skip
#   "folder_project": {"<docs folder>": "<project slug>"},
#   "aliases": [["<project slug>", "<regex matched against titles and paths>"]]
# }
DOCS, VIDEO_DIRS, DEMO_GLOBS, RESULTS_ROOTS = "", [], [], []
FOLDER_PROJECT, ALIASES = {}, []
AS_OF = None
WARN = []

def set_cache(root):
    global CACHE
    env = os.environ.get("WIKI_LOCATORS_CACHE")
    if env:
        CACHE = env
        return
    real = os.path.realpath(root)
    CACHE = os.path.join(CACHE_BASE, os.path.basename(real) + "-" + hashlib.sha1(real.encode()).hexdigest()[:8])
    legacy = os.path.join(CACHE_BASE, "artifacts-list.txt")
    mine = os.path.join(CACHE, "artifacts-list.txt")
    if os.path.isfile(legacy) and not os.path.exists(mine):
        os.makedirs(CACHE, exist_ok=True)
        try:
            shutil.copy2(legacy, mine)
        except OSError:
            pass

def warn(msg):
    WARN.append(msg)
    print("warning: " + msg, file=sys.stderr)

def configure(root):
    global DOCS, VIDEO_DIRS, DEMO_GLOBS, RESULTS_ROOTS, FOLDER_PROJECT, ALIASES, SKIP_DIR_RX
    p = os.path.join(root, "locators.config.json")
    cfg = {}
    if os.path.isfile(p):
        try:
            cfg = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError) as ex:
            warn(f"{p}: {ex}; using defaults")
    x = os.path.expanduser
    DOCS = x(cfg.get("docs_root") or os.path.realpath(os.path.join(root, "sources", "docs")))
    VIDEO_DIRS = [x(d) for d in cfg.get("video_dirs", [os.path.join(HOME, "Movies")])]
    DEMO_GLOBS = [x(g) for g in cfg.get("demo_globs", [])]
    RESULTS_ROOTS = []
    for r in cfg.get("results_roots", []):
        if isinstance(r, dict) and r.get("path"):
            RESULTS_ROOTS.append(dict(r, path=x(r["path"])))
        else:
            warn(f"results_roots entry without a path skipped: {r!r}")
    SKIP_DIRS.update(cfg.get("skip_dirs", []))
    if cfg.get("skip_dir_regex"):
        try:
            SKIP_DIR_RX = re.compile(SKIP_DIR_RX.pattern + "|" + cfg["skip_dir_regex"])
        except re.error as ex:
            warn(f"skip_dir_regex ignored: {ex}")
    FOLDER_PROJECT = cfg.get("folder_project", {})
    ALIASES = []
    for a in cfg.get("aliases", []):
        try:
            ALIASES.append((a[0], re.compile(a[1], re.I)))
        except (re.error, IndexError, TypeError) as ex:
            warn(f"alias {a!r} ignored: {ex}")

# ---------------------------------------------------------------- file helpers

def iso(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

def stat(path):
    try:
        return os.stat(path)
    except OSError:
        return None

def born(path):
    st = stat(path)
    return iso(getattr(st, "st_birthtime", st.st_mtime)) if st else ""

def mtime(path):
    st = stat(path)
    return st.st_mtime if st else 0

def in_window(date):
    return AS_OF is None or (bool(date) and date <= AS_OF)

def tilde(p):
    return "~" + p[len(HOME):] if p.startswith(HOME) else p

def listdir(d):
    try:
        return sorted(os.listdir(d))
    except OSError:
        return []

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

def has(rx, s):
    return re.search(W(rx), s) is not None

def rel_to_roots(path):
    """path below the docs root, else below home: folder names above them say nothing about the file."""
    for root in (DOCS, HOME):
        if root and path.startswith(root.rstrip(os.sep) + os.sep):
            return path[len(root.rstrip(os.sep)) + 1:]
    return path

def classify(path, default="doc"):
    p = rel_to_roots(path).lower()
    name = os.path.basename(p)
    ext = os.path.splitext(p)[1]
    if ext in VIDEO_EXT: return "video"
    if "test-strateg" in p or has(r"test[-_ ]plan|strategy", name): return "test-strategy"
    if has(r"test-runs|test-artifacts", p) or has(r"results?|verdict", name):
        return "benchmark" if has(r"bench|benchmarks?", p) else "test-results"
    if has(r"bench|benchmarks?|ablation|calib", p): return "benchmark"
    if has(r"tdd", name): return "tdd"
    if has(r"prd", name): return "prd"
    if has(r"specs?|specification", name): return "spec"
    if has(r"design|architecture|sdd", name): return "design"
    if has(r"plans?|roadmap", name): return "plan"
    if has(r"reviews?", name): return "review"
    if has(r"handoff|hand-off|brief", name): return "handoff"
    if has(r"demo|script", name) and ext == ".md": return "demo-script"
    return default

def doc_kind(path):
    """classify() on the file name, then on the doc's own title when the name says nothing."""
    kind = classify(path)
    if kind == "doc" and os.path.splitext(path)[1].lower() in (".md", ".html"):
        t = re.sub(r"[^\w -]+", " ", title_of(path))
        kind = classify(os.path.join(os.path.dirname(path), t + os.path.splitext(path)[1]))
    return kind

def write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".locators-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise

# ---------------------------------------------------------------- project map
#
# Assignment order, first hit wins:
#   docs/<folder> entries: folder name equal to a project slug, then the project page
#   citing that exact file in `sources:`, then `folder_project`, then the project page
#   citing that folder most often.
#   everything else: the project page citing the file in `sources:`, then a ticket key
#   from a project page, then `aliases`, then a hyphenated project slug in the path.

def load_projects(root):
    out = {}
    for fp in glob.glob(os.path.join(root, "wiki", "projects", "*.md")):
        slug = os.path.basename(fp)[:-3]
        if slug.endswith(".history"):
            continue
        text = read_head(fp, 400000)
        srcs = set(os.path.realpath(os.path.join(os.path.dirname(fp), s))
                   for s in re.findall(r"^\s*-\s+(\.\./\S+)\s*$", text.split("\n---", 1)[0], re.M))
        tickets = set(TICKET.findall(text))
        out[slug] = {"sources": srcs, "tickets": tickets, "text": text}
    return out

class Mapper:
    def __init__(self, projects):
        self.slugs = set(projects)
        self.src_map = {}
        for slug, p in sorted(projects.items()):
            for s in p["sources"]:
                self.src_map.setdefault(s, slug)
        counts = {}
        for slug, p in projects.items():
            for t in p["tickets"]:
                counts.setdefault(t, {}).setdefault(slug, 0)
                counts[t][slug] += p["text"].count(t)
        self.ticket = {t: max(sorted(c), key=c.get) for t, c in counts.items()}
        folder_counts = {}
        for slug, p in projects.items():
            for f in re.findall(r"sources/docs/([^/\s)]+)/", p["text"]):
                folder_counts.setdefault(f, {}).setdefault(slug, 0)
                folder_counts[f][slug] += 1
        self.folder = {f: max(sorted(c), key=c.get) for f, c in folder_counts.items()}

    def source(self, path):
        return self.src_map.get(os.path.realpath(path))

    def docs_folder(self, folder, path=None):
        if folder in self.slugs: return folder
        if path and self.source(path): return self.source(path)
        if folder in FOLDER_PROJECT: return FOLDER_PROJECT[folder]
        return self.folder.get(folder, "docs/" + folder)

    def guess(self, text, path=None):
        if path and self.source(path): return self.source(path)
        for t in TICKET.findall(text):
            if t in self.ticket: return self.ticket[t]
        for slug, rx in ALIASES:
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
    for folder in listdir(DOCS):
        base = os.path.join(DOCS, folder)
        if not os.path.isdir(base) or folder.startswith(("_", ".")) or folder in SKIP_DIRS: continue
        if not in_window(born(base)): continue
        proj = mapper.docs_folder(folder)
        out.append(E("folder", f"docs/{folder}", tilde(base) + "/", born(base), proj, "docs"))
        docs, vids, subcount = [], [], {}
        for cur, dirs, files in os.walk(base):
            depth = cur[len(base):].count(os.sep)
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and depth < 4
                             and not SKIP_DIR_RX.match(d))
            for fn in files:
                fp = os.path.join(cur, fn)
                date = born(fp)
                if not date or not in_window(date): continue
                ext = os.path.splitext(fn)[1].lower()
                if ext in VIDEO_EXT:
                    vids.append(fp); continue
                if ext not in DOC_EXT or fn.startswith(".") or fn.endswith(".src.html"): continue
                if depth >= 1:
                    sub = os.path.relpath(cur, base).split(os.sep)[0]
                    subcount[sub] = subcount.get(sub, 0) + 1
                if depth == 0 or TYPED.search(fn) or (ext in (".md", ".html") and TYPED.search(title_of(fp))):
                    docs.append(fp)
        def rank(fp):
            # reference/ and evidence/ last; then specs, TDDs and designs first, so a pile of newer plans
            # or reviews cannot push them past the cap.
            kind = doc_kind(fp)
            typed = kind != "doc" or has("readme", os.path.basename(fp).lower())
            soft = bool(set(os.path.relpath(fp, base).lower().split(os.sep)[:-1]) & SOFT_SKIP_DIRS)
            prio = TYPE_ORDER.index(kind) if kind in TYPE_ORDER else len(TYPE_ORDER)
            return (soft, 0 if typed else 1, prio, -mtime(fp), fp)
        docs.sort(key=rank)
        for fp in docs[:DOCS_CAP]:
            out.append(E(doc_kind(fp), title_of(fp), tilde(fp), born(fp), mapper.docs_folder(folder, fp), "docs"))
        if len(docs) > DOCS_CAP:
            out.append(E("folder", f"{len(docs) - DOCS_CAP} more docs in docs/{folder}", tilde(base) + "/",
                         born(base), proj, "docs", {"more": True}))
        for sub, n in sorted(subcount.items()):
            d = os.path.join(base, sub)
            if n >= 3:
                out.append(E("folder", f"docs/{folder}/{sub} ({n} docs)", tilde(d) + "/", born(d), proj, "docs"))
        for fp in vids:
            out.append(E("video", video_title(fp), tilde(fp), born(fp), proj, "docs"))
    return out

def video_title(fp):
    stem = re.sub(r"\.(mp4|mov|webm)$", "", fp, flags=re.I)
    meta = stem + ".video.json"
    if os.path.isfile(meta):
        try:
            t = json.load(open(meta, encoding="utf-8")).get("title")
            if t: return str(t)
        except (OSError, ValueError, AttributeError):
            pass
    return os.path.basename(stem)

def walk_videos(mapper):
    out, cands = [], set()
    for d in VIDEO_DIRS:
        for depth_glob in ("*", "*/*"):
            cands.update(glob.glob(os.path.join(d, depth_glob)))
    for pat in DEMO_GLOBS:
        cands.update(glob.glob(pat))
    for fp in sorted(cands):
        if os.path.splitext(fp)[1].lower() not in VIDEO_EXT or ".raw." in fp: continue
        date = born(fp)
        if not date or not in_window(date): continue
        t = video_title(fp)
        if os.path.basename(fp) == "demo.mp4": t = os.path.basename(os.path.dirname(fp)) + " (demo)"
        out.append(E("video", t, tilde(fp), date, mapper.guess(fp + " " + t), "video"))
    return out

def walk_workspace(mapper):
    out = []
    for r in RESULTS_ROOTS:
        out += walk_results_root(mapper, r["path"], r.get("label") or os.path.basename(r["path"].rstrip("/")),
                                 r.get("subdirs") or {})
    return out

def walk_results_root(mapper, ws, label, subdirs):
    out = []
    if not os.path.isdir(ws): return out
    for fn in listdir(ws):
        fp = os.path.join(ws, fn)
        if fn.endswith((".md", ".html")) and born(fp) and in_window(born(fp)):
            out.append(E(classify(fp, "doc"), title_of(fp), tilde(fp), born(fp), mapper.guess(fn, fp) or label, "workspace"))
    for sub, kind in subdirs.items():
        base = os.path.join(ws, sub)
        if not os.path.isdir(base): continue
        for name in listdir(base):
            d = os.path.join(base, name)
            if not born(d) or not in_window(born(d)): continue
            proj = mapper.guess(name) or label
            if os.path.isfile(d):
                if d.endswith((".md", ".html")):
                    out.append(E(kind, title_of(d), tilde(d), born(d), mapper.guess(name + " " + title_of(d), d) or proj, "workspace"))
                continue
            files = []
            for cur, dirs, fs in os.walk(d):
                if cur[len(d):].count(os.sep) >= 2: dirs[:] = []
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                files += [os.path.join(cur, f) for f in fs if f.endswith((".md", ".html")) and not f.startswith(".")
                          and not f.endswith(".src.html") and in_window(born(os.path.join(cur, f)))]
            runs = sorted({os.path.relpath(os.path.dirname(f), d).split(os.sep)[0] for f in files if "run-" in f})
            note = f"; runs: {', '.join(runs[-4:])}" if runs else ""
            out.append(E("folder", f"{sub}/{name}{note}", tilde(d) + "/", born(d), proj, "workspace", {"kind": kind}))
            reports = [f for f in files if os.path.basename(f) in ("report.html", "REPORT.md", "SUMMARY.md")]
            keep = [f for f in files if f not in reports and kind != "test-results"]
            for f in sorted(reports, key=mtime)[-1:] + sorted(keep, key=mtime)[-4:]:
                out.append(E(kind, title_of(f), tilde(f), born(f), proj, "workspace"))
    return out

SOURCE_TYPES = {"confluence": "confluence", "jira": "jira", "drive": "drive-doc", "reviews": "review"}

def walk_sources(root, mapper):
    out, prs = [], {}
    sdir = os.path.join(root, "sources")
    for sub in listdir(sdir):
        if sub == "docs" or not os.path.isdir(os.path.join(sdir, sub)): continue
        for fp in sorted(glob.glob(os.path.join(sdir, sub, "**", "*.md"), recursive=True)):
            head = read_head(fp, 3000)
            fm = head.split("\n---", 1)[0] if head.startswith("---") else ""
            m = re.search(r"^url:\s*(\S+)", fm, re.M)
            url = m.group(1) if m else None
            m = re.search(r"^recording:\s*(\S+)", fm, re.M)
            rec = m.group(1) if m else None
            m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(fp))
            date = m.group(1) if m else born(fp)
            if not in_window(date): continue
            proj = mapper.guess(os.path.basename(fp) + " " + fm[:600], fp)
            where = os.path.relpath(fp, root) + (f" · {url}" if url else "")
            t = title_of(fp)
            if rec:
                out.append(E("video", f"Recording: {t}", rec, date, proj, "sources"))
            if sub == "prs":
                prs.setdefault(proj, []).append(E("pr", t, where, date, proj, "sources"))
            elif sub in SOURCE_TYPES:
                out.append(E(SOURCE_TYPES[sub], t, where, date, proj, "sources"))
    for proj, items in sorted(prs.items(), key=lambda kv: kv[0] or ""):
        items.sort(key=lambda e: (e["date"], e["where"]), reverse=True)
        out += items[:PR_CAP]
        if len(items) > PR_CAP:
            out.append(E("pr", f"{len(items) - PR_CAP} older PR snapshots", "sources/prs/ (grep the ticket key)",
                         items[PR_CAP]["date"], proj, "sources", {"more": True}))
    return out

LINK = re.compile(r"\[([^\]]{3,160})\]\((https?://[^)\s]+)\)")
LINK_TYPES = [(r"atlassian\.net/wiki", "confluence"), (r"docs\.google\.com/document", "google-doc"),
              (r"docs\.google\.com/(spreadsheets|presentation)", "google-sheet"), (r"drive\.google\.com", "drive-file"),
              (r"claude\.ai/(code/)?artifact", "artifact"), (r"figma\.com", "figma"), (r"github\.com/.+/pull/\d+", "pr")]

def project_links(projects):
    if AS_OF:
        return []
    out, seen = [], set()
    for slug, p in sorted(projects.items()):
        prs = []
        for text, url in LINK.findall(p["text"]):
            typ = next((t for rx, t in LINK_TYPES if re.search(rx, url)), None)
            if not typ or (slug, url) in seen: continue
            seen.add((slug, url))
            e = E(typ, text.strip("`* "), url, "", slug, f"wiki/projects/{slug}.md", {"key": url})
            (prs if typ == "pr" else out).append(e)
        out += prs[-PR_CAP:]
    return out

# ---------------------------------------------------------------- session filter

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from capture_sessions import sensitive_match as _sensitive_match, SKIP_SKILLS as _SKIP_SKILLS, \
        human_prompt as _human_prompt, skill_of as _skill_of, WIKI as _FILTER_WIKI, NAMES as _FILTER_NAMES
    FILTER = "capture_sessions"
    _src = "|".join([os.environ.get("CAPTURE_ALLOW_EMPTY_ALLOWLIST", ""), os.environ.get("CAPTURE_SKIP_SKILLS", ""),
                     "\n".join(sorted(_FILTER_NAMES))]).encode()
    try:
        _src += open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "capture_sessions.py"), "rb").read()
    except OSError:
        pass
except ModuleNotFoundError as _e:
    if _e.name != "capture_sessions":
        raise
    _SENSITIVE = re.compile(
        r"perf(ormance)?[- ](review|cycle|rating|calibration)|self[- ](assessment|evaluation)|review cycle"
        r"|promotion|promo (packet|case|doc)|brag doc|\b360\b|peer feedback|feedback (for|about)|career"
        r"|compensation|salary|\bPIP\b|layoff|my manager|skip[- ]level|relationship with|office politics"
        r"|personality|wiki/people/", re.I)
    _SKIP_SKILLS = {"slacker", "comms-coach", "standup", "morning-debrief"}
    def _sensitive_match(t): return _SENSITIVE.search(t)
    def _human_prompt(t):
        t = re.sub(r"<(system-reminder|command-message)>.*?</\1>", "", t, flags=re.S).strip()
        m = re.match(r"<command-name>/?([\w:-]+)</command-name>", t)
        return ("skill" if m or t.startswith("Base directory for this skill:") else "human"), t
    def _skill_of(t):
        m = re.search(r"skills/([\w-]+)", t[:300]) or re.search(r"<command-name>/?([\w:-]+)</command-name>", t)
        return m.group(1).split(":")[-1] if m else None
    FILTER = "builtin"
    _FILTER_WIKI = None
    _src = _SENSITIVE.pattern.encode() + repr(sorted(_SKIP_SKILLS)).encode()
FILTER_ID = f"{FILTER}:{hashlib.sha1(_src).hexdigest()[:10]}"

def session_is_sensitive(path):
    """True when the session's user prompts match the filter. Reads only user turns."""
    try:
        p1 = subprocess.Popen(["grep", "-F", '"type":"user"', path], stdout=subprocess.PIPE)
        p2 = subprocess.Popen(["grep", "-F", "-v", '"tool_use_id"'], stdin=p1.stdout, stdout=subprocess.PIPE)
        p1.stdout.close()
        out, _ = p2.communicate(timeout=60)
        p1.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return True
    first_skill = None
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("isMeta"): continue
        c = (e.get("message") or {}).get("content")
        texts = [c] if isinstance(c, str) else [b.get("text", "") for b in (c or []) if isinstance(b, dict) and b.get("type") == "text"]
        for t in texts:
            kind, body = _human_prompt(t)
            if kind == "skill" and first_skill is None:
                first_skill = _skill_of(body)
            if kind in ("human", "skill", "session") and _sensitive_match((body if kind != "skill" else body[-1500:])[:4000]):
                return True
    return first_skill in _SKIP_SKILLS

# ---------------------------------------------------------------- artifacts

STATE_VERSION = 3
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

class ScanError(Exception):
    pass

def scan_transcript(path, deadline=None):
    """Artifact publishes, list results and Claude Docs creates in one transcript.
    OutOfTime: deadline passed. ScanError: grep failed. Either way the file is retried next run."""
    timeout = max(1.0, deadline - time.time()) if deadline else 120
    try:
        res = subprocess.run(["grep", "-F", "-e", "claude.ai/", "-e", '"name":"Artifact"', "-e", "__batch", path],
                             capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise OutOfTime
    except OSError as ex:
        raise ScanError(str(ex))
    if res.returncode > 1:
        raise ScanError(res.stderr.strip()[:200])
    pending, recs = {}, []
    for line in res.stdout.splitlines():
        if deadline and time.time() > deadline:
            raise OutOfTime
        try:
            e = json.loads(line)
        except ValueError:
            continue
        ts = (e.get("timestamp") or "")[:10]
        content = (e.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict): continue
            if b.get("type") == "tool_use":
                name, inp = b.get("name", ""), b.get("input") or {}
                if name.endswith("Artifact") and inp.get("action") == "list" and inp.get("scope", "mine") in ("mine", "all"):
                    pending[b.get("id")] = {"kind": "list"}
                elif name.endswith("Artifact") and inp.get("action", "publish") == "publish" and not inp.get("asset"):
                    pending[b.get("id")] = {"title": inp.get("title"), "file": inp.get("file_path"), "kind": "artifact"}
                elif name.endswith("__batch") and isinstance(inp.get("container"), dict) and (inp["container"].get("create") or {}).get("name"):
                    pending[b.get("id")] = {"title": inp["container"]["create"]["name"], "file": None, "kind": "claude-doc"}
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                c = b.get("content")
                t = c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))
                p = pending.pop(b["tool_use_id"])
                if p["kind"] == "list":
                    for url, v in parse_artifact_list(t).items():
                        recs.append({"url": url, "title": v["title"], "ts": ts, "kind": "listed",
                                     "list_kind": v["kind"], "updated": v["updated"], "file": ""})
                    continue
                m = ART_URL.search(t)
                if not m or "refused" in t[:200].lower(): continue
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
                             "file": p["file"] or ""})
    return recs

def transcript_files():
    """(path, parent) for top-level transcripts and subagent transcripts (parent = owning session)."""
    out = [(fp, fp) for fp in glob.glob(os.path.join(TRANSCRIPTS, "*", "*.jsonl"))]
    for fp in glob.glob(os.path.join(TRANSCRIPTS, "*", "*", "subagents", "*.jsonl")):
        out.append((fp, os.path.dirname(os.path.dirname(fp)) + ".jsonl"))
    return out

def transcript_artifacts(budget_s=40.0):
    """Parse new or grown transcripts, newest first, until budget_s runs out
    (0 = no limit, None = read the cache only). Leftovers wait for the next run.
    Returns (mined by url, list sightings by url, parsed, pending, seconds)."""
    state_p = os.path.join(CACHE, "transcripts.json")
    state = {}
    if os.path.isfile(state_p):
        try:
            state = json.load(open(state_p, encoding="utf-8"))
        except (OSError, ValueError) as ex:
            warn(f"transcript cache unreadable ({ex}); rebuilding it")
    version = f"{STATE_VERSION}:{FILTER_ID}"
    if state.get("__version__") != version:
        state = {"__version__": version}
    todo = []
    for fp, parent in transcript_files():
        st = stat(fp)
        if not st: continue
        sig = f"{st.st_size}:{int(st.st_mtime)}"
        if (state.get(fp) or {}).get("sig") != sig:
            todo.append((st.st_mtime, fp, parent, sig))
    todo.sort(reverse=True)
    if budget_s is None:
        todo = []
    t0, done, failed = time.time(), 0, 0
    deadline = t0 + budget_s if budget_s else None
    sens_cache = {}
    for _, fp, parent, sig in todo:
        try:
            recs = scan_transcript(fp, deadline)
            if recs:
                if parent not in sens_cache:
                    sens_cache[parent] = session_is_sensitive(parent) if os.path.isfile(parent) else True
                if sens_cache[parent]:
                    recs = []
            state[fp] = {"sig": sig, "recs": recs}
        except OutOfTime:
            break
        except ScanError as ex:
            failed += 1
            if failed <= 3: warn(f"scan failed, retried next run: {fp}: {ex}")
            continue
        done += 1
        if done % 200 == 0:
            save_state(state_p, state)
    save_state(state_p, state)
    by_url, listed = {}, {}
    for fp, s in state.items():
        if fp == "__version__" or not isinstance(s, dict): continue
        for r in s.get("recs", []):
            ts = r.get("ts") or ""
            if r.get("kind") == "listed":
                cur = listed.get(r["url"])
                if not cur:
                    listed[r["url"]] = dict(r, first=ts, last=ts)
                    continue
                if ts and (not cur["first"] or ts < cur["first"]): cur["first"] = ts
                if ts >= cur["last"]: cur.update({k: r[k] for k in ("title", "list_kind", "updated")}, last=ts)
                continue
            cur = by_url.get(r["url"])
            if not cur:
                by_url[r["url"]] = dict(r, first=ts, last=ts)
                continue
            if ts and (not cur["first"] or ts < cur["first"]): cur["first"] = ts
            if ts >= cur["last"]:
                cur["last"] = ts
                if r.get("title"): cur["title"] = r["title"]
    return by_url, listed, done, len(todo) - done, time.time() - t0

def save_state(state_p, state):
    try:
        write_atomic(state_p, json.dumps(state))
    except OSError as ex:
        warn(f"transcript cache not saved: {ex}")

def artifact_entries(mapper, cached_list, list_date, sightings, mined):
    """cached_list: the last full Artifact list (may be empty). A URL is `unlisted` only
    when that list exists and was taken after the URL was last seen elsewhere."""
    out = []
    for url in sorted(set(cached_list) | set(sightings) | set(mined)):
        L, S, M = cached_list.get(url), sightings.get(url), mined.get(url)
        info = L or S or {}
        mt = (M or {}).get("title") or ""
        if M and mt.lower() in GENERIC and M.get("file"):
            mt = os.path.basename(os.path.dirname(M["file"])) + "/" + mt
        title = info.get("title") or mt or url.rsplit("/", 1)[-1]
        kind = info.get("kind") or info.get("list_kind") or ""
        typ = "claude-doc" if ("Docs" in kind or (M or {}).get("kind") == "claude-doc") else \
              "claude-design" if "Design" in kind else "artifact"
        firsts = [d for d in ((M or {}).get("first"), (S or {}).get("first")) if d]
        date = min(firsts) if firsts else (L or {}).get("updated") or (list_date if L else "")
        if not in_window(date): continue
        last_seen = max((M or {}).get("last") or "", (S or {}).get("last") or "")
        upd = max(info.get("updated") or "", (M or {}).get("last") or "")
        note = []
        if info.get("shared") or kind.startswith("shared"): note.append("shared with you")
        if cached_list and not L and AS_OF is None and list_date and last_seen and list_date > last_seen:
            note.append("unlisted")
        if upd and upd != date: note.append(f"updated {upd}")
        proj = mapper.guess(title + " " + (M or {}).get("file", ""))
        out.append(E(typ, title, url + (f" ({'; '.join(note)})" if note else ""), date, proj, "artifact", {"key": url}))
    return out

# ---------------------------------------------------------------- render

TYPE_ORDER = ["spec", "tdd", "prd", "design", "plan", "claude-doc", "artifact", "claude-design", "test-strategy",
              "test-results", "benchmark", "video", "demo-script", "review", "handoff", "confluence", "google-doc",
              "google-sheet", "drive-file", "drive-doc", "figma", "jira", "pr", "doc", "folder"]

def clean(s):
    return re.sub(r"\s+", " ", str(s)).replace(" — ", " - ").replace("—", "-").replace("·", "-").replace("|", "/").strip()

def render(entries, meta):
    groups = {}
    for e in entries:
        groups.setdefault(e["project"] or UNASSIGNED, []).append(e)
    slugs = meta["slugs"]
    order = sorted(g for g in groups if g in slugs) + \
        sorted(g for g in groups if g not in slugs and g != UNASSIGNED) + \
        ([UNASSIGNED] if UNASSIGNED in groups else [])
    counts = {}
    for e in entries:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    fm = ["---", "slug: locators", "type: generated", f"generated: {meta['generated']}",
          f"entries: {len(entries)}", "generator: scripts/build_locators.py"]
    if meta["pending"]:
        fm.append(f"transcripts_pending: {meta['pending']}")
    lines = fm + ["---", "",
             "# Locators", "",
             "> Generated registry of where things live: specs, TDDs, design docs, claude.ai artifacts and Docs, demo "
             "recordings, benchmark reports, test strategies and runs, PR snapshots. Grouped by project. Rebuilt nightly.", "",
             "Do not edit by hand. Rebuild with `python3 scripts/build_locators.py` from the wiki root.", "",
             "Search it before searching the disk: `grep -i '<word>' wiki/locators.md` from the wiki root. Each line is "
             "`type · title — where · date`. `where` is a path (`~` = home), a URL, or both.", "",
             "`unlisted` marks a claude.ai URL missing from the last full artifact list: it is in another org, "
             "renamed, or deleted.", "",
             "Not covered: code in the repos, Slack threads and files, session transcripts as a whole, Confluence "
             "and Drive pages no wiki page links, and claude.ai artifacts from another org that were never opened "
             "on this machine."]
    if meta["pending"]:
        lines += ["", f"{meta['pending']} session transcripts are not parsed yet, so some claude.ai artifacts may be "
                  "missing. Later runs pick them up."]
    if not meta["has_list"]:
        lines += ["", "No cached claude.ai artifact list: artifacts come from session transcripts only."]
    lines += ["", "Counts: " + ", ".join(f"{t} {counts[t]}" for t in TYPE_ORDER if t in counts) + ".", ""]
    for g in order:
        items = groups[g]
        label = f"[[{g}]]" if g in slugs else ("Unassigned" if g == UNASSIGNED else g)
        lines += [f"## {label}", ""]
        items.sort(key=lambda e: (TYPE_ORDER.index(e["type"]) if e["type"] in TYPE_ORDER else 99,
                                  bool(e.get("more")), "".join(chr(0x10FFFF - ord(c)) for c in (e["date"] or "0")),
                                  e["where"]))
        for e in items:
            lines.append(f"- {e['type']} · {clean(e['title'])} — {e['where']}" + (f" · {e['date']}" if e["date"] else ""))
        lines.append("")
    return "\n".join(lines)

# ---------------------------------------------------------------- main

def build(root, as_of=None, budget_s=40.0):
    global AS_OF
    AS_OF = as_of
    if not CACHE:
        set_cache(root)
    configure(root)
    projects = load_projects(root)
    mapper = Mapper(projects)
    list_p = os.path.join(CACHE, "artifacts-list.txt")
    cached_list, list_date = {}, ""
    if os.path.isfile(list_p):
        cached_list = parse_artifact_list(read_head(list_p, 10**7))
        list_date = iso(mtime(list_p))
    mined, sightings, n_new, n_left, secs = transcript_artifacts(None if as_of else budget_s)
    entries = walk_docs(mapper) + walk_videos(mapper) + walk_workspace(mapper) + walk_sources(root, mapper) + \
        project_links(projects) + artifact_entries(mapper, cached_list, list_date, sightings, mined)
    seen, uniq = set(), []
    for e in entries:
        k = (e["type"], e.get("key") or e["where"])
        if k in seen: continue
        seen.add(k); uniq.append(e)
    print(f"entries={len(uniq)} transcripts_parsed={n_new} transcripts_pending={n_left} ({secs:.1f}s) "
          f"artifacts_listed={len(cached_list)} artifacts_mined={len(mined)} filter={FILTER_ID}", file=sys.stderr)
    return uniq, {"slugs": set(projects), "pending": n_left, "has_list": bool(cached_list)}

def lock():
    os.makedirs(CACHE, exist_ok=True)
    fh = open(os.path.join(CACHE, ".lock"), "w")
    deadline = time.time() + 120
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except BlockingIOError:
            if time.time() > deadline:
                print("another build_locators run holds the lock; skipped", file=sys.stderr)
                sys.exit(3)
            time.sleep(1)

def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--wiki-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--as-of", help="keep only entries dated on or before YYYY-MM-DD (backtests); writes no page")
    ap.add_argument("--json", help="also write entries as JSON to this path")
    ap.add_argument("--artifacts-list", help="text of an Artifact list call; replaces the cached list")
    ap.add_argument("--transcript-budget", type=float, default=40.0,
                    help="seconds to spend parsing new transcripts (0 = no limit); the rest wait for the next run")
    ap.add_argument("--dry-run", action="store_true", help="print the page instead of writing it")
    a = ap.parse_args()
    if _FILTER_WIKI and os.path.realpath(_FILTER_WIKI) != os.path.realpath(a.wiki_root):
        print(f"build_locators: the session filter reads the people allowlist of {_FILTER_WIKI}, not "
              f"{a.wiki_root}; set WIKI_ROOT to the wiki you build for", file=sys.stderr)
        sys.exit(4)
    set_cache(a.wiki_root)
    held = lock()
    try:
        if a.artifacts_list:
            text = read_head(a.artifacts_list, 10**7)
            if parse_artifact_list(text):
                write_atomic(os.path.join(CACHE, "artifacts-list.txt"), text)
            else:
                warn("no artifact lines in --artifacts-list; kept the cached list")
        entries, meta = build(a.wiki_root, a.as_of, a.transcript_budget)
        if a.json:
            write_atomic(os.path.abspath(a.json), json.dumps(entries, indent=1))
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
            write_atomic(out_p, page)
            print(f"locators: {len(entries)} entries, written ({len(page)//1024} KB)")
        else:
            print(f"locators: {len(entries)} entries, unchanged")
    except Exception as ex:
        print(f"build_locators failed, page left as it was: {type(ex).__name__}: {ex}", file=sys.stderr)
        sys.exit(1)
    finally:
        held.close()

if __name__ == "__main__":
    main()
