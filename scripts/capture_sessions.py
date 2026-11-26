#!/usr/bin/env python3
"""Digest Claude Code session transcripts for the wiki-capture pass.

Reads ~/.claude/projects/*/*.jsonl (top-level sessions only; subagent
transcripts live in per-session subfolders and are never read), keeps the
events whose timestamp falls in [--since, --until), and prints one compact
digest per interactive session. The model reads these digests, never the raw
transcripts.

Sessions are dropped before any text reaches the digest when they are
scheduled tasks, bench runs, wiki maintenance, people-facing skills, trivial,
or when a user prompt matches the sensitivity filter. Only the skip counts
are reported for those.

Usage:
  capture_sessions.py --since 2026-11-25T00:00 [--until 2026-11-26T00:00]
                      [--format md|json] [--root ~/.claude/projects]
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

HOME = os.path.expanduser("~")
WIKI = os.environ.get("WIKI_ROOT", os.path.join(HOME, "wiki"))
REPOS_ROOT = os.environ.get("CAPTURE_REPOS_ROOT", os.path.join(HOME, "dev"))

SKIP_PROJECT = re.compile(os.environ.get("CAPTURE_SKIP_PROJECTS", r"-cache-|bench"))
SKIP_SKILLS = {
    "wiki-query", "wiki-inbox", "wiki-ingest", "wiki-bootstrap", "wiki-eval",
    "wiki-capture", "explain-usage", "keybindings-help", "statusline-setup",
} | set(filter(None, os.environ.get("CAPTURE_SKIP_SKILLS", "").split(",")))
# Prompts about people, reviews of people, or career content. A match drops
# the whole session: nothing from it reaches the model.
SENSITIVE = re.compile(
    r"perf(ormance)?[- ](review|cycle|rating|calibration)|self[- ](assessment|evaluation)"
    r"|review cycle|calibration (meeting|session|committee)"
    r"|\b(my|his|her|their) promotion\b|promotion (case|packet|cycle|committee|criteria)|promo (packet|case|doc)"
    r"|brag doc|\b360 (review|feedback)|peer feedback|feedback (for|about) (him|her|them|[A-Z][a-z]+\b(?! (on|in) (the|this|my) (pr|doc|code)))"
    r"|career|compensation|salary|\bPIP\b|layoff|my manager|skip[- ]level"
    r"|relationship with|office politics|people[- ]pattern|personality"
    r"|how (do|does|should) (i|I) (approach|handle|deal with|manage) [A-Z][a-z]+"
    r"|what does [A-Z][a-z]+ think of me|wiki/people/",
    re.I,
)

EVAL_WORDS = (r"output|productivity|performance|impact|velocity|underperform\w*|struggl\w*|attitude"
              r"|behaviou?r|morale|effort|commitment|reliab\w*|competen\w*|trust\w*|frustrat\w*"
              r"|talking points|make things right")
PEOPLE_EVAL = re.compile(
    r"\b(pod|team|engineer|person|people|manager|lead)('s|s)? (output|productivity|performance|impact|velocity)"
    r"|output (difference|gap)|low[- ]performer|high[- ]performer|underperform|talking points"
    r"|make things right|morale",
    re.I,
)


def allowlist_names():
    """First names, full names and handles from the people allowlist."""
    names = set()
    try:
        with open(os.path.join(WIKI, "wiki/people/allowlist.md"), encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r'- U\w+ ([\w-]+) "([^"]+)"', line)
                if m:
                    names.add(m.group(2))
                    names.add(m.group(2).split()[0])
    except OSError:
        pass
    owner = os.environ.get("WIKI_OWNER_NAME")
    if owner:
        names.discard(owner)
    return sorted((n for n in names if len(n) > 2), key=len, reverse=True)


NAMES = allowlist_names()
_NAMES_RX = "|".join(map(re.escape, NAMES))
NAME_EVAL = re.compile(
    r"\b(" + _NAMES_RX + r")('s)?\b.{0,80}\b(?i:" + EVAL_WORDS + r")\b"
    r"|\b(?i:" + EVAL_WORDS + r")\b.{0,40}\b(" + _NAMES_RX + r")\b",
    re.S,
) if NAMES else None


def sensitive_match(text):
    for rx in (SENSITIVE, PEOPLE_EVAL, NAME_EVAL):
        if rx is None:
            continue
        m = rx.search(text)
        if m and not re.fullmatch(r"self[- ]review", m.group(0), re.I):
            return m
    return None

DOC_EXT = (".md", ".html", ".pdf", ".csv", ".xlsx", ".pptx", ".docx", ".ipynb")
MEDIA_EXT = (".mp4", ".mov", ".webm", ".gif", ".m4a", ".mp3")
OUT_EXT = DOC_EXT + MEDIA_EXT + (".json", ".jsonl", ".txt", ".svg", ".png")
PATH_RE = re.compile(r"(?:~|/Users/[\w.-]+|/home/[\w.-]+)/[^\s'\"`<>|;&()\[\]{}]+")
PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
ARTIFACT_URL = re.compile(r"https://claude\.ai/[\w/-]*artifact/[\w-]+")
JIRA_KEY = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,6})\b")
CONFLUENCE_URL = re.compile(r"https://[\w.-]+\.atlassian\.net/wiki/[^\s\"')]+")
FOUND_URL = re.compile(
    r"https://(?:claude\.ai/[\w/-]*artifact/[\w-]+|[\w.-]+\.atlassian\.net/(?:wiki/[^\s)\]\"'>]+|browse/[A-Z][A-Z0-9]+-\d+)"
    r"|(?:drive|docs)\.google\.com/[^\s)\]\"'>]+|[\w.-]+\.slack\.com/files/[^\s)\]\"'>]+)")
TS_RE = re.compile(r'"timestamp":\s*"([0-9T:.\-]+Z?)"')
NOISE_DIRS = ("/private/tmp", "/tmp/", "/.claude/projects/", "/node_modules/",
              "/.git/", "/tool-results/", "/scratch-workspaces/", "/.cache/",
              "/Library/Caches/", "/screenshots/", "/frames/")


def parse_ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def local_dt(s):
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.astimezone()
    return d


def text_blocks(content):
    if isinstance(content, str):
        return [content]
    out = []
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                out.append(b.get("text", ""))
    return out


def result_text(block):
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


STRIP_TAGS = re.compile(r"<(system-reminder|local-command-caveat|command-message|ide_[a-z_]+)>.*?</\1>", re.S)


def clean_user_text(t):
    t = STRIP_TAGS.sub("", t).strip()
    return t


def human_prompt(t):
    """Return (kind, text). kind in human|skill|scheduled|session|notification|empty."""
    t = clean_user_text(t)
    if not t:
        return "empty", ""
    if t.startswith("<scheduled-task"):
        return "scheduled", t
    if t.startswith("Base directory for this skill:"):
        return "skill", t
    if t.startswith(("<task-notification", "[Request interrupted", "<local-command-stdout",
                     "<bash-", "Caveat:", "[Usage limit")):
        return "notification", t
    if "[Subagent hand-back]" in t[:400] or t.startswith("<agent-message"):
        return "notification", t
    if t.startswith(("Another Claude session sent a message", "<cross-session-message",
                     "<side-sessions-event", "<ci-monitor-event")):
        return "session", t
    m = re.match(r"<command-name>/?([\w:-]+)</command-name>", t)
    if m or "<command-name>" in t[:200]:
        return "skill", t
    return "human", t


def skill_of(t):
    m = re.search(r"skills/([\w-]+)", t[:300]) or re.search(r"<command-name>/?([\w:-]+)</command-name>", t)
    return m.group(1).split(":")[-1] if m else None


def short(t, n):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def tidy_path(p):
    return p.replace(HOME, "~")


def is_noise_path(p):
    full = p.replace("~", HOME, 1)
    return any(d in full for d in NOISE_DIRS)


def repo_of(path):
    full = path.replace("~", HOME, 1)
    m = re.search(re.escape(REPOS_ROOT) + r"/([\w.-]+)", full)
    if m:
        return m.group(1)
    m = re.search(r"/\.claude/skills/([\w-]+)", full)
    if m:
        return "skill:" + m.group(1)
    return None


class Session:
    def __init__(self, path):
        self.path = path
        self.id = os.path.basename(path)[:-6]
        self.proj = os.path.basename(os.path.dirname(path))
        self.title = None
        self.cwd = None
        self.branch = None
        self.start = None
        self.end = None
        self.prompts = []          # (kind, text) in window
        self.first_any_prompt = None
        self.skills = []
        self.tool_calls = 0
        self.writes = {}           # path -> tool
        self.bash_paths = set()
        self.prs_created = []
        self.prs_merged = []
        self.artifacts = []
        self.jira = []
        self.confluence = []
        self.slack_uploads = []
        self.slack_sent = 0
        self.drive = []
        self.recap = None
        self.final = None
        self.usage = [0, 0, 0, 0]  # in, cache_read, cache_create, out
        self.pending = {}          # tool_use_id -> (name, input)
        self.sensitive_hit = None
        self.links = []            # URLs the assistant cited in its replies
        self.sidechain_only = True


def load(path, since, until, seen_uuids):
    s = Session(path)
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            if s.first_any_prompt is not None and '"custom-title"' not in line[:40]:
                mt = TS_RE.search(line[-400:]) or TS_RE.search(line[:600])
                if mt:
                    ts = parse_ts(mt.group(1))
                    if ts is not None and (ts < since or ts >= until):
                        continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            typ = e.get("type")
            if typ == "custom-title":
                s.title = e.get("customTitle") or s.title
                continue
            if typ not in ("user", "assistant"):
                continue
            if e.get("isSidechain"):
                continue
            m = e.get("message") or {}
            content = m.get("content")
            if s.first_any_prompt is None and typ == "user":
                for t in text_blocks(content):
                    k, txt = human_prompt(t)
                    if k != "empty":
                        s.first_any_prompt = (k, txt)
                        break
            ts = parse_ts(e.get("timestamp"))
            if ts is None or ts < since or ts >= until:
                continue
            u = e.get("uuid")
            if u:
                if u in seen_uuids:
                    continue
                seen_uuids.add(u)
            s.sidechain_only = False
            s.start = s.start or ts
            s.end = ts
            s.cwd = e.get("cwd") or s.cwd
            s.branch = e.get("gitBranch") or s.branch
            if typ == "assistant":
                us = m.get("usage") or {}
                s.usage[0] += us.get("input_tokens", 0) or 0
                s.usage[1] += us.get("cache_read_input_tokens", 0) or 0
                s.usage[2] += us.get("cache_creation_input_tokens", 0) or 0
                s.usage[3] += us.get("output_tokens", 0) or 0
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and b.get("text", "").strip():
                        s.final = b["text"]
                        for u in FOUND_URL.findall(b["text"]):
                            u = u.rstrip(".,;:")
                            if u not in s.links:
                                s.links.append(u)
                    elif b.get("type") == "tool_use":
                        on_tool_use(s, b)
            else:
                if isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            on_tool_result(s, b)
                for t in text_blocks(content):
                    k, txt = human_prompt(t)
                    if k == "empty":
                        continue
                    s.prompts.append((k, txt))
                    if k == "skill":
                        sk = skill_of(txt)
                        if sk:
                            s.skills.append(sk)
    return s


def on_tool_use(s, b):
    s.tool_calls += 1
    name = b.get("name", "")
    inp = b.get("input") or {}
    s.pending[b.get("id")] = (name, inp)
    base = name.split("__")[-1]
    if name in ("Write", "Edit", "NotebookEdit", "MultiEdit"):
        p = inp.get("file_path") or inp.get("notebook_path")
        if p:
            s.writes[tidy_path(p)] = name
    elif name == "Bash":
        cmd = inp.get("command", "")
        for mm in PATH_RE.finditer(cmd):
            p = mm.group(0).rstrip(".,:")
            if p.lower().endswith(OUT_EXT):
                s.bash_paths.add(tidy_path(p))
    elif name == "Skill":
        sk = (inp.get("skill") or "").split(":")[-1]
        if sk:
            s.skills.append(sk)
    elif base == "wrap_up":
        if inp.get("recap"):
            s.recap = inp["recap"]
    elif base == "slack_complete_file_upload":
        s.slack_uploads.append(inp.get("title") or "file")
    elif base in ("slack_send_message", "slack_schedule_message", "slack_send_message_draft"):
        s.slack_sent += 1


def on_tool_result(s, b):
    name, inp = s.pending.pop(b.get("tool_use_id"), (None, None))
    if not name:
        return
    txt = result_text(b)
    base = name.split("__")[-1]
    if b.get("is_error"):
        return
    if name == "Bash":
        cmd = inp.get("command", "")
        if re.search(r"\bgh pr create\b", cmd):
            for mm in PR_URL.finditer(txt):
                s.prs_created.append(f"{mm.group(1).split('/')[-1]}#{mm.group(2)}")
            t = re.search(r"--title[= ]+(\"[^\"]+\"|'[^']+')", cmd)
            if t and s.prs_created:
                s.prs_created[-1] += " " + short(t.group(1).strip("\"'"), 90)
        if re.search(r"\bgh pr merge\b", cmd):
            m = re.search(r"gh pr merge\s+(\d+)", cmd)
            r = re.search(r"--repo[= ]+\S*/([\w.-]+)", cmd)
            if m:
                s.prs_merged.append(f"{r.group(1) if r else '?'}#{m.group(1)}")
    elif name == "Artifact":
        act = inp.get("action") or "publish"
        if act == "publish" and not inp.get("asset"):
            urls = ARTIFACT_URL.findall(txt)
            fp = inp.get("file_path") or ""
            title = inp.get("title") or html_title(fp) or os.path.basename(fp) or inp.get("type_url", "")
            if urls:
                s.artifacts.append(f"{short(title, 80)} — {urls[0]}")
    elif base == "createJiraIssue":
        keys = JIRA_KEY.findall(txt)
        summ = inp.get("summary") or (inp.get("fields") or {}).get("summary") or ""
        if keys:
            s.jira.append(f"{keys[0]} {short(summ, 90)}")
    elif base in ("createConfluencePage", "updateConfluencePage", "createConfluenceContent", "updateConfluenceContent"):
        urls = CONFLUENCE_URL.findall(txt)
        title = inp.get("title") or ""
        if not title:
            m = re.search(r'"title"\s*:\s*"([^"]{3,120})"', txt)
            title = m.group(1) if m else ""
        page = inp.get("pageId") or inp.get("contentId") or inp.get("id") or ""
        if not urls and page:
            m = re.search(r"https://[\w.-]+\.atlassian\.net", txt)
            urls = [f"{m.group(0)}/wiki/pages/{page}" if m else f"confluence page {page}"]
        verb = "created" if base.startswith("create") else "updated"
        entry = f"{verb}: {short(title, 80)} {urls[0] if urls else ''}".strip()
        if entry not in s.confluence:
            s.confluence.append(entry)
    elif base == "create_file":
        n = inp.get("name") or inp.get("title")
        if n:
            s.drive.append(short(n, 80))


def html_title(fp):
    try:
        with open(fp, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4000)
        m = re.search(r"<title>(.*?)</title>", head, re.S | re.I)
        return m.group(1).strip() if m else None
    except OSError:
        return None


def produced_files(s, since, until):
    """Doc and media files written in the window, by Write/Edit or by Bash."""
    docs, media, code = [], [], {}
    lo = since.timestamp() - 60
    hi = until.timestamp() + 6 * 3600
    cands = set(s.writes) | s.bash_paths
    for p in sorted(cands):
        if is_noise_path(p):
            continue
        full = p.replace("~", HOME, 1)
        low = p.lower()
        if p in s.writes and not low.endswith(DOC_EXT + MEDIA_EXT):
            r = repo_of(p) or "other"
            code[r] = code.get(r, 0) + 1
            continue
        if not low.endswith(DOC_EXT + MEDIA_EXT):
            continue
        try:
            mt = os.path.getmtime(full)
        except OSError:
            continue
        if p not in s.writes and not (lo <= mt <= hi):
            continue
        (media if low.endswith(MEDIA_EXT) else docs).append(p)
    return docs, media, code


def classify(s):
    """Return a skip reason, or None to keep."""
    if SKIP_PROJECT.search(s.proj):
        return "bench"
    if s.sidechain_only or s.start is None:
        return "no-activity"
    first = s.first_any_prompt or ("empty", "")
    if first[0] == "scheduled" or any(k == "scheduled" for k, _ in s.prompts):
        return "scheduled"
    if "wiki-nightly" in first[1][:400]:
        return "scheduled"
    if s.skills and s.skills[0] in SKIP_SKILLS:
        return "people-or-wiki-skill"
    if first[0] == "skill" and skill_of(first[1]) in SKIP_SKILLS:
        return "people-or-wiki-skill"
    checks = [("human", s.title or "")]
    if s.first_any_prompt:
        checks.append(s.first_any_prompt)
    for k, t in checks + s.prompts:
        if k not in ("human", "skill", "session"):
            continue
        body = t if k != "skill" else t[-1500:]
        m = sensitive_match(body[:4000])
        if m:
            s.sensitive_hit = short(body[max(0, m.start() - 80):m.end() + 80], 200)
            return "sensitive"
    humans = [t for k, t in s.prompts if k in ("human", "session")]
    has_output = s.prs_created or s.artifacts or s.jira or s.confluence or s.writes or s.slack_uploads
    if not humans and not (s.skills and has_output):
        return "no-human-prompt"
    if s.tool_calls < 3 and not has_output:
        return "trivial"
    return None


def digest(s, since, until):
    docs, media, code = produced_files(s, since, until)
    humans = [t for k, t in s.prompts if k in ("human", "session")]
    first = s.first_any_prompt[1] if s.first_any_prompt else ""
    first_kind = s.first_any_prompt[0] if s.first_any_prompt else ""
    if first_kind == "skill":
        first = f"/{skill_of(first)} " + (humans[0] if humans else "")
    d = {
        "id": s.id[:8],
        "path": tidy_path(s.path),
        "title": s.title,
        "cwd": tidy_path(s.cwd or ""),
        "branch": s.branch,
        "window": f"{s.start.astimezone():%m-%d %H:%M}–{s.end.astimezone():%H:%M}",
        "continued": bool(s.prompts) and (s.first_any_prompt or ("", ""))[1] != s.prompts[0][1],
        "first_prompt": short(first, 500),
        "later_prompts": [short(t, 160) for t in humans[1:5] if len(t.strip()) > 3],
        "n_user_prompts": len(humans),
        "skills": sorted(set(s.skills)),
        "prs_created": s.prs_created,
        "prs_merged": s.prs_merged,
        "jira_created": s.jira,
        "artifacts": s.artifacts,
        "confluence": s.confluence,
        "drive": s.drive,
        "slack_uploads": s.slack_uploads,
        "slack_messages_sent": s.slack_sent,
        "links": [u for u in s.links if not any(u in x for x in s.artifacts + s.confluence + s.jira)][-12:],
        "docs": docs[:15],
        "media": media[:10],
        "code_edits": code,
        "recap": short(s.recap, 400) if s.recap else None,
        "final": short(s.final, 900) if s.final else None,
        "tokens": {"in": s.usage[0], "cache_read": s.usage[1], "cache_create": s.usage[2], "out": s.usage[3]},
    }
    return d


def signal(d):
    return (3 * (len(d["prs_created"]) + len(d["artifacts"]) + len(d["jira_created"]) + len(d["confluence"]))
            + 2 * (len(d["media"]) + len(d["docs"]) + len(d["drive"])) + len(d["slack_uploads"])
            + (1 if d["recap"] else 0))


def render_session(d):
    out = []
    head = " · ".join(x for x in [d["id"], d["title"] or "", d["cwd"], d["branch"] or "", d["window"]] if x)
    out.append(f"## {head}")
    if d["continued"]:
        out.append("- (continued from an earlier day)")
    out.append(f"- Prompt: {d['first_prompt']}")
    for t in d["later_prompts"]:
        out.append(f"  - then: {t}")
    for key, label in [("prs_created", "PRs opened"), ("prs_merged", "PRs merged"),
                       ("jira_created", "Jira created"), ("artifacts", "Artifacts"),
                       ("confluence", "Confluence"), ("drive", "Drive files"),
                       ("slack_uploads", "Slack uploads"), ("links", "Links cited"), ("docs", "Docs"), ("media", "Media")]:
        if d.get(key):
            out.append(f"- {label}: " + "; ".join(d[key]))
    if d["code_edits"]:
        out.append("- Code edits: " + ", ".join(f"{k} {v}" for k, v in d["code_edits"].items()))
    if d["skills"]:
        out.append("- Skills: " + ", ".join(d["skills"]))
    if d["recap"]:
        out.append(f"- Recap: {d['recap']}")
    if d["final"]:
        out.append(f"- Final: {d['final']}")
    out.append("")
    return "\n".join(out)


def render_md(digests, skipped, since, until, budget):
    out = [f"# Session digests {since.astimezone():%Y-%m-%d %H:%M} → {until.astimezone():%Y-%m-%d %H:%M}", ""]
    total = len(digests) + sum(skipped.values())
    sk = ", ".join(f"{k} {v}" for k, v in sorted(skipped.items(), key=lambda x: -x[1])) or "none"
    out += [f"Kept {len(digests)} of {total} sessions. Skipped: {sk}.", ""]
    ranked = sorted(digests, key=lambda d: -signal(d))
    keep, deferred, used = set(), [], 0
    for d in ranked:
        body = render_session(d)
        if budget and used + len(body) > budget:
            deferred.append(d["id"])
            continue
        keep.add(d["id"])
        used += len(body)
    if deferred:
        out += [f"DEFERRED (over the {budget}-char budget, lowest signal first): " + ", ".join(deferred), ""]
    for d in digests:
        if d["id"] in keep:
            out.append(render_session(d))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="ISO local or UTC timestamp")
    ap.add_argument("--until", help="default: now")
    ap.add_argument("--root", default=os.path.join(HOME, ".claude/projects"))
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--show-sensitive", action="store_true",
                    help="audit only: include the matched text of dropped sensitive sessions in json output")
    ap.add_argument("--budget-chars", type=int, default=60000,
                    help="md only: cap the digest; lowest-signal sessions are listed as deferred (0 = no cap)")
    a = ap.parse_args()
    since = local_dt(a.since)
    until = local_dt(a.until) if a.until else dt.datetime.now().astimezone()

    files = []
    for f in glob.glob(os.path.join(a.root, "*", "*.jsonl")):
        try:
            if os.path.getmtime(f) >= since.timestamp():
                files.append(f)
        except OSError:
            pass
    # Forks copy their parent's prefix; the largest file claims shared events.
    files.sort(key=lambda f: -os.path.getsize(f))
    seen = set()
    digests, skipped, sensitive = [], {}, []
    for f in files:
        s = load(f, since, until, seen)
        if s is None:
            continue
        why = classify(s)
        if why:
            if why != "no-activity":
                skipped[why] = skipped.get(why, 0) + 1
            if why == "sensitive":
                sensitive.append({"id": s.id[:8], "hit": s.sensitive_hit} if a.show_sensitive else s.id[:8])
            continue
        digests.append(digest(s, since, until))
    digests.sort(key=lambda d: d["window"])
    if a.format == "json":
        json.dump({"since": since.isoformat(), "until": until.isoformat(), "skipped": skipped,
                   "sensitive_ids": sensitive, "sessions": digests}, sys.stdout, indent=1)
    else:
        print(render_md(digests, skipped, since, until, a.budget_chars))


if __name__ == "__main__":
    main()
