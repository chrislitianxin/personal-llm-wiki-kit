#!/usr/bin/env python3
"""Run the fixture-wiki eval: one headless Claude Code agent per question and trial.

Each trial gets a fresh copy of `evals/fixture/` in a temp folder. Its CLAUDE.md is
rendered from the kit's schema template (`--schema`) with the fixture's
Configuration block, and the agent gets the kit's `wiki-query` skill (`--skill`)
as its instructions. So an edit to either file changes what the eval measures,
and a run before and after the edit tells you whether it helped.

The agent has Read, Glob and Grep only. Pages read are taken from its tool calls,
not from what it reports. Then `grade.py` scores the run.

Usage:
  python3 evals/run.py --label baseline                      # every case, 1 trial
  python3 evals/run.py --label try1 --trials 3 --jobs 6
  python3 evals/run.py --label try1 --skill /tmp/SKILL.md --cases c05 c06
  python3 evals/compare.py evals/runs/<base> evals/runs/<try1>

Needs the `claude` CLI on PATH. Runs land in evals/runs/<label>-<time>/ (gitignored).
"""
import argparse, concurrent.futures as cf, datetime, hashlib, json, os, re, shutil
import subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
FIXTURE = os.path.join(HERE, "fixture")
EVAL_DATE = "2026-12-20"  # fixed, so "today" answers do not drift with the calendar

HARNESS = """You are a wiki-query agent under evaluation. Answer ONE question using ONLY the personal LLM wiki rooted at {root}/.

You are running the `wiki-query` skill. Its instructions follow between the SKILL markers. Follow them, except where the constraints below say otherwise.

<<<SKILL
{skill}
SKILL>>>

Constraints for this evaluation:
- Allowed files: anything under {root}/ except sources/, scratch/ and wiki/eval/, plus files outside the wiki that a wiki page points to (check they exist with Glob; do not read their contents).
- FORBIDDEN: {root}/sources/ (do not read or grep into it; answer from wiki pages only).
- Tools: Read, Glob and Grep only. There is no shell, so you cannot run scripts such as check_volatile.py, and no web or MCP access. Where the skill says to run a script, say what you could not check instead.
- Read-only: skip every write the skill asks for (log entries, regenerating now.md). Answer from the files as they are.
- No prior knowledge: every claim must come from a wiki page you read in this session. If the wiki does not answer the question, say what is missing.
- The question is asked by the wiki's owner (named in CLAUDE.md "Configuration"). Today's date is {date}.

QUESTION: "{question}"

Your final message must be EXACTLY this structure:

## Answer
<the answer in a few sentences or bullets, citing wiki pages inline as [[page-slug]]>

## Pages cited
<one path per line, relative to the wiki root: the pages your answer relies on>
"""


def strip_frontmatter(text):
    m = re.match(r"^---\n.*?\n---\n", text, re.S)
    return text[m.end():] if m else text


def render_schema(schema_path, root):
    with open(schema_path, encoding="utf-8") as f:
        tmpl = f.read()
    with open(os.path.join(FIXTURE, "config.md"), encoding="utf-8") as f:
        config = f.read().rstrip() + "\n\n"
    out = re.sub(r"^## Configuration\n.*?(?=^## )", lambda _: config, tmpl, count=1, flags=re.M | re.S)
    return out.replace("<WIKI_ROOT>", root)


def render_skill(skill_path, root):
    with open(skill_path, encoding="utf-8") as f:
        s = strip_frontmatter(f.read())
    return s.replace("<WIKI_ROOT>", root).replace("<DOCS_ROOT>", os.path.join(root, "sources", "docs"))


def make_workspace(schema_path):
    ws = tempfile.mkdtemp(prefix="wikieval-")
    for name in os.listdir(FIXTURE):
        src = os.path.join(FIXTURE, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(ws, name))
    root = os.path.join(ws, "wiki")
    for d, _, files in os.walk(root):  # fixture pages write absolute paths as <WS>/...
        for fn in files:
            if fn.endswith(".md"):
                p = os.path.join(d, fn)
                with open(p, encoding="utf-8") as f:
                    t = f.read()
                if "<WS>" in t:
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(t.replace("<WS>", ws))
    with open(os.path.join(root, "CLAUDE.md"), "w", encoding="utf-8") as f:
        f.write(render_schema(schema_path, root))
    os.makedirs(os.path.join(ws, "cwd"))
    return ws


def static_prefix(pattern):
    """The folder part of a glob before its first wildcard: `sources/**/*.md` -> `sources`."""
    parts = []
    for part in pattern.split("/"):
        if any(ch in part for ch in "*?[{"):
            break
        parts.append(part)
    return "/".join(parts)


def search_targets(inp, file_glob, cwd):
    """Paths a Grep or Glob call searched: its `path`, and the fixed folder of its file glob."""
    out = [inp["path"]] if inp.get("path") else []
    prefix = static_prefix(file_glob or "")
    if prefix:
        out.append(os.path.normpath(os.path.join(inp.get("path") or cwd, prefix)))
    return out


def parse_stream(stdout, cwd=""):
    reads, search_paths, final, usage, tool_calls = [], [], "", {}, 0
    result = {}
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    tool_calls += 1
                    inp = block.get("input", {})
                    if block.get("name") == "Read" and inp.get("file_path"):
                        reads.append(inp["file_path"])
                    elif block.get("name") == "Glob":
                        search_paths += search_targets(inp, inp.get("pattern"), cwd)
                    elif block.get("name") == "Grep":
                        search_paths += search_targets(inp, inp.get("glob"), cwd)
                elif block.get("type") == "text":
                    final = block.get("text", "") or final
        elif ev.get("type") == "result":
            result = ev
    usage = result.get("usage", {}) or {}
    tokens = sum(usage.get(k, 0) or 0 for k in
                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    return {
        "final_text": result.get("result") or final, "reads": reads, "search_paths": search_paths,
        "tokens": tokens, "output_tokens": usage.get("output_tokens", 0) or 0,
        "cost_usd": result.get("total_cost_usd", 0.0) or 0.0, "turns": result.get("num_turns", 0) or 0,
        "tool_calls": tool_calls, "is_error": bool(result.get("is_error")) or not result,
        "subtype": result.get("subtype", ""),
    }


def trial_error(parsed, returncode, stderr, stdout):
    """Why a trial has no gradable answer, or None. Running out of turns is the skill's
    failure, so that trial is graded rather than reported as a run error."""
    if parsed.get("subtype") == "error_max_turns":
        return None
    if parsed.get("is_error") or returncode != 0:
        return (stderr or stdout)[-300:] or f"exit {returncode}"
    return None


LIVE, LIVE_LOCK = set(), threading.Lock()  # running `claude` children, killed on Ctrl-C


def run_claude(cmd, cwd, timeout):
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         stdin=subprocess.DEVNULL)
    with LIVE_LOCK:
        LIVE.add(p)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise
    finally:
        with LIVE_LOCK:
            LIVE.discard(p)
    return p.returncode, out, err


def run_trial(case, trial, a, out_dir):
    ws = make_workspace(a.schema)
    root = os.path.join(ws, "wiki")
    prompt = HARNESS.format(root=root, skill=render_skill(a.skill, root), date=EVAL_DATE,
                            question=case["question"])
    cmd = ["claude", "-p", prompt, "--model", a.model, "--output-format", "stream-json", "--verbose",
           "--tools", "Read,Glob,Grep", "--allowedTools", "Read", "Glob", "Grep",
           "--add-dir", ws, "--strict-mcp-config", "--no-session-persistence",
           "--setting-sources", "project", "--max-turns", str(a.max_turns)]
    t0 = time.time()
    rec = {"id": case["id"], "trial": trial, "workspace": ws, "question": case["question"]}
    try:
        cwd = os.path.join(ws, "cwd")
        code, out, errtext = run_claude(cmd, cwd, a.timeout)
        parsed = parse_stream(out, cwd)
        err = trial_error(parsed, code, errtext, out)
        del parsed["is_error"], parsed["subtype"]
        rec.update(parsed)
        if err:
            rec["error"] = err
    except subprocess.TimeoutExpired:
        rec["error"] = f"timeout after {a.timeout}s"
    finally:
        if not a.keep:
            shutil.rmtree(ws, ignore_errors=True)
    rec["seconds"] = round(time.time() - t0, 1)
    with open(os.path.join(out_dir, f"{case['id']}-t{trial}.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    return rec


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--label", default="run")
    ap.add_argument("--cases", nargs="*", help="case ids (default: every case in --split)")
    ap.add_argument("--split", choices=["train", "holdout", "all"], default="train",
                    help="train cases pick changes; holdout cases only confirm a kept one")
    ap.add_argument("--cases-file", default=os.path.join(HERE, "cases.jsonl"))
    ap.add_argument("--skill", default=os.path.join(KIT, "skills", "wiki-query", "SKILL.md"))
    ap.add_argument("--schema", default=os.path.join(KIT, "templates", "CLAUDE.md.tmpl"))
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--out", default=os.path.join(HERE, "runs"))
    ap.add_argument("--keep", action="store_true", help="keep temp workspaces")
    a = ap.parse_args()
    if not shutil.which("claude"):
        sys.exit("run.py needs the `claude` CLI on PATH")

    with open(a.cases_file, encoding="utf-8") as f:
        cases = [json.loads(l) for l in f if l.strip()]
    if a.cases:
        unknown = set(a.cases) - {c["id"] for c in cases}
        if unknown:
            sys.exit(f"unknown case ids: {sorted(unknown)}")
        cases = [c for c in cases if c["id"] in a.cases]
    elif a.split != "all":
        cases = [c for c in cases if c.get("split", "train") == a.split]

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(a.out, f"{a.label}-{stamp}")
    os.makedirs(out_dir)
    meta = {"label": a.label, "model": a.model, "split": a.split, "trials": a.trials, "date": EVAL_DATE,
            "skill": os.path.relpath(a.skill, KIT) if a.skill.startswith(KIT) else a.skill,
            "skill_sha": sha(a.skill), "schema_sha": sha(a.schema),
            "cases_file": os.path.abspath(a.cases_file), "cases": [c["id"] for c in cases]}
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    jobs = [(c, t) for t in range(a.trials) for c in cases]
    print(f"{len(jobs)} trials ({len(cases)} cases x {a.trials}) with {a.model}, {a.jobs} at a time -> {out_dir}")
    ex = cf.ThreadPoolExecutor(max_workers=a.jobs)
    futs = {ex.submit(run_trial, c, t, a, out_dir): (c["id"], t) for c, t in jobs}
    try:
        for fut in cf.as_completed(futs):
            cid, t = futs[fut]
            try:
                r = fut.result()
            except Exception as e:  # the trial writes no record, so compare.py sees it missing
                print(f"  {cid}-t{t}: FAILED {e!r}", flush=True)
                continue
            flag = " ERROR " + r["error"][:60] if r.get("error") else ""
            print(f"  {cid}-t{t}: {r['seconds']}s, {r.get('tool_calls', 0)} tool calls{flag}", flush=True)
    except KeyboardInterrupt:
        ex.shutdown(wait=False, cancel_futures=True)
        with LIVE_LOCK:
            for p in LIVE:
                p.kill()
        ex.shutdown(wait=True)  # running trials finish their cleanup
        sys.exit("interrupted: queued trials cancelled, running ones killed")
    ex.shutdown()
    sys.path.insert(0, HERE)
    import grade
    grade.print_summary(grade.write_summary(out_dir, a.cases_file))


if __name__ == "__main__":
    main()
