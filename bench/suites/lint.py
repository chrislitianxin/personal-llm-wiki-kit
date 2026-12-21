"""Lint: does lint.py flag the defects an LLM-maintained wiki repeats, and stay quiet on clean pages?

Each case writes base.py's clean wiki to a temp folder, applies its file operations, and runs
scripts/lint.py --json. Score is balanced accuracy over flag and clean cases.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from _util import BENCH, SCRIPTS, cases

ABOUT = "lint.py on planted defects vs clean variants"
HERE = os.path.join(BENCH, "suites", "lint")
sys.path.insert(0, HERE)
import base  # noqa: E402


def apply(root, ops):
    for op in ops:
        p = os.path.join(root, op[1])
        if op[0] == "write":
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w", encoding="utf-8").write(op[2])
        elif op[0] == "append":
            open(p, "a", encoding="utf-8").write(op[2])
        elif op[0] == "replace":
            text = open(p, encoding="utf-8").read()
            if op[2] not in text:
                raise ValueError(f"replace target not found in {op[1]}: {op[2]!r}")
            open(p, "w", encoding="utf-8").write(text.replace(op[2], op[3], 1))
        elif op[0] == "delete":
            os.remove(p)
        else:
            raise ValueError(f"unknown op {op[0]}")


def run():
    results, sides = [], {}
    for c in cases(os.path.join(HERE, "cases.jsonl")):
        tmp = tempfile.mkdtemp(prefix="bench-lint-")
        try:
            for rel, text in base.BASE.items():
                p = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w", encoding="utf-8").write(text)
            apply(tmp, c["ops"])
            p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "lint.py"), "--wiki-root", tmp, "--json"],
                               capture_output=True, text=True, timeout=60)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # lint.py --json always prints a list; empty stdout means it died (a traceback also exits 1).
        try:
            issues = json.loads(p.stdout) if p.stdout.strip() else None
        except ValueError:
            issues = None
        crashed = issues is None or p.returncode not in (0, 1)
        if crashed:
            issues = [{"kind": "crash", "file": "", "detail": p.stderr[-300:]}]
        flagged = p.returncode == 1 and bool(issues)
        ok = not crashed and flagged == (c["expect"] == "flag")
        side = c["expect"]
        sides[(c["split"], side)] = sides.get((c["split"], side), 0) + 1
        shown = "; ".join(f"{i['kind']}:{i['file']}:{i['detail']}" for i in issues[:3])
        results.append({"id": c["id"], "split": c["split"], "side": side, "ok": ok,
                        "detail": f"[{c['cat']}] expected {side}, exit {p.returncode}" + (f" ({shown})" if shown else "")})
    for r in results:
        r["weight"] = 0.5 / sides[(r["split"], r["side"])]
    metrics = {}
    for sp in ("dev", "holdout"):
        rs = [r for r in results if r["split"] == sp]
        metrics[f"{sp}_missed"] = sum(1 for r in rs if r["side"] == "flag" and not r["ok"])
        metrics[f"{sp}_false_flags"] = sum(1 for r in rs if r["side"] == "clean" and not r["ok"])
    return {"results": results, "metrics": metrics}
