"""Helpers shared by bench suites."""
import importlib.util
import json
import os
import sys

BENCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.dirname(BENCH)
SCRIPTS = os.path.join(KIT, "scripts")


def cases(path):
    """Read a JSONL case file; lines starting with // are comments."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            c = json.loads(line)
            if c.get("split") not in ("dev", "holdout"):
                raise ValueError(f"{path}:{n}: split must be dev or holdout")
            out.append(c)
    ids = [c["id"] for c in out]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise ValueError(f"{path}: duplicate ids {sorted(dup)}")
    return out


def load_script(name, env=None):
    """Import scripts/<name>.py fresh, with env set first (scripts read config at import)."""
    old = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        spec = importlib.util.spec_from_file_location(f"bench_{name}_{id(env)}", os.path.join(SCRIPTS, name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, SCRIPTS)
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path.remove(SCRIPTS)
        return mod
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
