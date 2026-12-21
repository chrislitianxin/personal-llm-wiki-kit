#!/usr/bin/env python3
"""Digest Claude Code session transcripts for the wiki-capture pass.

Reads ~/.claude/projects/*/*.jsonl (top-level sessions only; subagent
transcripts live in per-session subfolders and are never read), keeps the
events whose timestamp falls in [--since, --until), and prints one compact
digest per interactive session. The model reads these digests, never the raw
transcripts.

Sessions are dropped before any text reaches the digest when they are
scheduled tasks, bench runs, wiki maintenance, people-facing skills or
trivial. The sensitivity gate fails closed: a session is dropped when any
human prompt in the whole transcript (inside or outside the window) matches,
when its rendered digest matches, or when it shares events with a dropped
session. Only the skip counts are reported for those.

Usage:
  capture_sessions.py --since 2026-11-25T00:00 [--until 2026-11-26T00:00]
                      [--format md|json] [--root ~/.claude/projects]
  capture_sessions.py --check FILE   # exit 1 if any line names a person or
                                     # matches the sensitivity filter

Exit codes: 0 ok, 1 --check hit, 2 transcripts folder missing,
3 people allowlist missing or empty (pass --allow-empty-allowlist to run
without the name filter).
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

HOME = os.path.expanduser("~")
WIKI = os.environ.get("WIKI_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPOS_ROOT = os.environ.get("CAPTURE_REPOS_ROOT", os.path.join(HOME, "dev"))
OWNER = os.environ.get("WIKI_OWNER_NAME", "")

SKIP_PROJECT = re.compile(os.environ.get("CAPTURE_SKIP_PROJECTS", r"-cache-|bench"))
# Wiki and tooling skills drop a session only when it starts with one.
FIRST_SKIP_SKILLS = {
    "wiki-query", "wiki-inbox", "wiki-ingest", "wiki-bootstrap", "wiki-eval", "wiki-capture",
    "explain-usage", "keybindings-help", "statusline-setup",
}
# People-facing skills drop a session wherever they appear in it.
PEOPLE_SKILLS = {
    "morning-debrief", "slacker", "comms-coach", "standup", "one-on-one", "perf-review",
} | set(filter(None, os.environ.get("CAPTURE_SKIP_SKILLS", "").split(",")))
PEOPLE_SKILL_RE = re.compile(r"perf|1-?on-?1|one-on-one|1-1|calibrat|promo|hiring|interview|people"
                             r"|career|coach|brag|360|standup|slack|debrief|feedback-for|review-cycle", re.I)
SKIP_SKILLS = FIRST_SKIP_SKILLS | PEOPLE_SKILLS


def is_people_skill(name):
    name = (name or "").split(":")[-1]
    return name in PEOPLE_SKILLS or bool(PEOPLE_SKILL_RE.search(name)) and name not in FIRST_SKIP_SKILLS

NAME = r"(?-i:[A-Z][a-z]+)"
NOT_THING = (r"(?!(?:this|the|that|my|our|a|an|these|those|your|its)\s+(?:prs?|diffs?|changes?|code|docs?|design|page"
             r"|cards?|skills?|prompts?|ui|api|spec|plan|draft|tools?|tests?|branch|commit|feature|component)\b)"
             r"(?!(?:this|that|it)\b)")
SENSITIVE = re.compile(
    r"\bperf(ormance)?[- ](cycle|rating|calibration)"
    r"|\bperf(ormance)?[- ]review(?!\s+(of|on|for)\s+(the|this|our|a|an)\s+(?!(team|org|group|pod|squad|reports?)\b)\S)"
    r"|\b(annual|year[- ]end|mid[- ]year|end[- ]of[- ]year|quarterly|h[12]|year) (perf(ormance)? )?review"
    r"|\bperf(ormance)? review (for|of|notes for|notes on) " + NAME +
    r"|" + NAME + r"'s (perf(ormance)?|annual|year[- ]end|mid[- ]year) review"
    r"|self[- ](assessment|evaluation)|review cycle|calibration (meeting|session|committee|notes)"
    r"|\b(my|his|her|their|your) promotion\b|promotion (case|packet|cycle|committee|criteria|to (senior|staff|lead|principal|manager))"
    r"|\b(be|get|got|getting|being|was|were) promoted\b(?! to (round|stage|step|staging|prod|production|main|the next|the full))|\bpromoted to (senior|staff|lead|principal|manager|l\d)"
    r"|\bready (to be promoted|for promotion)|\bup for promotion|promo (packet|case|doc)|not ready for (senior|staff|promotion)"
    r"|brag doc|\b360[- ](review|feedback|degree)|\b(a|her|his|my|their) 360\b(?![\s-]*(px|deg|°|x\b|ms\b|h\b|\d))"
    r"|peer feedback|\b(meets|exceeds|below) expectations"
    r"|feedback (for|about) " + NOT_THING + r"|feedback (to|on) (him|her|them)\b" +
    r"|\bcareers?\b(?![ -]?(page|site|portal|section|link|footer|header))"
    r"|\bcompensation\b|\bsalar(y|ies)\b|(?-i:\bPIP\b)"
    r"|performance improvement plan|\blayoffs?\b|\b(fire|terminate|let go of) (him|her|them)\b"
    r"|\bmy manager\b|skip[- ]level|relationship with (?!(the|a|an|its|this|that|each|every|other|another|our)\b)"
    r"|\b(my|our|their) relationship\b|office politics|people[- ]pattern|personality"
    r"|how (do|does|should) (i|we) (approach|handle|deal with|manage|talk to|push back on) " + NAME +
    r"|what does " + NAME + r" think of (me|my)"
    r"|\b1[:-]1s? (with|prep|notes|agenda|doc)\b|\b(my|our|weekly|biweekly|next|skip) 1[:-]1s?\b|(?:^|/)1-1s?/"
    r"|\bone[- ]on[- ]ones?\b|\b1[- ]?on[- ]?1s?\b"
    r"|interview (feedback|notes|debrief|loop|panel|scorecard)|\b(no[- ]hire|strong hire|lean (no[- ])?hire)\b"
    r"|hiring (decision|committee)|\bcandidate " + NAME + r"|\bnew hire\b"
    r"|missing deadlines|underdeliver\w*|underperform\w*|\b(low|high)[- ]performer"
    r"|\b(his|her) (work|attitude|performance|output|behaviou?r|effort|communication|ownership|growth|level)\b"
    r"|\b(raise|bring) (it|this|that) (up )?with (him|her|them)\b|\b(talk|speak) to (him|her) about\b"
    r"|\b(he|she|they)('s| is| are| has| have)? (been )?not (been )?good enough\b|\b(he|she|they) keeps (shipping|missing|breaking|dropping)\b"
    r"|(?-i:\b[A-Z][a-z]+) keeps (missing|breaking|dropping)\b(?! (frames|packets|connections?|requests|messages|events)\b)"
    r"|\b(growth|development|improvement) plan\b"
    r"|wiki/people/|\bpeople[- ]notes\b|calibration notes"
    # Judgments of people phrased without review words.
    r"|\bdirect reports?\b|\b(my|his|her|their) report (wants|asked|seems|keeps|told|said|quit|resigned|is (struggling|burn\w+|underperform\w*|leaving|on leave|upset|frustrated|unhappy))\b|\b(my|his|her|their) reports\b(?!\s+(on|about|for|of|folder|dir|directory|page|template|script|card|tab)\b)"
    r"|\b(on|in) (my|our|the) team (is|are|was|who)\b|\b(weakest|strongest|worst|best) (engineer|person|member|report|performer|hire)s?\b"
    r"|\bflight risk\b|\bcoasting\b|\bdisengaged\b|\b(he|she|they)('s| is| are| seems| seem| has been| have been)? (totally |completely )?checked out\b|\bpull(ing|s)? (his|her|their) weight\b"
    r"|\bnot (senior|experienced|strong|technical) enough\b|\b(isn't|is not|not|aren't) ready to (lead|own|manage|run)\b"
    r"|\bmove (him|her|them) off\b|\b(he|she) (hasn't|has not|hasnt) (shipped|delivered|done|finished) (anything|much)\b"
    r"|\bslow (on|with) (reviews|prs|tickets|replies)\b|\b(code|work|design)s? quality has\b|\btheir (designs?|code|work) (is|are) not good\b"
    # Hiring.
    r"|\bonsite (for|with|debrief|feedback|loop)\b|\b(extend|make|made|rescind) (an |the )?offer\b|\bapplicants?\b|\bfinalists?\b"
    r"|\bcandidates? for the (\w+ )?(role|position|req|opening)\b|\brejection (email|letter|note)\b|\bheadcount\b"
    r"|\bbackfill (him|her|them|(the|a|her|his|their) (role|position|req|seat|hire))\b|\bwho (we|to) backfill\b|\bbackfill (hire|req|role|position)s?\b"
    # Health, leave, personal life.
    r"|\b(medical|parental|maternity|paternity|sick|bereavement|stress|mental health) leave\b|\bburn(ed|t)?[- ]?out\b"
    r"|\bfamily emergency\b|\b(health|mental health) (issue|problem|condition)s?\b|\bdiagnosed with\b|\b(a|her|his|their|my) diagnosis\b"
    # Reorgs and departures.
    r"|\b(the|a|our|team|org|pod|company|upcoming|next|recent)[- ]reorg(anization)?s?\b|\breorg(anization)? (plan|announcement|news|rumou?rs?)\b|\bwho moves to\b|\b(his|her|their|\w+'s) departure\b|\bdepartures? (from|of|on|in) (the |our |a )?(\w+ )?(team|company|org|pod|group)\b"
    r"|\b(team|org|pod)[- ]departures?\b|\bafter the departures\b"
    r"|\b(team|people|engineer|report)s? ratings?\b",
    re.I,
)
PEOPLE_EVAL = re.compile(
    r"\b(pod's|pods'|(team|engineer|person|people|manager|lead)('s|s)?) (output|productivity|performance|impact|velocity)\b"
    r"(?!\s+(analysis|dashboards?|reports?|charts?|graphs?|metrics?|tests?|widgets?|data|tab|panel)\b)"
    r"|output (difference|gap)|talking points|make things right|\bmorale\b",
    re.I,
)
EVAL_CORE = (r"(?:output|productivity|performance|impact|velocity|underperform\w*|underdeliver\w*|struggl\w*"
             r"|attitude|behaviou?r|morale|commitment|reliab\w*|competen\w*|trust\w*|frustrat\w*"
             r"|deadlines?|rating|promot\w*|talking points|growth|ownership|good enough|weight|senior enough"
             r"|checked out|disengaged|coasting)")
# Words that judge a person only as "<name>'s ...": near a name in a PR thread they are routine.
EVAL_POSSESSIVE = r"(?:quiet\w*|concerns?|quality|missed)"
# A technical noun after the word makes it a thing, not a judgment: "impact analysis".
EVAL_WORDS = (EVAL_CORE + r"(?!\s+(?:analysis|dashboards?|charts?|graphs?|metrics?|tests?|budgets?|benchmarks?|numbers"
              r"|data|tab|panel|widget|regression|logs?|gates?|checks?|section)\b)")
ALLOWLIST_LINE = re.compile(r'^\s*[-*]\s+(?:(\S+)\s+)?([a-z][\w.@-]*)\s+"([^"]+)"')
CANDIDATE_HANDLE = re.compile(r"`([a-z]{2,}(?:-[a-z]{2,}){1,3})`")
# A candidate bullet marked this way (a bot, a team alias) adds no names.
NOT_A_PERSON = re.compile(r"\bnot a (?:person|human)\b(?!\s+(?:i|we|you|they|he|she)\b)", re.I)
# Name parts that are also ordinary words ("mark ready", "max width") match only as a capitalized name.
COMMON_WORDS = frozenset(
    "mark max pat grace jack coding chase will may june april august joy hope page rich ray lane drew ivy frank "
    "bill rob art gene sky young brown white king long reed wade mason hunter summer dawn amber ruby rose lily".split())


def allowlist_names(path=None):
    """Every name in the people allowlist, matched in any case: full names,
    handles and name parts of listed people, plus candidate handles named at
    the start of a bullet (before its first " — ")."""
    path = path or os.path.join(WIKI, "wiki/people/allowlist.md")
    names = set()
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return []
    for line in lines:
        parts = []
        m = ALLOWLIST_LINE.match(line)
        if m:
            full = re.sub(r"[()]", " ", m.group(3))
            names.add(" ".join(full.split()))
            parts = [m.group(2)] + full.split()
        elif re.match(r"\s*[-*]\s", line) and not NOT_A_PERSON.search(line):
            for h in CANDIDATE_HANDLE.findall(line.split(" — ")[0]):
                names.add(h)
                first = h.split("-")[0]
                if len(first) >= 5:
                    names.add(first)
        for part in parts:
            if len(part) >= 3 and part.lower() != OWNER.lower():
                names.add(part)
    names = {n for n in names if n.lower() != OWNER.lower()}
    return sorted(names, key=lambda n: (-len(n), n.lower()))


def name_regex(names, capitalized=False):
    """Names in any case, except common-word parts (and every name when capitalized=True),
    which match only as "Mark" or "MARK"."""
    if not names:
        return None
    word = [n for n in names if capitalized or n.lower() in COMMON_WORDS]
    rest = [n for n in names if n not in word]
    alts = []
    if rest:
        alts.append(r"(?i:" + "|".join(map(re.escape, rest)) + r")")
    if word:
        forms = {f for n in word for f in (n[:1].upper() + n[1:].lower(), n.upper())}
        alts.append("|".join(map(re.escape, sorted(forms, key=lambda f: (-len(f), f)))))
    return r"(?<![\w-])(?:" + "|".join(alts) + r")(?![\w-])"


def allowlist_handles(path=None):
    """Handles of listed people and of person candidates."""
    path = path or os.path.join(WIKI, "wiki/people/allowlist.md")
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return set()
    out = set()
    for line in lines:
        m = ALLOWLIST_LINE.match(line)
        if m:
            out.add(m.group(2))
        elif re.match(r"\s*[-*]\s", line) and not NOT_A_PERSON.search(line):
            out.update(CANDIDATE_HANDLE.findall(line.split(" — ")[0]))
    return {h for h in out if h.lower() != OWNER.lower()}


NAMES = allowlist_names()
_NAME_RX = name_regex(NAMES)
# Full names and handles: specific enough to judge "li-wei-concerns.md" without an apostrophe.
_HANDLES = allowlist_handles()
_FULL_RX = name_regex([n for n in NAMES if " " in n or "-" in n or n in _HANDLES]) or _NAME_RX
_TITLE_RX = name_regex(NAMES, capitalized=True)
NAME_ANY = re.compile(_NAME_RX) if _NAME_RX else None
NAME_EVAL = re.compile(
    # A person's own output, impact or rating is a judgment even with a technical noun after it.
    _NAME_RX + r"(?:'s)?\s+(?i:" + EVAL_CORE + r")\b"
    r"|" + _NAME_RX + r"'s\s+(?i:" + EVAL_POSSESSIVE + r")\b"
    # "quality", "concerns" right after a bare name part ("wei concerns") are too often about work.
    r"|(?:" + _FULL_RX + "|" + _TITLE_RX + r")\s+(?i:" + EVAL_POSSESSIVE + r")\b"
    r"|" + _NAME_RX + r"(?:'s)?.{0,80}?\b(?i:" + EVAL_WORDS + r")\b"
    r"|\b(?i:" + EVAL_WORDS + r")\b.{0,40}?" + _NAME_RX
    + r"|(?i:feedback (?:for|about|on|to)|review (?:for|of)|1[:-]1 with|prep for|relationship with|approach|"
      r"talk to|tell|telling|raise it with|think of|say to|speak (?:to|with)|conversation with|bring (?:it|this|that) up with) " + _NAME_RX
    + r"|(?:" + _NAME_RX + r")\s+(?i:keeps (?:missing|breaking|dropping|going quiet)|is on (?:\w+ )?leave|isn't ready to (?:lead|own|manage))"
    + r"|" + _NAME_RX + r"(?:'s)?.{0,30}?\b(?i:calibration|(?<!pr )(?<!pr-)feedback|1[:-]1|year[- ]?(end )?review|(perf|performance) review)\b",
    re.S,
) if _NAME_RX else None
# Without an allowlist the name rules cannot run. Importers (the locator
# registry) then get a match for every text, so they drop instead of keep.
ALLOW_EMPTY = os.environ.get("CAPTURE_ALLOW_EMPTY_ALLOWLIST") == "1"
_EVERYTHING = re.compile(r"(?s).{0,40}")


def sensitive_match(text):
    """First match of any sensitivity rule in text, or None. Checks all of text,
    once as written and once with path separators turned into spaces, so
    `bob-smith-h2-review.md` reads like the words it holds."""
    if NAME_EVAL is None and not ALLOW_EMPTY:
        return _EVERYTHING.match(text)
    flat = re.sub(r"[-_/.]+", " ", text)
    for t in (text, flat) if flat != text else (text,):
        for rx in (SENSITIVE, PEOPLE_EVAL, NAME_EVAL):
            if rx is None:
                continue
            m = rx.search(t)
            if m:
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
UUID_RE = re.compile(r'"uuid":\s*"([^"]+)"')
USER_RE = re.compile(r'"type":\s*"user"')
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
    d = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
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
    m = re.search(re.escape(REPOS_ROOT.rstrip("/")) + r"/([\w.-]+)", full)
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
        self.places = set()        # every cwd and branch seen in the window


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
                s.title = short(e.get("customTitle") or "", 120).lstrip("#> ") or s.title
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
            s.places.update(x for x in (e.get("cwd"), e.get("gitBranch")) if x)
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
    if s.skills and s.skills[0] in SKIP_SKILLS or any(is_people_skill(k) for k in s.skills):
        return "people-or-wiki-skill"
    if first[0] == "skill" and skill_of(first[1]) in SKIP_SKILLS:
        return "people-or-wiki-skill"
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
        "cwd": short(tidy_path(s.cwd or ""), 160),
        "branch": short(s.branch or "", 120) or None,
        "start": s.start.isoformat(),
        "window": f"{s.start.astimezone():%Y-%m-%d %H:%M}–{s.end.astimezone():%H:%M}",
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
        "docs": [short(x, 240) for x in docs[:15]],
        "media": [short(x, 240) for x in media[:10]],
        "code_edits": code,
        "recap": short(s.recap, 400) if s.recap else None,
        "final": short(s.final, 900) if s.final else None,
        "tokens": {"in": s.usage[0], "cache_read": s.usage[1], "cache_create": s.usage[2], "out": s.usage[3]},
    }
    return d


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


def budget_cut(digests, until, budget):
    """Keep sessions in start order until the budget is spent.

    Returns (kept, effective_until). The next run starts at effective_until,
    so sessions past the cut are read then, not dropped.
    """
    if not budget:
        return digests, until
    kept, used = [], 0
    for d in digests:
        n = len(render_session(d))
        if kept and used + n > budget:
            return kept, local_dt(d["start"])
        kept.append(d)
        used += n
    return kept, until


def render_md(digests, skipped, since, until, effective_until, cut):
    out = [f"# Session digests {since.astimezone():%Y-%m-%d %H:%M} → {effective_until.astimezone():%Y-%m-%d %H:%M}", ""]
    total = len(digests) + cut + sum(skipped.values())
    sk = ", ".join(f"{k} {v}" for k, v in sorted(skipped.items(), key=lambda x: -x[1])) or "none"
    out += [f"Kept {len(digests)} of {total} sessions. Skipped: {sk}.",
            f"Effective until: {effective_until.isoformat()}"]
    if cut:
        out.append(f"Budget cut: {cut} sessions start at or after the effective until; the next run reads them.")
    out.append("")
    for d in digests:
        out.append(render_session(d))
    return "\n".join(out)


def scan_file(path, since, until):
    """Whole-file pass: every event uuid and every human prompt, ignoring the window.

    Also returns the first prompt's kind, every skill the session used, and
    whether any event falls in the window.
    """
    uuids, prompts, titles, skills = set(), [], [], set()
    first_kind, active = None, False
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return uuids, prompts, titles, first_kind, skills, active
    with fh:
        for line in fh:
            mu = UUID_RE.search(line[:400]) or UUID_RE.search(line)
            if mu:
                uuids.add(mu.group(1))
                if not active:
                    mt = TS_RE.search(line[-400:]) or TS_RE.search(line[:600])
                    ts = parse_ts(mt.group(1)) if mt else None
                    active = ts is not None and since <= ts < until
            if '"custom-title"' in line[:80] or '"customTitle"' in line[:200]:
                try:
                    titles.append(json.loads(line).get("customTitle") or "")
                except ValueError:
                    pass
                continue
            if '"Skill"' in line and '"tool_use"' in line:
                try:
                    for b in (json.loads(line).get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Skill":
                            skills.add(((b.get("input") or {}).get("skill") or "").split(":")[-1])
                except (ValueError, AttributeError):
                    pass
            if not USER_RE.search(line[:400]) or '"tool_result"' in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") != "user" or e.get("isSidechain"):
                continue
            for t in text_blocks((e.get("message") or {}).get("content")):
                k, txt = human_prompt(t)
                if first_kind is None and k != "empty":
                    first_kind = (k, skill_of(txt) if k == "skill" else None)
                if k == "skill":
                    skills.add(skill_of(txt) or "")
                if k in ("human", "session"):
                    prompts.append(txt)
                elif k == "skill":
                    m = re.search(r"ARGUMENTS:(.*)$", txt, re.S) or re.search(r"<command-args>(.*?)</command-args>", txt, re.S)
                    prompts.append(m.group(1) if m else txt[-1500:])
    return uuids, prompts, titles, first_kind, skills, active


def prompt_hit(prompts, titles):
    for t in titles + prompts:
        m = sensitive_match(t)
        if m:
            return short(t[max(0, m.start() - 80):m.end() + 80], 200)
    return None


def check_file(path):
    if NAME_ANY is None:
        print("people allowlist missing or empty; cannot check names", file=sys.stderr)
        return 3
    bad = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            m = NAME_ANY.search(line) or sensitive_match(line)
            if m:
                bad += 1
                print(f"{n}: {m.group(0)!r}: {line.rstrip()[:200]}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="ISO local or UTC timestamp")
    ap.add_argument("--until", help="default: now")
    ap.add_argument("--root", default=os.path.join(HOME, ".claude/projects"))
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--show-sensitive", action="store_true",
                    help="audit only: include the matched text of dropped sensitive sessions in json output")
    ap.add_argument("--budget-chars", type=int, default=60000,
                    help="cap the digest; sessions past the cap move to the next run via 'Effective until' (0 = no cap)")
    ap.add_argument("--allow-empty-allowlist", action="store_true",
                    help="run without the name filter when the people allowlist is missing or empty")
    ap.add_argument("--check", metavar="FILE", help="check lines about to be written; exit 1 on any hit")
    a = ap.parse_args()
    global ALLOW_EMPTY
    if a.allow_empty_allowlist:
        ALLOW_EMPTY = True
    if a.check:
        sys.exit(check_file(a.check))
    if not a.since:
        ap.error("--since is required")
    if NAME_ANY is None and not a.allow_empty_allowlist:
        print(f"people allowlist missing or empty at {WIKI}/wiki/people/allowlist.md; refusing to run "
              "(set WIKI_ROOT, or pass --allow-empty-allowlist)", file=sys.stderr)
        sys.exit(3)
    if not os.path.isdir(a.root):
        print(f"transcripts folder not found: {a.root}", file=sys.stderr)
        sys.exit(2)
    since = local_dt(a.since)
    until = local_dt(a.until) if a.until else dt.datetime.now().astimezone()

    files = []
    for f in glob.glob(os.path.join(a.root, "*", "*.jsonl")):
        try:
            if os.path.getmtime(f) >= since.timestamp():
                files.append(f)
        except OSError:
            pass
    skipped, sensitive = {}, []

    active = set()

    def drop(f, hit):
        if f not in active:
            return
        skipped["sensitive"] = skipped.get("sensitive", 0) + 1
        sid = os.path.basename(f)[:-6][:8]
        sensitive.append({"id": sid, "hit": hit} if a.show_sensitive else sid)

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    # Pass 1: the whole transcript's prompts decide, whatever the window.
    uuids_of, tainted, excluded = {}, set(), set()
    for f in files:
        if SKIP_PROJECT.search(os.path.basename(os.path.dirname(f))):
            excluded.add(f)
            skip("bench")
            continue
        uuids, prompts, titles, first, skills, is_active = scan_file(f, since, until)
        uuids_of[f] = uuids
        if is_active:
            active.add(f)
        if first and (first[0] == "scheduled" or first[1] in FIRST_SKIP_SKILLS):
            excluded.add(f)
            if is_active:
                skip("scheduled" if first[0] == "scheduled" else "people-or-wiki-skill")
            continue
        if any(is_people_skill(k) for k in skills):
            excluded.add(f)
            tainted.add(f)
            if is_active:
                skip("people-or-wiki-skill")
            continue
        hit = prompt_hit(prompts, titles)
        if hit:
            tainted.add(f)
            drop(f, hit)
    spread([f for f in files if f not in excluded], uuids_of, tainted, drop)

    # Pass 2: digest the rest. Forks copy their parent's prefix; the largest file claims shared events.
    live = sorted((f for f in files if f not in tainted and f not in excluded), key=lambda f: -os.path.getsize(f))
    seen = set()
    built = {}
    for f in live:
        s = load(f, since, until, seen)
        if s is None:
            continue
        why = classify(s)
        if why:
            if why != "no-activity":
                skipped[why] = skipped.get(why, 0) + 1
            continue
        d = digest(s, since, until)
        gate_text = "\n".join([render_session(d), *sorted(s.places), *s.writes, *s.bash_paths,
                               s.recap or "", s.final or "", *s.jira, *s.artifacts, *s.confluence])
        m = sensitive_match(gate_text)
        if m:
            tainted.add(f)
            drop(f, "digest: " + m.group(0))
            continue
        built[f] = d
    spread(list(built), uuids_of, tainted, drop)
    digests = [d for f, d in built.items() if f not in tainted]
    digests.sort(key=lambda d: d["start"])
    kept, effective_until = budget_cut(digests, until, a.budget_chars)
    cut = len(digests) - len(kept)
    if a.format == "json":
        json.dump({"since": since.isoformat(), "until": until.isoformat(),
                   "effective_until": effective_until.isoformat(), "budget_cut": cut,
                   "skipped": skipped, "sensitive_ids": sensitive, "sessions": kept}, sys.stdout, indent=1)
    else:
        print(render_md(kept, skipped, since, until, effective_until, cut))


def spread(files, uuids_of, tainted, drop):
    """Drop every file that shares an event with a dropped file (forks of it)."""
    changed = True
    while changed:
        changed = False
        bad = set().union(*(uuids_of.get(f, set()) for f in tainted)) if tainted else set()
        for f in files:
            if f not in tainted and uuids_of.get(f, set()) & bad:
                tainted.add(f)
                drop(f, "shares events with a dropped session")
                changed = True


if __name__ == "__main__":
    main()
