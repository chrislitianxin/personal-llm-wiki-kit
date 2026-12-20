"""Locate: does wiki/locators.md answer "where is X" with a one-word grep?

Builds a fictional home folder (locate/fixture.py), runs build_locators.py on it, then
for each case tries every word of the query: a pass needs some word whose grep returns
at most GREP_CAP lines, one of them holding the target.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

from _util import BENCH, SCRIPTS, cases

ABOUT = "build_locators.py: one-word grep finds the target"
HERE = os.path.join(BENCH, "suites", "locate")
GREP_CAP = 15
STOP = {"the", "where", "where's", "is", "are", "for", "find", "pull", "up", "do", "we", "have", "a", "an", "of",
        "show", "me", "get", "on", "our", "my", "location", "page", "latest", "doc", "docs"}

sys.path.insert(0, HERE)
import fixture  # noqa: E402


def run():
    # The "bench" in the folder name is on purpose: type words above the docs root must not type a doc.
    tmp = tempfile.mkdtemp(prefix="bench-locate-")
    try:
        root = fixture.build(tmp)
        os.makedirs(os.path.join(root, "scripts"))
        for s in ("build_locators.py", "capture_sessions.py"):
            shutil.copy(os.path.join(SCRIPTS, s), os.path.join(root, "scripts", s))
        env = {k: v for k, v in os.environ.items() if k != "WIKI_ROOT"}
        env.update(HOME=tmp, WIKI_LOCATORS_CACHE=os.path.join(tmp, "cache"),
                   WIKI_LOCATORS_TRANSCRIPTS=os.path.join(tmp, ".claude", "projects"))
        p = subprocess.run([sys.executable, os.path.join(root, "scripts", "build_locators.py"), "--dry-run"],
                           capture_output=True, text=True, env=env, timeout=120)
        if p.returncode != 0:
            raise RuntimeError(f"build_locators exit {p.returncode}: {p.stderr[-800:]}")
        lines = p.stdout.splitlines()
        size = len(p.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    results = []
    for c in cases(os.path.join(HERE, "cases.jsonl")):
        target = c["target"] if c["target"].startswith("http") else "~/" + c["target"]
        present = any(target in ln for ln in lines)
        best = None
        for w in re.findall(r"[A-Za-z0-9][\w/-]*", c["query"].lower()):
            if w in STOP or len(w) < 3:
                continue
            hits = [ln for ln in lines if w in ln.lower()]
            if len(hits) <= GREP_CAP and any(target in ln for ln in hits):
                best = (w, len(hits))
                break
        ok = best is not None
        detail = (f"[{c['cat']}] found by '{best[0]}' ({best[1]} lines)" if ok else
                  f"[{c['cat']}] {'present but no word narrows to it' if present else 'not in registry'}: "
                  f"{c['query']} -> {c['target']}")
        results.append({"id": c["id"], "split": c["split"], "ok": ok, "detail": detail})
    return {"results": results, "metrics": {"entries": sum(1 for ln in lines if ln.startswith("- ")), "kb": size // 1024}}
