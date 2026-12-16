#!/usr/bin/env python3
"""
Stable ids and ages for the wiki inbox's decision items, plus the rules that
close low-risk items without a human.

State: <wiki root>/state/inbox-items.json (keep it out of git; it holds
candidate names). Every command is safe to re-run.

Run from anywhere:  python3 scripts/inbox_items.py [--wiki-root PATH] <command>
Exit 0 = ok, 1 = error (message on stdout as JSON).

Categories:
  person    candidate for wiki/people/allowlist.md (key = handle)
  adr       decision in flight the nightly did not file (key = slug)
  conflict  two pages or sources disagree (key = slug)
  ask       something owed by the owner (key = slug)

Commands:
  upsert [--date D] < items.json   record this run's fresh sightings
  resolve --pass1 complete|incomplete [--date D] [--no-gh]
                                   apply the auto rules, print what changed
  render [--date D]                markdown for the inbox (ids + ages)
  top [--n 3] [--date D]           the decisions to put in the morning debrief
  asked --channel C --ts T --ids w1,w2 [--date D]
  open-posts [--date D]            debrief posts that still have open answers
  parse-replies < replies.json     map the owner's thread replies to answers
  answer ID VERDICT [--ts T] [--date D]   VERDICT: yes | no | later
  pending                          answered-yes / ready items to apply
  done ID [--note TEXT]            mark a pending item applied
  list [--cat C] [--all]           items (open only by default)
  seed FILE                        bulk-load items with past sighting dates
                                   (status open or expired only)

PR refs: "owner/repo#123", or "alias#123" when state/inbox-config.json maps
the alias: {"repos": {"api": "my-org/api-service"}}. A GitHub pull URL also
works. Refs that do not parse are kept under refs.unparsed and make the item
count as gated. PR state comes from `gh api graphql`; when that fails, items
stay as they are.

Rules (constants below):
  person    expires after PERSON_TTL days without a fresh sighting. A later
            sighting reopens the same id. "no" suppresses it for NO_SUPPRESS
            days. This script never edits the allowlist: "yes" only lists the
            person in `pending` for the nightly to apply.
  adr       gate PRs all merged -> ready_to_file. A gate PR closed unmerged ->
            dropped. No fresh sighting for ADR_TTL days (GATED_ADR_TTL when
            gated) -> expired.
  conflict  a page in refs.pages whose body (frontmatter excluded) changed
            since the last sighting -> resolved. No sighting for CONFLICT_TTL
            days -> expired. A later sighting reopens it.
  ask       closes when every ref PR is merged or closed. With a PR still open
            it stays up to GATED_ASK_TTL days; without PRs it expires after
            ASK_TTL days unseen.
  TTL rules apply to open items only, and only on a run where the Slack pass
  completed (`--pass1 complete`). An answered item waits for `done`. A later
  "no" or "later" from the owner overrides a "yes" that is not applied yet.
  "no" to an adr, conflict or ask closes it for good: later sightings return
  "declined" and do not reopen it.
"""
import argparse
import datetime as dt
import fcntl
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

CATS = ("person", "adr", "conflict", "ask")
OPEN = ("open", "ready_to_file", "answered")
REOPENABLE = ("expired", "dropped", "resolved", "done")

PERSON_TTL = 14
NO_SUPPRESS = 60
ADR_TTL = 14
GATED_ADR_TTL = 30
CONFLICT_TTL = 7
ASK_TTL = 14
GATED_ASK_TTL = 60
ASK_AGAIN_AFTER = 3
LATER_DAYS = 7
MAX_PER_CAT = 2
PERSON_ASK_MIN_SIGHTINGS = 5
PERSON_ASK_MIN_SPAN = 7
ADR_ASK_MIN_SIGHTINGS = 3

FULL_PR_RE = re.compile(r"^([a-z0-9_.-]+/[a-z0-9_.-]+)#(\d+)$")
ALIAS_PR_RE = re.compile(r"^([a-z0-9_.-]+)#(\d+)$")
URL_PR_RE = re.compile(r"github\.com/([a-z0-9_.-]+/[a-z0-9_.-]+)/pull/(\d+)")

ROOT = ""


class Fail(Exception):
    pass


def is_wiki_root(p):
    return os.path.isdir(os.path.join(p, "wiki")) and os.path.isfile(os.path.join(p, "index.md"))


def find_wiki_root(start):
    for origin in (start, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        cur = os.path.abspath(origin)
        while True:
            if is_wiki_root(cur):
                return cur
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    return None


def today(args):
    return dt.date.fromisoformat(args.date) if getattr(args, "date", None) else dt.date.today()


def days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def plus(d, n):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat()


class Store:
    def __init__(self):
        self.path = os.path.join(ROOT, "state", "inbox-items.json")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.lock = open(self.path + ".lock", "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        if os.path.exists(self.path):
            with open(self.path) as f:
                self.data = json.load(f)
        else:
            self.data = {"version": 1, "next_id": 1, "items": {}, "asked": [], "pr_cache": {}}

    def save(self):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix="inbox-items.json.tmp.")
        with os.fdopen(fd, "w") as f:
            json.dump(self.data, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    @property
    def items(self):
        return self.data["items"]

    def new_id(self):
        i = self.data["next_id"]
        self.data["next_id"] = i + 1
        return f"w{i}"

    def find(self, cat, key):
        for iid, it in self.items.items():
            if it["cat"] == cat and it["key"] == key:
                return iid
        return None


def config():
    try:
        with open(os.path.join(ROOT, "state", "inbox-config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def aliases():
    return {k.lower(): v.lower() for k, v in (config().get("repos") or {}).items()}


def full_repo(ref):
    m = FULL_PR_RE.match(ref)
    if m:
        return m.group(1), int(m.group(2))
    m = ALIAS_PR_RE.match(ref)
    if m and m.group(1) in aliases():
        return aliases()[m.group(1)], int(m.group(2))
    return None, None


def norm_prs(raw):
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        raise Fail("refs.prs must be a list of strings")
    al = aliases()
    back = {v: k for k, v in al.items()}
    ok, bad = set(), set()
    for p in raw:
        if not isinstance(p, str):
            raise Fail("refs.prs must be a list of strings")
        s = p.strip().lower()
        m = URL_PR_RE.search(s)
        if m:
            s = f"{back.get(m.group(1), m.group(1))}#{m.group(2)}"
        if FULL_PR_RE.match(s) or (ALIAS_PR_RE.match(s) and s.split("#")[0] in al):
            ok.add(s)
        elif s:
            bad.add(p.strip())
    return sorted(ok), sorted(bad)


def history(it, date, event, note=""):
    it.setdefault("history", []).append({"date": date, "event": event, **({"note": note} if note else {})})


def page_path(slug):
    for sub in ("projects", "concepts", "repos", "decisions", "meta"):
        path = os.path.join(ROOT, "wiki", sub, slug + ".md")
        if os.path.exists(path):
            return path
    return None


def page_hash(slug):
    path = page_path(slug)
    if not path:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    m = re.match(r"^---\n.*?\n---\n", text, re.S)
    body = text[m.end():] if m else text
    return hashlib.sha1(body.encode()).hexdigest()


def gated(it):
    return bool(it["refs"].get("prs") or it["refs"].get("unparsed"))


def upsert_row(store, r, d):
    if not isinstance(r, dict):
        raise Fail("row must be an object")
    cat = r.get("cat")
    key = r.get("key")
    if cat not in CATS or not isinstance(key, str) or not key.strip():
        raise Fail(f"need cat in {CATS} and a string key")
    key = key.strip().lower()
    refs_in = r.get("refs") or {}
    if not isinstance(refs_in, dict):
        raise Fail("refs must be an object")
    prs, unparsed = norm_prs(refs_in.get("prs") or [])
    pages = refs_in.get("pages") or []
    if not isinstance(pages, list) or not all(isinstance(p, str) for p in pages):
        raise Fail("refs.pages must be a list of strings")
    meta = r.get("meta") or {}
    if not isinstance(meta, dict):
        raise Fail("meta must be an object")
    hashes = {p: page_hash(p) for p in pages} if cat == "conflict" else {}
    res = {}
    if unparsed:
        res["unparsed_refs"] = unparsed
    iid = store.find(cat, key)
    if iid is None:
        iid = store.new_id()
        store.items[iid] = {"id": iid, "cat": cat, "key": key, "status": "open", "first_seen": d,
                            "last_seen": d, "sightings": [d],
                            "refs": {"prs": prs, "pages": sorted(set(pages)), "unparsed": unparsed},
                            "page_hash": hashes, "title": r.get("title") or key,
                            "question": r.get("question"), "meta": meta}
        history(store.items[iid], d, "opened")
        return {"id": iid, "key": key, "state": "new", **res}
    it = store.items[iid]
    if d not in it["sightings"]:
        it["sightings"] = sorted(it["sightings"] + [d])
    it["last_seen"] = max(it["last_seen"], d)
    for k in ("title", "question"):
        if r.get(k):
            it[k] = r[k]
    it.setdefault("meta", {}).update(meta)
    refs = it.setdefault("refs", {})
    refs["prs"] = sorted(set(refs.get("prs", [])) | set(prs))
    refs["pages"] = sorted(set(refs.get("pages", [])) | set(pages))
    refs["unparsed"] = sorted(set(refs.get("unparsed", [])) | set(unparsed))
    if hashes:
        it.setdefault("page_hash", {}).update(hashes)
    state = it["status"]
    if state == "suppressed":
        if d >= it.get("suppressed_until", d):
            it["status"] = "open"
            history(it, d, "reopened", "suppression ended")
            state = "reopened"
    elif it.get("owner_no"):
        state = "declined"
    elif state in REOPENABLE:
        it["status"] = "open"
        it.pop("closed", None)
        cache = store.data.setdefault("pr_cache", {})
        for p in refs["prs"]:
            cache.pop(p, None)
        history(it, d, "reopened", "seen again after " + state)
        state = "reopened"
    return {"id": iid, "key": key, "state": state, "age_days": days(it["first_seen"], d),
            "sightings": len(it["sightings"]), **res}


def cmd_upsert(store, args):
    d = today(args).isoformat()
    try:
        rows = json.load(sys.stdin)
    except ValueError as e:
        raise Fail(f"stdin is not JSON: {e}")
    if isinstance(rows, dict):
        rows = rows.get("items", [])
    if not isinstance(rows, list):
        raise Fail("stdin must be a JSON list of items")
    out = []
    for r in rows:
        try:
            out.append(upsert_row(store, r, d))
        except Fail as e:
            out.append({"error": str(e), "row": r})
    store.save()
    return out


def prefetch_prs(store, refs):
    cache = store.data.setdefault("pr_cache", {})
    todo = {}
    for ref in refs:
        hit = cache.get(ref)
        if hit and hit["state"] == "merged":
            continue
        repo, num = full_repo(ref)
        if repo:
            todo.setdefault(repo, []).append((ref, num))
    for repo, prs in todo.items():
        owner, name = repo.split("/", 1)
        for i in range(0, len(prs), 50):
            chunk = prs[i:i + 50]
            fields = " ".join(f"p{n}: pullRequest(number: {n}) {{ state }}" for _, n in chunk)
            q = f'{{ repository(owner: "{owner}", name: "{name}") {{ {fields} }} }}'
            try:
                p = subprocess.run(["gh", "api", "graphql", "-f", "query=" + q],
                                   capture_output=True, text=True, timeout=45)
                body = json.loads(p.stdout or "null")
            except (subprocess.TimeoutExpired, OSError, ValueError):
                continue
            data = body.get("data") if isinstance(body, dict) else None
            repo_data = data.get("repository") if isinstance(data, dict) else None
            if not isinstance(repo_data, dict):
                continue
            for ref, n in chunk:
                node = repo_data.get(f"p{n}")
                if isinstance(node, dict) and isinstance(node.get("state"), str):
                    cache[ref] = {"state": node["state"].lower(), "checked": dt.date.today().isoformat()}


def pr_state(store, ref):
    hit = store.data.get("pr_cache", {}).get(ref)
    return hit["state"] if hit else None


def close(it, d, status, why):
    it["status"] = status
    it["closed"] = d
    history(it, d, status, why)
    return {"id": it["id"], "cat": it["cat"], "key": it["key"], "status": status, "why": why}


def cmd_resolve(store, args):
    d = today(args).isoformat()
    ttl = args.pass1 == "complete"
    changes = []
    if not args.no_gh:
        prefetch_prs(store, {p for it in store.items.values() if it["status"] in ("open", "answered")
                             and it["cat"] in ("adr", "ask") for p in it["refs"].get("prs", [])})
    for it in store.items.values():
        st = it["status"]
        if st == "suppressed" and d >= it.get("suppressed_until", d):
            it["status"] = "expired"
            history(it, d, "expired", "suppression ended, not seen again")
            continue
        if st != "open":
            continue
        idle = days(it["last_seen"], d)
        prs = it["refs"].get("prs", [])
        states = {p: pr_state(store, p) for p in prs}
        cat = it["cat"]
        if cat == "person":
            if ttl and idle > PERSON_TTL:
                changes.append(close(it, d, "expired", f"no sighting for {idle} days"))
        elif cat == "adr":
            if prs and any(s == "closed" for s in states.values()):
                changes.append(close(it, d, "dropped", "gate PR closed unmerged: " +
                                     ", ".join(p for p, s in states.items() if s == "closed")))
            elif prs and not it["refs"].get("unparsed") and all(s == "merged" for s in states.values()):
                it["status"] = "ready_to_file"
                history(it, d, "ready_to_file", "gate PRs merged: " + ", ".join(prs))
                changes.append({"id": it["id"], "cat": cat, "key": it["key"], "status": "ready_to_file",
                                "why": "gate PRs merged"})
            elif ttl and idle > (GATED_ADR_TTL if gated(it) else ADR_TTL):
                changes.append(close(it, d, "expired", f"no sighting for {idle} days"))
        elif cat == "conflict":
            old = it.get("page_hash") or {}
            changed = [p for p, h in old.items() if h and page_hash(p) not in (None, h)]
            if changed and idle >= 1:
                changes.append(close(it, d, "resolved", "page body changed since last sighting: " + ", ".join(changed)))
            elif ttl and idle > CONFLICT_TTL:
                changes.append(close(it, d, "expired", f"no sighting for {idle} days"))
        elif cat == "ask":
            if prs and all(s in ("merged", "closed") for s in states.values()):
                changes.append(close(it, d, "done", "PRs " + ", ".join(f"{p} {s}" for p, s in states.items())))
            elif ttl and idle > (GATED_ASK_TTL if gated(it) else ASK_TTL):
                changes.append(close(it, d, "expired", f"no sighting for {idle} days"))
    store.save()
    return changes


def age(it, d):
    return days(it["first_seen"], d)


def cmd_render(store, args):
    d = today(args).isoformat()
    names = {"person": "Candidate people", "adr": "ADR candidates", "conflict": "Conflicts", "ask": "Open asks"}
    lines = []
    for cat in CATS:
        its = sorted((i for i in store.items.values() if i["cat"] == cat and i["status"] in OPEN),
                     key=lambda i: (-len(i["sightings"]), i["first_seen"]))
        if not its:
            continue
        if cat == "person":
            lines.append(f"- **{names[cat]}** ({len(its)} open; id, age, runs seen): " + ", ".join(
                f"`{i['id']}` {i['key']} {age(i, d)}d×{len(i['sightings'])}" for i in its))
            continue
        lines.append(f"- **{names[cat]}** ({len(its)} open; id, age, runs seen):")
        for i in its:
            tag = {"ready_to_file": " · ready to file", "answered": " · answered yes"}.get(i["status"], "")
            lines.append(f"  - `{i['id']}` {age(i, d)}d ×{len(i['sightings'])} {i['title']}{tag}")
    recent = [i for i in store.items.values()
              if i["status"] not in OPEN and i.get("closed") and days(i["closed"], d) <= 1]
    if recent:
        lines.append("- **Closed by rule this run:** " + "; ".join(
            f"`{i['id']}` {i['key']} ({i['status']})" for i in recent))
    return "\n".join(lines) if lines else "- No open items."


def score(it):
    n = len(it["sightings"])
    span = days(it["first_seen"], it["last_seen"])
    if it["cat"] == "person":
        if n < PERSON_ASK_MIN_SIGHTINGS or span < PERSON_ASK_MIN_SPAN:
            return None
        return 100 + n
    if it["cat"] == "adr":
        if n < ADR_ASK_MIN_SIGHTINGS or gated(it):
            return None
        return 50 + n
    if it["cat"] == "conflict":
        return 40 + n if n >= 2 else None
    return None


def cmd_top(store, args):
    d = today(args).isoformat()
    cands = []
    for it in store.items.values():
        if it["status"] != "open" or not it.get("question"):
            continue
        if it.get("snooze_until") and d < it["snooze_until"]:
            continue
        last = it.get("last_asked")
        if last and days(last, d) < ASK_AGAIN_AFTER:
            continue
        s = score(it)
        if s is not None:
            cands.append((s, age(it, d), it))
    cands.sort(key=lambda x: (-x[0], -x[1]))
    picked, per_cat = [], {}
    for _, a, it in cands:
        if len(picked) == args.n or per_cat.get(it["cat"], 0) == MAX_PER_CAT:
            continue
        per_cat[it["cat"]] = per_cat.get(it["cat"], 0) + 1
        picked.append((a, it))
    return [{"id": it["id"], "cat": it["cat"], "question": it["question"], "age_days": a,
             "sightings": len(it["sightings"]), "options": ["yes", "no", "later"]} for a, it in picked]


def cmd_asked(store, args):
    d = today(args).isoformat()
    ids = [i for i in args.ids.split(",") if i]
    unknown = [i for i in ids if i not in store.items]
    if unknown:
        raise Fail("unknown ids: " + ", ".join(unknown))
    for i in ids:
        store.items[i]["last_asked"] = d
        store.items[i]["times_asked"] = store.items[i].get("times_asked", 0) + 1
    store.data["asked"].append({"date": d, "channel": args.channel, "ts": args.ts, "ids": ids, "recorded": {}})
    store.data["asked"] = store.data["asked"][-30:]
    store.save()
    return {"ok": True, "ids": ids}


OPEN_POST_DAYS = 30
VERDICTS = {"y": "yes", "n": "no", "skip": "later", "yes": "yes", "no": "no", "later": "later"}


def cmd_open_posts(store, args):
    d = today(args).isoformat()
    out = []
    for a in store.data["asked"]:
        if days(a["date"], d) > OPEN_POST_DAYS:
            continue
        live = [i for i in a["ids"] if store.items.get(i, {}).get("status") in ("open", "answered", "ready_to_file")]
        if live:
            out.append({"date": a["date"], "channel": a["channel"], "ts": a["ts"], "ids": live})
    return out


def apply_answer(store, iid, verdict, d):
    it = store.items.get(iid)
    if not it:
        raise Fail(f"unknown id {iid}")
    verdict = VERDICTS.get(verdict)
    if verdict is None:
        raise Fail("verdict must be yes, no or later")
    st = it["status"]
    if st == "answered" and verdict == "yes":
        return {"id": iid, "skipped": "already answered yes"}
    if st not in ("open", "ready_to_file", "answered"):
        return {"id": iid, "skipped": "status " + st}
    retract = st == "answered"
    if retract:
        it.pop("answer", None)
        it["status"] = "open"
    if verdict == "no":
        if it["cat"] == "person":
            it["status"] = "suppressed"
            it["suppressed_until"] = plus(d, NO_SUPPRESS)
            history(it, d, "answered", "no; suppressed until " + it["suppressed_until"])
        else:
            it["owner_no"] = True
            close(it, d, "dropped", "owner answered no")
    elif verdict == "yes":
        it["status"] = "answered"
        it["answer"] = "yes"
        history(it, d, "answered", "yes; nightly applies")
    else:
        it["snooze_until"] = plus(d, LATER_DAYS)
        history(it, d, "answered", "later; not asked before " + it["snooze_until"])
    r = {"id": iid, "verdict": verdict, "status": it["status"]}
    if retract:
        r["retracted"] = "yes"
    return r


def find_post(store, ts):
    n = ts_num(ts)
    return next((a for a in store.data["asked"] if ts_num(a.get("ts")) == n), None) if n is not None else None


def cmd_answer(store, args):
    d = today(args).isoformat()
    verdict = VERDICTS.get(args.verdict.lower())
    if verdict is None:
        raise Fail("verdict must be yes, no or later")
    post = None
    if args.ts:
        post = find_post(store, args.ts)
        if post is None:
            raise Fail(f"no debrief post with ts {args.ts}")
        if args.id not in post["ids"]:
            raise Fail(f"{args.id} was not asked in the post with ts {args.ts}")
        if post.get("recorded", {}).get(args.id) == verdict:
            return {"id": args.id, "skipped": "already recorded for this post"}
    r = apply_answer(store, args.id, verdict, d)
    if post is not None:
        post.setdefault("recorded", {})[args.id] = verdict
    store.save()
    return r


REPLY_RE = re.compile(r"\b(w\d+)\s*[:=-]?\s*(yes|no|later|skip|y|n)(?=$|[\s.,!])", re.I)
BARE_RE = re.compile(r"\s*(yes|no|later|y|n)\s*[.!]?\s*", re.I)


def ts_num(t):
    try:
        return float(t)
    except (TypeError, ValueError):
        return None


def parse_post(store, owner, post):
    post_ts = ts_num(post.get("post_ts"))
    if post_ts is None:
        raise Fail("post_ts is required for every post")
    asked = [i.lower() for i in post.get("ids", []) if isinstance(i, str)]
    rec = (find_post(store, post.get("post_ts")) or {}).get("recorded", {})
    latest = {}
    ignored = 0
    for r in post.get("replies", []):
        rts = ts_num(r.get("ts")) if isinstance(r, dict) else None
        if rts is None or rts <= post_ts or r.get("user") != owner:
            ignored += 1
            continue
        text = r.get("text") or ""
        pairs = [(i.lower(), v.lower()) for i, v in REPLY_RE.findall(text)]
        if not pairs and len(asked) == 1:
            m = BARE_RE.fullmatch(text)
            if m:
                pairs = [(asked[0], m.group(1).lower())]
        for iid, v in pairs:
            if iid in asked and (iid not in latest or rts >= latest[iid][0]):
                latest[iid] = (rts, VERDICTS[v])
    answers, same = [], []
    for iid, (rts, v) in latest.items():
        if rec.get(iid) == v:
            same.append(iid)
        else:
            answers.append({"id": iid, "verdict": v, "post_ts": post["post_ts"], "reply_ts": rts})
    return answers, same, ignored


def cmd_parse_replies(store, args):
    """stdin: {"owner": "<owner user id>", "posts": [{"post_ts": "<ts>", "ids": [...from open-posts],
    "replies": [{"user": "<id>", "ts": "<ts>", "text": "..."}]}]}. A single post may be given
    inline as {"owner", "post_ts", "ids", "replies"}. Counts only replies from the owner,
    posted after the post, with a ts; per id the latest reply wins. A bare yes/no/later counts
    only when one id was asked. Answers come back sorted by reply time."""
    try:
        data = json.load(sys.stdin)
    except ValueError as e:
        raise Fail(f"stdin is not JSON: {e}")
    owner = data.get("owner") if isinstance(data, dict) else None
    if not isinstance(owner, str) or not owner.strip():
        raise Fail("owner is required")
    posts = data.get("posts")
    if posts is None:
        posts = [data]
    if not isinstance(posts, list) or not all(isinstance(p, dict) for p in posts):
        raise Fail("posts must be a list of objects")
    answers, same, ignored = [], [], 0
    for post in posts:
        a, s_, n = parse_post(store, owner, post)
        answers += a
        same += s_
        ignored += n
    answers.sort(key=lambda x: x["reply_ts"])
    return {"answers": answers, "already_recorded": sorted(set(same)), "ignored_replies": ignored}


def already_applied(it):
    if it["cat"] == "person":
        path = os.path.join(ROOT, "wiki", "people", "allowlist.md")
        try:
            with open(path, encoding="utf-8") as f:
                active = f.read().split("## Candidates")[0]
        except OSError:
            return None
        if re.search(r"^- (?:\S+ )?" + re.escape(it["key"]) + r' "', active, re.M):
            return "handle already in Active"
    if it["cat"] == "adr" and glob.glob(os.path.join(ROOT, "wiki", "decisions", f"*-{it['key']}.md")):
        return "decision file exists"
    return None


def cmd_pending(store, args):
    out = []
    changed = False
    for i in store.items.values():
        if i["status"] not in ("answered", "ready_to_file"):
            continue
        why = already_applied(i)
        if why:
            close(i, dt.date.today().isoformat(), {"person": "promoted", "adr": "filed"}[i["cat"]], why)
            changed = True
            continue
        out.append({"id": i["id"], "cat": i["cat"], "key": i["key"], "title": i["title"],
                    "question": i.get("question"), "status": i["status"], "refs": i["refs"],
                    "meta": i.get("meta", {}),
                    "action": {"person": "move the handle from Candidates to Active in wiki/people/allowlist.md",
                               "adr": "file wiki/decisions/<date>-<key>.md",
                               "conflict": "apply the fix the question proposes",
                               "ask": "close the ask"}[i["cat"]]})
    if changed:
        store.save()
    return out


def cmd_done(store, args):
    it = store.items.get(args.id)
    if not it:
        raise Fail(f"unknown id {args.id}")
    if it["status"] not in ("answered", "ready_to_file"):
        raise Fail(f"{args.id} is {it['status']}, not pending")
    status = {"person": "promoted", "adr": "filed"}.get(it["cat"], "resolved")
    r = close(it, dt.date.today().isoformat(), status, args.note or "applied")
    store.save()
    return r


def cmd_list(store, args):
    its = [i for i in store.items.values()
           if (args.all or i["status"] in OPEN) and (not args.cat or i["cat"] == args.cat)]
    its.sort(key=lambda i: (i["cat"], i["first_seen"]))
    return [{k: i.get(k) for k in ("id", "cat", "key", "status", "title", "question", "refs", "first_seen", "last_seen")}
            | {"runs": len(i["sightings"])} for i in its]


def cmd_seed(store, args):
    with open(args.file) as f:
        rows = json.load(f)
    n = 0
    bad = [r.get("key") for r in rows if r.get("status", "open") not in ("open", "expired")]
    if bad:
        raise Fail("seed accepts status open or expired only; bad rows: " + ", ".join(map(str, bad[:5])))
    for r in rows:
        if store.find(r["cat"], r["key"]):
            continue
        prs, unparsed = norm_prs((r.get("refs") or {}).get("prs") or [])
        iid = store.new_id()
        sightings = sorted(set(r["sightings"]))
        store.items[iid] = {"id": iid, "cat": r["cat"], "key": r["key"], "status": r.get("status", "open"),
                            "first_seen": sightings[0], "last_seen": sightings[-1], "sightings": sightings,
                            "refs": {"prs": prs, "pages": (r.get("refs") or {}).get("pages", []), "unparsed": unparsed},
                            "title": r.get("title", r["key"]), "question": r.get("question"),
                            "meta": r.get("meta", {}),
                            "history": [{"date": sightings[0], "event": "seeded from inbox history"}]}
        n += 1
    store.save()
    return {"seeded": n}


def main():
    global ROOT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wiki-root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("upsert", "resolve", "render", "top", "asked", "answer"):
        p = sub.add_parser(name)
        p.add_argument("--date")
    sub.choices["resolve"].add_argument("--no-gh", action="store_true")
    sub.choices["resolve"].add_argument("--pass1", choices=("complete", "incomplete"), required=True)
    sub.choices["top"].add_argument("--n", type=int, default=3)
    for a in ("--channel", "--ts", "--ids"):
        sub.choices["asked"].add_argument(a, required=True)
    sub.choices["answer"].add_argument("id")
    sub.choices["answer"].add_argument("verdict")
    sub.choices["answer"].add_argument("--ts")
    p = sub.add_parser("list")
    p.add_argument("--cat", choices=CATS)
    p.add_argument("--all", action="store_true")
    sub.add_parser("open-posts").add_argument("--date")
    sub.add_parser("parse-replies")
    sub.add_parser("pending")
    p = sub.add_parser("done")
    p.add_argument("id")
    p.add_argument("--note")
    p = sub.add_parser("seed")
    p.add_argument("file")
    args = ap.parse_args()
    ROOT = os.path.abspath(args.wiki_root) if args.wiki_root else (find_wiki_root(os.getcwd()) or "")
    if not ROOT or not is_wiki_root(ROOT):
        print(json.dumps({"error": "not a wiki root (needs wiki/ and index.md)"}))
        return 1
    try:
        out = globals()["cmd_" + args.cmd.replace("-", "_")](Store(), args)
    except Fail as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(out if isinstance(out, str) else json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
