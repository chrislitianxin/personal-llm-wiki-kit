#!/usr/bin/env python3
"""
Check a wiki page's volatile PR claims (merged / open / draft / approved /
CI red or green / conflicting) against GitHub, live.

  python3 scripts/check_volatile.py wiki/projects/<page>.md [more pages...]
  python3 scripts/check_volatile.py now.md --all          # every claim, not only the latest per PR
  python3 scripts/check_volatile.py wiki/projects/*.md --json > claims.json
  python3 scripts/check_volatile.py sources/prs/web/2026-11-24-1234-*.md   # a PR snapshot

Prints one line per claim that no longer matches GitHub, then one line per
claim it could not check. Exit codes:
  0  every claim checked, none stale
  1  stale claims found (unchecked ones may be listed too)
  2  usage, config or input error (bad flag, unreadable page, crash); nothing checked
  3  GitHub unreachable, or some claims could not be checked; none found stale

A claim's as-of date comes from, in order: an inline "(as of YYYY-MM-DD)" in
the sentence; the date that opens a dated entry ("- 🟢 **2026-11-24: ...")
or a dated heading; an "As of YYYY-MM-DD." line in the section; the page's
`updated:` / `generated:` frontmatter.

A bare "#N" takes the repo of the nearest repo name before it in the same
sentence: a `repo#N` ref, or a repo name or alias written in prose ("the api
PR #12"). With none, or when N is more than 3x away from that ref's number
and the config's bare_ranges name another repo, bare_ranges decide; else the
ref is skipped. A repo taken from prose or bare_ranges is a guess: a PR that
does not exist there is reported unchecked, never stale.

Stdlib plus the `gh` CLI. PR state is batched 100 per GraphQL call; CI,
review and mergeable are fetched only for PRs that are still open. All
GitHub calls share a 60 s budget.
"""
import argparse, json, os, re, subprocess, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date

EXIT_OK, EXIT_STALE, EXIT_ERROR, EXIT_UNCHECKED = 0, 1, 2, 3
GH_BUDGET_S, GH_CALL_TIMEOUT_S, GH_ATTEMPTS = 60, 20, 2


def load_config():
    """Repo names live in volatile_repos.json next to this script (or the path
    in $VOLATILE_CONFIG):

      {"owner": "acme",
       "aliases": {"api": "api-service", "web": "web"},
       "scope_words": ["api", "web"],
       "bare_ranges": [[0, 6000, "api-service"], [6000, 1000000, "web"]]}

    aliases maps every prefix written before "#N" to the GitHub repo name.
    scope_words are repo words that scope a claim ("web is red").
    bare_ranges resolve a "#N" with no repo named before it in the sentence.

    Returns (owner, aliases, scope_words, bare_ranges, error).
    """
    path = os.environ.get("VOLATILE_CONFIG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "volatile_repos.json")
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        return "", {}, [], [], f"cannot read config {path}: {e!r}"
    problem = _config_problem(cfg)
    if problem:
        return "", {}, [], [], f"bad config {path}: {problem}"
    aliases = dict(cfg.get("aliases") or {})
    for repo in list(aliases.values()):
        aliases.setdefault(repo, repo)
    return cfg["owner"], aliases, cfg.get("scope_words") or [], cfg.get("bare_ranges") or [], None


def _config_problem(cfg):
    if not isinstance(cfg, dict):
        return "top level must be an object"
    if not isinstance(cfg.get("owner"), str) or not cfg["owner"]:
        return '"owner" must be a non-empty string'
    aliases = cfg.get("aliases") or {}
    if not isinstance(aliases, dict) or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in aliases.items()):
        return '"aliases" must map strings to repo names'
    words = cfg.get("scope_words") or []
    if not isinstance(words, list) or not all(isinstance(w, str) and w for w in words):
        return '"scope_words" must be a list of strings'
    ranges = cfg.get("bare_ranges") or []
    ok = isinstance(ranges, list) and all(
        isinstance(r, list) and len(r) == 3 and isinstance(r[0], int) and isinstance(r[1], int) and isinstance(r[2], str)
        for r in ranges)
    if not ok:
        return '"bare_ranges" must be a list of [low, high, "repo"]'
    return None


OWNER, REPO_ALIASES, SCOPE_WORDS, BARE_RANGES, CONFIG_ERROR = load_config()


def _alt(words):
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True)) or r"(?!)"


DATE = r"\d{4}-\d{2}-\d{2}"
RE_ASOF = re.compile(r"\(as of (" + DATE + r")\)", re.I)
RE_ASOF_LINE = re.compile(r"^\s*As of (" + DATE + r")\b", re.I)
RE_ENTRY = re.compile(
    r"^\s*(?:(?:[-*]|\d+\.)\s+)?(?:\S{1,3}\s+)?\**\s*(" + DATE + r")"
    r"(?:\s*(?:→|->|–|to)\s*(" + DATE + r"|\d{2}-\d{2}))?")
RE_HEADING = re.compile(r"#{1,6}\s")
RE_HEADING_DATE = re.compile(r"^#{1,6}\s.*?(" + DATE + r")")

RE_REF = re.compile(r"(?<![\w/.-])\[?\[?([a-z][a-z0-9-]*)\]?\]?#(\d{2,6})\b")
RE_LINKREF = re.compile(r"sources/prs/([a-z0-9-]+)/" + DATE + r"-(\d{2,6})-")
RE_GHURL = re.compile(r"github\.com/" + re.escape(OWNER or "-") + r"/([A-Za-z0-9_.-]+)/pull/(\d+)")
RE_REPO_WORD = re.compile(r"(?<![\w/#-])(" + _alt(SCOPE_WORDS) + r")(?![\w#/-])")
RE_REPO_AFTER = re.compile(r"\s+(" + _alt(SCOPE_WORDS) + r")(?![\w#/-])")
RE_REPO_NAME = re.compile(r"(?<![\w/#-])(" + _alt(REPO_ALIASES) + r")\b(?![#/-])")
RE_CHAIN_TIGHT = r"\s*(?:,|,?\s*and|/|\+|&)\s*"
RE_CHAIN = RE_CHAIN_TIGHT + r"|\s*\([^()]*\)\s*(?:,?\s*and|/|\+|&)\s*"
# A list before "are"/"were" may name each item: "api#1 and prod plumbing web#2 are".
RE_LIST_CHAIN = r"(?:\s*\([^()]*\))?\s*(?:,|,?\s*and|/|\+|&)(?:\s+[a-z][\w-]*){0,3}\s*"
RE_BACKREF = re.compile(r"^\W*(?:all(?! checks)|both|every|each|none|neither|they|the (?:last|first|other|rest)\b)", re.I)
# "api#12 is open. All checks are red on it." -> the previous sentence's refs only.
RE_INHERIT_SENTENCE = re.compile(r"^\W*(?:all checks|checks|CI|it|its)\b", re.I)
# A clause with no ref of its own inherits the refs before it only when it
# opens with one of these ("CI is red on both"), or names a repo ("web red").
RE_INHERIT = re.compile(r"^\W*(?:CI|checks?|Buildkite|builds?|tests?|lint|it|they|both|all|each|every|"
                        r"the (?:last|first|other|rest|branch|PR|stack)|its|GitHub|still|now|and)\b", re.I)
RE_PLURAL_VERB = re.compile(r"^\s*(?:\([^()]*\))?\s*(?:are|were)\b", re.I)
RE_PLURAL_SUBJECT = re.compile(r"\bPRs\s+(?:are|were)\b")
RE_CONDITIONAL_CLAUSE = re.compile(r"^\W*(?:whether|if|unless)\b", re.I)
RE_BARE = re.compile(r"(?<![\w#-])#(\d{3,6})\b")
RE_RANGE_TAIL = re.compile(r"\d[–-]#?(\d{3,6})\b")

# Claim vocabulary. Order matters only for display.
STATE_PATTERNS = [
    ("merged",      re.compile(r"(?<!un)(?<!auto-)(?<!never-)(?<!never )\bmerged\b(?! with (?:its )?base)|\b(?:landed|shipped|went in)\b|\b(?:is|are|now)\s+(?:in|on)\s+(?:main|master)\b", re.I)),
    ("closed",      re.compile(r"(?:\(|\b(?:is|are|was|were|been|got|now|PRs?|and|drafts?)\s+|[,;]\s*)closed\b(?!\s+(?:beta|loop|alpha))"
                               r"|\bclosed\s+(?:the|its|both|all|his|her|their|unmerged|without|as|in favou?r|\d)"
                               r"|(?<=\d)\s+closed\b", re.I)),
    ("open",        re.compile(r"\b(?:is|are|still|remains?|stays?)\s+open\b|\bunmerged\b|\bnot (?:yet )?merged\b|\bready to merge\b", re.I)),
    ("draft",       re.compile(r"(?<!out of )(?:\(|\b(?:a|new|still|in|is|are|as|stays?|remains?)\s+)drafts?\b"
                               r"|\bdrafts?(?:\s+(?:PRs?\b|[a-z][a-z0-9-]*#|#)|:|,)|(?-i:\bDRAFT\b)", re.I)),
    ("approved",    re.compile(r"\bapproved\b|\bapproves\b|\b(?:got|gets|has|have|had)\s+(?:an?\s+|two\s+|\d\s+)?LGTMs?\b|\bLGTM(?:'d|ed)?\b", re.I)),
    ("no-review",   re.compile(r"\bno review\b|\bawait(?:s|ing)? (?:\w+'s )?review\b|\breview required\b|\bunreviewed\b|\b(?:in|out for|under|up for) review\b|\bready for review\b", re.I)),
    ("ci-red",      re.compile(r"\b(?:CI|Buildkite|checks?)\s+(?:is\s+|are\s+|still\s+)?(?:red|fail(?:s|ing)?)\b|\bred\b(?! team)|\bfail(?:s|ing)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:check|build|lint|test|CI)"
                               r"|\b(?:build|CI|checks?|tests?)\s+(?:is\s+|are\s+|still\s+)?broken\b", re.I)),
    ("ci-green",    re.compile(r"\bgreen\b|\bCI pass(?:es|ing)\b|\ball checks pass|\b(?:CI|checks?|tests?|builds?)\s+(?:is\s+|are\s+)?(?:all\s+)?passing\b", re.I)),
    ("conflicting", re.compile(r"\bconflict(?:s|ing)?\b(?! with (?:the )?(?:decision|ADR|page|wiki))|\bneeds? (?:a )?rebase\b|\b(?:has|have)\s+(?:a\s+)?(?:merge\s+)?conflicts?\b", re.I)),
]
TERMINAL = {"merged", "closed"}
NEEDS_PASS2 = {"approved", "no-review", "ci-red", "ci-green", "conflicting"}
class _Unchecked:
    """No usable answer from GitHub for this PR. Not a dict, so it never reads as live values."""
    def __repr__(self):
        return "UNCHECKED"


UNCHECKED = _Unchecked()
# Claim words that describe the same field; only the one written last in a
# clause counts ("CI red -> green", "went red, then green").
EXCLUSIVE = [{"ci-red", "ci-green"}, {"approved", "no-review"}]

# Words in the 30 characters before a claim word (cut at the last , ; : ( )
# that negate it, make it future or conditional, or say it was resolved.
RE_NEG_BEFORE = re.compile(
    r"\b(?:not|no|zero|never|without|until|unless|once|if|when|whether|will|would|should|could|can|"
    r"shall|may|might|yet to|pending|to be|being|gets?|getting|stopped|resolv\w*|fix\w*|rebas\w*|"
    r"before|plan(?:ned)?|expected|due)\b|n't\b", re.I)
RE_PAST_BEFORE = re.compile(r"\b(?:was|were|had|had been|has had|used to be)\s+(?:still\s+)?$", re.I)
RE_QUALIFIED_AFTER = re.compile(r"^\s*(?:\(?\s*)?(?:until|till|except|but|apart from|other than|by\s+(?:mon|tue|wed|thu|fri|sat|sun|eod|end|next|tomorrow|\d))", re.I)
RE_LATER_REVERSAL = re.compile(r"\b(?:requested changes|changes requested|dismiss\w*|re-?requested|reverted)\b", re.I)
RE_MERGED_INTO_OTHER = re.compile(r"^\s+into\s+(?!(?:the\s+)?(?:main|master|staging|trunk|base|default)\b)", re.I)
RE_ARTICLE_BEFORE = re.compile(r"\b(?:a|an|the)\s+$", re.I)
RE_COPULA_ARTICLE = re.compile(r"\b(?:is|are|still|remains?|stays?|now)\s+(?:a|an|the)\s+$", re.I)
RE_RESOLVED_AFTER = re.compile(r"^\W{0,3}(?:\w+\s+){0,2}(?:resolved|fixed|cleared|gone|addressed)\b", re.I)
RE_FUTURE_AFTER = re.compile(r"^\s+(?:yet|once|when|if|after|until|as soon)\b", re.I)
RE_YET_AFTER = re.compile(r"^\s+yet\b", re.I)
RE_EARLIER_AFTER = re.compile(r"^\s+(?:yesterday|earlier|last\s+\w+|before|this morning|then)\b", re.I)
RE_NOUN_AFTER = re.compile(r"^\s+([a-z][a-z-]*)")
NOUN_OK = {"and", "or", "but", "so", "on", "in", "at", "by", "for", "with", "since", "until", "after",
           "because", "now", "yet", "still", "again", "today", "and", "pr", "prs", "of", "from", "as"}
KEYWORD = {"draft": re.compile(r"drafts?|DRAFT", re.I), "closed": re.compile(r"closed", re.I)}


def parse_frontmatter(text):
    """(fields, lines) for a leading '---' block; lines counts the block's lines, fences included."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 0
    fields = {}
    for i, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            return fields, i
        m = re.match(r"^(\w+):[ \t]*(.*)$", line)
        if m:
            fields[m.group(1)] = m.group(2).strip().strip("\"'")
    return {}, 0


def valid_date(s):
    try:
        return date.fromisoformat(s).isoformat() if s else None
    except ValueError:
        return None


def frontmatter_date(fields):
    dates = [d for d in (valid_date((fields.get(k) or "")[:10]) for k in ("updated", "generated")) if d]
    return max(dates) if dates else None


RE_MDLINK = re.compile(r"\[([^\]]*)\]\(([^)\s]*)\)")


def flatten_links(line):
    """Replace PR links with "repo#N" and drop other link targets, so the
    distance between a ref and its claim word is the prose distance."""
    def sub(m):
        target = m.group(2)
        lm = RE_LINKREF.search(target) or RE_GHURL.search(target)
        if lm:
            return f"{REPO_ALIASES.get(lm.group(1), lm.group(1))}#{lm.group(2)}"
        return m.group(1)
    return RE_MDLINK.sub(sub, line)


def split_clauses(sent):
    """Split on '; ' outside parentheses."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(sent):
        depth += ch == "("
        depth -= ch == ")" and depth > 0
        if ch == ";" and depth == 0:
            out.append(sent[start:i])
            start = i + 1
    out.append(sent[start:])
    return [c.strip() for c in out if c.strip()]


def split_sentences(line):
    """Yield (sentence, clauses)."""
    for sent in re.split(r"(?<=[.!?])\**\s+(?=[A-Z\[*`(#🟢🟡🔴]|[a-z][a-z0-9-]*#\d)", line):
        if sent.strip():
            yield sent, split_clauses(sent)


def end_date(start, tail):
    """End of a "2026-12-28 → 01-03" range; a month-day before the start rolls into the next year."""
    if not tail:
        return start
    if len(tail) == 10:
        return valid_date(tail) or start
    year = int(start[:4]) + (tail < start[5:])
    return valid_date(f"{year}-{tail}") or start


def refs_in(sentence):
    """Return [(repo, number, pos, inferred)] in order of appearance."""
    found = {}
    for m in RE_REF.finditer(sentence):
        repo = REPO_ALIASES.get(m.group(1))
        if repo:
            found.setdefault((repo, int(m.group(2))), (m.start(), False))
    for m in RE_LINKREF.finditer(sentence):
        found.setdefault((REPO_ALIASES.get(m.group(1), m.group(1)), int(m.group(2))), (m.start(), False))
    for m in RE_GHURL.finditer(sentence):
        found.setdefault((m.group(1), int(m.group(2))), (m.start(), False))
    explicit = sorted((p, r) for (r, n), (p, _) in found.items())
    for m in list(RE_BARE.finditer(sentence)) + list(RE_RANGE_TAIL.finditer(sentence)):
        n = int(m.group(1))
        if any(k[1] == n for k in found):
            continue
        named = [(p, r) for p, r in explicit if p < m.start()]
        named += [(w.start(), REPO_ALIASES[w.group(1)]) for w in RE_REPO_NAME.finditer(sentence, 0, m.start())]
        ranged = next((r for lo, hi, r in BARE_RANGES if lo <= n < hi), None)
        if named:
            pos, repo = max(named)
            # A repo word in prose ("the web UI change #12") is a guess; a ref is not.
            inferred = not any(p == pos for p, _ in explicit)
            near_nums = [k[1] for k, (p, _) in found.items() if p == pos]
            if ranged and ranged != repo and near_nums and not (n / 3 <= near_nums[0] <= n * 3):
                # "api#12000, web#13000, #300": a number far outside the named
                # repo's range belongs to the repo bare_ranges gives it.
                repo, inferred = ranged, True
        else:
            repo, inferred = ranged, True
            if repo is None:
                continue
        found.setdefault((repo, n), (m.start(), inferred))
    return sorted(((r, n, p, inf) for (r, n), (p, inf) in found.items()), key=lambda x: x[2])


def _enclosing_paren(text, pos):
    depth = 0
    for i in range(pos - 1, -1, -1):
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            if depth == 0:
                return i
            depth -= 1
    return None


def _nearest(sentence, spans, m):
    """The ref a claim word describes, plus refs chained to it by "and" / "/".

    A ref after the word counts at triple distance (claims usually follow
    their PR) and only when no comma sits between ("draft api#1" yes,
    "approved, api#2" no).
    """
    def dist(x):
        _, _, start, end = x
        if end <= m.start():
            k = _enclosing_paren(sentence, start)
            if k is not None and ")" in sentence[end:m.start()]:
                # "api#1 (with web#2) is open": a ref inside a closed
                # parenthetical is not the subject.
                return 10 ** 5 + m.start() - end
            return m.start() - end
        gap = sentence[m.end():start]
        return 3 * (start - m.end()) if not re.search(r"[,(—–]| - ", gap) else 10 ** 6
    i = min(range(len(spans)), key=lambda j: dist(spans[j]))
    if dist(spans[i]) >= 10 ** 6:
        return []
    picked = [spans[i]]
    if spans[i][3] <= m.start():
        j = i
        while j > 0 and re.fullmatch(RE_CHAIN, sentence[spans[j - 1][3]:spans[j][2]]):
            j -= 1
            picked.append(spans[j])
    return [(r, n) for r, n, _, _ in picked]


def _suppressed(sentence, name, m, spans):
    """True when the claim word is negated, future, conditional, resolved,
    in the past, or used as a plain adjective ("a draft state")."""
    km = KEYWORD[name].search(m.group()) if name in KEYWORD else None
    k = m.start() + km.start() if km else m.start()
    before = sentence[max(0, k - 30):k]
    cut = max(before.rfind(c) for c in ",;:(")
    window = before[cut + 1:] if cut >= 0 else before
    after = sentence[m.end():]
    if RE_NEG_BEFORE.search(window):
        return True
    if name not in TERMINAL and name != "approved" and RE_PAST_BEFORE.search(window):
        return True
    if after[:1] == "-":
        return True
    ref_follows = bool(re.match(r"\W{0,3}(?:[a-z][a-z0-9-]*)?#\d", after))
    if RE_ARTICLE_BEFORE.search(window) and not RE_COPULA_ARTICLE.search(window) and not ref_follows:
        return True
    if name == "conflicting" and RE_RESOLVED_AFTER.match(after[:30]):
        return True
    if name == "merged" and (RE_YET_AFTER.match(after) or RE_FUTURE_AFTER.match(after) or RE_MERGED_INTO_OTHER.match(after)):
        return True
    if name not in TERMINAL and (RE_EARLIER_AFTER.match(after) or RE_QUALIFIED_AFTER.match(after)):
        return True
    if name == "merged" and RE_QUALIFIED_AFTER.match(after):
        return True
    if name == "approved" and RE_LATER_REVERSAL.search(after):
        return True
    if name == "conflicting" and re.match(r"\s+with\s+(?:[a-z][a-z0-9-]*)?#\d", after):
        # A conflict with another PR is not this PR's mergeable state.
        return True
    if name == "closed" and re.match(r"\s+(?:the|a|an|its|his|her|their)\b", after) \
            and not any(sp[2] > m.end() for sp in spans):
        return True
    if name in ("draft", "ci-red") and not ref_follows and m.group()[-1:].isalpha():
        nm = RE_NOUN_AFTER.match(after)
        if nm and nm.group(1).lower() not in NOUN_OK:
            return True
    return False


def assign_states(sentence, refs, group_all=False):
    """Map each ref to the claim words that apply to it.

    In order: a word inside "(...)" right after a ref belongs to that ref;
    a repo named just before the word ("web is red") scopes it to that repo;
    "are"/"were" right after a list of refs, or "the PRs are" before them,
    gives it to that list; group_all gives it to every ref (a clause that
    inherits refs from the clause before); otherwise it goes to the nearest
    ref (see _nearest). Of two words for the same field, the later one wins.
    """
    out = {(r, n): set() for r, n, _, _ in refs}
    if not refs:
        return out
    spans = []
    for r, n, pos, _ in refs:
        k = sentence.find(str(n), pos)
        spans.append((r, n, pos, (k + len(str(n))) if k >= 0 else pos))
    last_pos = {}
    for name, rx in STATE_PATTERNS:
        for m in rx.finditer(sentence):
            if _suppressed(sentence, name, m, spans):
                continue
            targets = None
            k = _enclosing_paren(sentence, m.start())
            if k is not None and not any(k < sp[2] < m.start() for sp in spans):
                before = sentence[:k].rstrip()
                idx = [j for j, sp in enumerate(spans) if sp[3] == len(before)]
                if idx:
                    j = idx[0]
                    targets = [(spans[j][0], spans[j][1])]
                    while j > 0 and re.fullmatch(RE_CHAIN_TIGHT, sentence[spans[j - 1][3]:spans[j][2]]):
                        j -= 1
                        targets.append((spans[j][0], spans[j][1]))
            if targets is None:
                after = RE_REPO_AFTER.match(sentence, m.end())
                near = [after.group(1)] if after else RE_REPO_WORD.findall(sentence[max(0, m.start() - 16):m.start()])
                scoped = [(r, n) for r, n, _, _ in spans if near and r == REPO_ALIASES.get(near[-1])]
                targets = scoped or None
            if targets is None:
                prior = [sp for sp in spans if sp[3] <= m.start()]
                gap = sentence[prior[-1][3]:m.start()] if prior else ""
                if prior and RE_PLURAL_VERB.match(gap):
                    # "api#1 and web#2 (...) are open": the list right before the verb.
                    j = len(prior) - 1
                    group_refs = [prior[j]]
                    while j > 0 and re.fullmatch(RE_LIST_CHAIN, sentence[prior[j - 1][3]:prior[j][2]]):
                        j -= 1
                        group_refs.append(prior[j])
                    targets = [(r, n) for r, n, _, _ in group_refs]
                elif not prior and RE_PLURAL_SUBJECT.search(sentence[:m.start()]):
                    # "the two PRs are open: api#1, web#2"
                    targets = [(r, n) for r, n, _, _ in spans]
            if targets is None and group_all:
                targets = [(r, n) for r, n, _, _ in spans]
            if targets is None:
                targets = _nearest(sentence, spans, m)
            for t in targets:
                out[t].add(name)
                last_pos[(t, name)] = max(last_pos.get((t, name), -1), m.start())
    for t in out:
        for pair in EXCLUSIVE:
            both = out[t] & pair
            if len(both) == 2:
                out[t] -= {min(both, key=lambda w: last_pos[(t, w)])}
        if out[t] & TERMINAL:
            out[t] &= TERMINAL
    return out


def extract(path, text, fallback_date, skip_lines=0):
    """Yield claim dicts for one page. skip_lines: the frontmatter block's length."""
    heading_date = section_asof = entry_date = None
    section = ""
    for i, line in enumerate(text.splitlines(), 1):
        if i <= skip_lines:
            continue
        if RE_HEADING.match(line):
            entry_date = None
            section = line.lstrip("#").strip()
            hd = RE_HEADING_DATE.match(line)
            heading_date = valid_date(hd.group(1)) if hd else None
            section_asof = None
            continue
        al = RE_ASOF_LINE.match(line)
        if al:
            section_asof = valid_date(al.group(1)) or section_asof
        em = RE_ENTRY.match(line)
        line_date, basis = None, None
        if em and valid_date(em.group(1)):
            entry_date = end_date(em.group(1), em.group(2))
            line_date, basis = entry_date, "entry"
        elif entry_date and (line[:1].isspace() or not line.strip()):
            # Sub-bullets and wrapped lines belong to the dated entry above.
            line_date, basis = entry_date, "entry"
        elif heading_date:
            line_date, basis = heading_date, "heading"
        elif section_asof:
            line_date, basis = section_asof, "section-as-of"
        else:
            line_date, basis = fallback_date, "page-updated"
        line_refs, last_sent_refs = [], []
        for sent, clauses in split_sentences(flatten_links(line)):
            am = RE_ASOF.search(sent)
            inline = valid_date(am.group(1)) if am else None
            s_date, s_basis = (inline, "inline-as-of") if inline else (line_date, basis)
            # "...#101, #102. All drafts; every api layer is red." -> a
            # sentence opening with all/both/every speaks about the refs
            # earlier on the same line.
            merged_states = {}
            prev_refs = line_refs if RE_BACKREF.match(sent) else []
            if not prev_refs and last_sent_refs and RE_INHERIT_SENTENCE.match(sent):
                prev_refs = last_sent_refs
            for clause in clauses:
                refs = refs_in(clause)
                if RE_CONDITIONAL_CLAUSE.match(clause):
                    prev_refs = refs or prev_refs
                    continue
                if refs:
                    states = assign_states(clause, refs)
                    prev_refs = refs
                elif prev_refs:
                    # "api#1 and web#2 are open; CI is red" -> the bare clause
                    # speaks about the refs of the clause before it, or only
                    # those of the repo it names ("web red").
                    named = {REPO_ALIASES[w] for w in RE_REPO_WORD.findall(clause) if w in REPO_ALIASES}
                    if not named and not RE_INHERIT.match(clause):
                        continue
                    refs = [x for x in prev_refs if not named or x[0] in named]
                    if not refs:
                        continue
                    if re.search(r"\b(?:it|its)\b", clause, re.I):
                        refs = refs[-1:]
                    states = assign_states(clause, refs, group_all=True)
                else:
                    continue
                for r, n, _, inf in refs:
                    cur = merged_states.setdefault((r, n, inf), set())
                    cur |= states.get((r, n), set())
            own = [x for c in clauses for x in refs_in(c)]
            line_refs = line_refs + own
            last_sent_refs = own or last_sent_refs
            for (repo, num, inferred), st in merged_states.items():
                if st & TERMINAL:
                    st = st & TERMINAL
                if not st:
                    continue
                yield {
                    "page": path, "line": i, "section": section, "repo": repo, "number": num,
                    "inferred_repo": inferred, "claims": sorted(st), "as_of": s_date,
                    "date_basis": s_basis, "sentence": sent.strip()[:800],
                }


def extract_snapshot(path, fields):
    """A sources/prs/ snapshot is one claim: its frontmatter state as of `captured`.

    Returns None when the page is not a PR snapshot.
    """
    if fields.get("type") != "pr":
        return None
    repo = REPO_ALIASES.get(fields.get("repo"), fields.get("repo"))
    if not repo or not fields.get("number", "").isdigit():
        raise InputError(f"{path}: PR snapshot without repo: or number:")
    state = fields.get("state", "").lower()
    claims = {"merged"} if "merged" in state else {"closed"} if "closed" in state else {"open"}
    if "draft" in state or fields.get("draft") == "true":
        claims.add("draft")
    if fields.get("review_decision") == "APPROVED" and "open" in claims:
        claims.add("approved")
    if "closed" in claims or "merged" in claims:
        claims &= TERMINAL
    as_of = valid_date((fields.get("captured") or "")[:10]) or valid_date((fields.get("updated") or "")[:10])
    return [{
        "page": path, "line": 1, "section": "snapshot", "repo": repo,
        "number": int(fields["number"]), "inferred_repo": False, "claims": sorted(claims), "as_of": as_of,
        "date_basis": "snapshot-captured", "sentence": f"state: {fields.get('state')}",
    }]


STATE_FIELDS = "state isDraft mergedAt closedAt"
OPEN_FIELDS = "reviewDecision mergeable commits(last:1){nodes{commit{statusCheckRollup{state}}}}"


def _gh_graphql(query, deadline):
    """(data, not_found_paths, error). data is None when no usable response came back."""
    err = "GitHub budget spent"
    for attempt in range(GH_ATTEMPTS):
        left = deadline - time.monotonic()
        if left < 2:
            break
        try:
            proc = subprocess.run(["gh", "api", "graphql", "-f", f"query={query}"],
                                  capture_output=True, text=True, timeout=min(GH_CALL_TIMEOUT_S, left))
        except (subprocess.TimeoutExpired, OSError) as e:
            err = str(e)[:300]
            continue
        try:
            body = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            body = {}
        data = body.get("data") if isinstance(body, dict) else None
        if data:
            not_found = {tuple(e.get("path") or ()) for e in body.get("errors") or [] if e.get("type") == "NOT_FOUND"}
            return data, not_found, ""
        err = (proc.stderr.strip() or f"gh exited {proc.returncode}")[:300]
        if attempt + 1 < GH_ATTEMPTS:
            time.sleep(1)
    return None, set(), err


def _fetch(prs, fields, chunk, deadline):
    """{(repo, n): node | None | UNCHECKED} for one field set, chunked and run in parallel.

    None means GitHub answered that the PR does not exist. UNCHECKED means no
    answer: a failed call, a repository GitHub could not resolve, or a null
    node without a NOT_FOUND error.
    """
    queries = []
    for start in range(0, len(prs), chunk):
        by_repo, alias, parts = {}, {}, []
        for repo, num in prs[start:start + chunk]:
            by_repo.setdefault(repo, []).append(num)
        for ri, (repo, nums) in enumerate(sorted(by_repo.items())):
            inner = []
            for num in nums:
                alias[(f"r{ri}", f"p{num}")] = (repo, num)
                inner.append(f"p{num}: pullRequest(number: {num}) {{ {fields} }}")
            parts.append(f'r{ri}: repository(owner: "{OWNER}", name: "{repo}") {{ {" ".join(inner)} }}')
        queries.append(("query { " + " ".join(parts) + " }", alias))
    out, errors = {}, []
    if not queries:
        return out, errors
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = pool.map(lambda q: _gh_graphql(q[0], deadline), queries)
        for (data, not_found, err), (_, alias) in zip(results, queries):
            if data is None:
                errors.append(err)
            for (ra, pa), key in alias.items():
                if data is None:
                    out[key] = UNCHECKED
                    continue
                repo_node = data.get(ra)
                if repo_node is None:
                    out[key] = UNCHECKED
                    errors.append(f"repository {OWNER}/{key[0]} not resolvable")
                    continue
                node = repo_node.get(pa)
                if node is None:
                    out[key] = None if (ra, pa) in not_found else UNCHECKED
                else:
                    out[key] = node
    return out, errors


def resolve(prs):
    """prs: iterable of (repo, number). Returns ({(repo, number): live dict | None | UNCHECKED}, errors).

    Two passes: state for every PR, then review/mergeable/CI only for open
    ones. CI rollups on hundreds of merged PRs time out the API.
    """
    deadline = time.monotonic() + GH_BUDGET_S
    prs = sorted(set(prs))
    live, errors = _fetch(prs, STATE_FIELDS, 100, deadline)
    open_prs = [k for k, v in live.items() if isinstance(v, dict) and v.get("state") == "OPEN"]
    extra, more = _fetch(open_prs, OPEN_FIELDS, 25, deadline)
    errors += more
    for key, node in live.items():
        if node is UNCHECKED or node is None:
            continue
        node.update({"reviewDecision": None, "mergeable": None, "ci": None, "pass2": False})
        ex = extra.get(key)
        if isinstance(ex, dict):
            roll = ((ex.get("commits") or {}).get("nodes") or [{}])[0] or {}
            node["ci"] = ((roll.get("commit") or {}).get("statusCheckRollup") or {}).get("state")
            node["reviewDecision"], node["mergeable"] = ex.get("reviewDecision"), ex.get("mergeable")
            node["pass2"] = True
    return live, sorted(set(errors))


def verdict(claims, live, inferred=False):
    """(contradicted, unknown): claim words GitHub contradicts, and claim words
    whose live value is missing or indeterminate (never counted as stale)."""
    if live is UNCHECKED:
        return [], list(claims)
    if live is None:
        # NOT_FOUND from pullRequest(): the number may be an issue, or the
        # repo guess may be wrong. Neither says the claim is stale.
        return [], list(claims)
    st, bad, unknown = live["state"], [], []
    for c in claims:
        if c == "merged":
            if st != "MERGED":
                bad.append(c)
        elif c == "closed":
            if st not in ("CLOSED", "MERGED"):
                bad.append(c)
        elif st != "OPEN":
            # An open-PR claim is superseded once the PR is merged or closed,
            # except approved/green, which a merge does not contradict.
            if c not in ("approved", "ci-green") or st == "CLOSED":
                bad.append(c)
        elif c in ("open", "draft"):
            if c == "draft" and not live["isDraft"]:
                bad.append(c)
        elif c in NEEDS_PASS2 and not live.get("pass2"):
            unknown.append(c)
        elif c == "approved":
            if live["reviewDecision"] in ("REVIEW_REQUIRED", "CHANGES_REQUESTED"):
                bad.append(c)
            elif live["reviewDecision"] != "APPROVED":
                unknown.append(c)
        elif c == "no-review":
            if live["reviewDecision"] == "APPROVED":
                bad.append(c)
            elif live["reviewDecision"] is None:
                unknown.append(c)
        elif c == "ci-red":
            if live["ci"] == "SUCCESS":
                bad.append(c)
            elif live["ci"] not in ("FAILURE", "ERROR"):
                unknown.append(c)
        elif c == "ci-green":
            if live["ci"] in ("FAILURE", "ERROR"):
                bad.append(c)
            elif live["ci"] != "SUCCESS":
                unknown.append(c)
        elif c == "conflicting":
            if live["mergeable"] == "MERGEABLE":
                bad.append(c)
            elif live["mergeable"] != "CONFLICTING":
                unknown.append(c)
    return bad, unknown


def describe(live):
    if live is None:
        return "no PR with this number (issue, or wrong repo)"
    if live is UNCHECKED:
        return "no answer from GitHub"
    if live["state"] == "MERGED":
        return f"MERGED {(live['mergedAt'] or '')[:10]}"
    if live["state"] == "CLOSED":
        return f"CLOSED {(live['closedAt'] or '')[:10]}"
    bits = ["OPEN" + (" draft" if live["isDraft"] else "")]
    if not live.get("pass2"):
        return bits[0] + ", review/CI unknown"
    bits.append({"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested",
                 "REVIEW_REQUIRED": "review required"}.get(live["reviewDecision"], "no review rule"))
    bits.append({"SUCCESS": "CI green", "FAILURE": "CI red", "ERROR": "CI red",
                 "PENDING": "CI pending", "EXPECTED": "CI pending"}.get(live["ci"], "CI none"))
    if live["mergeable"] == "CONFLICTING":
        bits.append("conflicting")
    elif live["mergeable"] == "UNKNOWN":
        bits.append("mergeable unknown")
    return ", ".join(bits)


def latest_only(claims):
    best = {}
    for c in claims:
        k = (c["page"], c["repo"], c["number"])
        if k not in best or (c["as_of"] or "") > (best[k]["as_of"] or ""):
            best[k] = c
    return list(best.values())


class InputError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"check_volatile: {message}", file=sys.stderr)
        sys.exit(EXIT_ERROR)


def _iso_date(s):
    d = valid_date(s)
    if not d:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {s}")
    return d


def run(argv=None):
    ap = _Parser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--all", action="store_true", help="check every claim, not only the newest per PR per page")
    ap.add_argument("--json", action="store_true", help="print every checked claim with its live state as JSON")
    ap.add_argument("--today", type=_iso_date, default=date.today().isoformat())
    args = ap.parse_args(argv)
    if CONFIG_ERROR:
        print(f"check_volatile: {CONFIG_ERROR}", file=sys.stderr)
        return EXIT_ERROR

    claims = []
    for p in args.pages:
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"check_volatile: cannot read {p}: {e}", file=sys.stderr)
            return EXIT_ERROR
        fields, fm_lines = parse_frontmatter(text)
        try:
            snap = extract_snapshot(p, fields)
        except InputError as e:
            print(f"check_volatile: {e}", file=sys.stderr)
            return EXIT_ERROR
        claims.extend(snap if snap is not None else extract(p, text, frontmatter_date(fields), fm_lines))
    if not args.all and not args.json:
        claims = latest_only(claims)
    if not claims:
        print("no volatile PR claims found", file=sys.stderr)
        return EXIT_OK
    live, errors = resolve((c["repo"], c["number"]) for c in claims)
    for e in errors:
        print(f"check_volatile: GitHub: {e}", file=sys.stderr)

    today = date.fromisoformat(args.today)
    stale = unchecked = 0
    for c in claims:
        lv = live.get((c["repo"], c["number"]), UNCHECKED)
        bad, unknown = verdict(c["claims"], lv, c["inferred_repo"])
        c["live"] = lv if isinstance(lv, dict) and lv is not UNCHECKED else None
        c["live_text"] = describe(lv)
        c["contradicted"] = bad
        c["unchecked"] = not bad and bool(unknown)
        c["unknown"] = unknown
        c["age_days"] = (today - date.fromisoformat(c["as_of"])).days if c["as_of"] else None
        stale += bool(bad)
        unchecked += c["unchecked"]
    code = EXIT_STALE if stale else EXIT_UNCHECKED if unchecked else EXIT_OK
    if args.json:
        json.dump(claims, sys.stdout, indent=1, ensure_ascii=False)
        print()
        return code
    ordered = sorted(claims, key=lambda c: (c["page"], c["line"]))
    for c in ordered:
        if c["contradicted"]:
            ref = f"{c['repo']}#{c['number']}" + ("?" if c["inferred_repo"] else "")
            print(f"{c['page']}:{c['line']}  {ref}  claimed {', '.join(c['claims'])} "
                  f"(as of {c['as_of']}, {c['age_days']}d)  now: {c['live_text']}")
    for c in ordered:
        if c["unchecked"]:
            ref = f"{c['repo']}#{c['number']}" + ("?" if c["inferred_repo"] else "")
            print(f"{c['page']}:{c['line']}  {ref}  unchecked {', '.join(c['unknown'])} "
                  f"(as of {c['as_of']})  GitHub: {c['live_text']}")
    print(f"{stale} stale, {unchecked} unchecked, of {len(claims)} claims", file=sys.stderr)
    return code


def main(argv=None):
    try:
        return run(argv)
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
