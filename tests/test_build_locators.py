#!/usr/bin/env python3
"""Tests for scripts/build_locators.py: which wiki's allowlist the session filter reads."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")


def make_wiki(root, names):
    os.makedirs(os.path.join(root, "wiki", "people"))
    os.makedirs(os.path.join(root, "scripts"))
    with open(os.path.join(root, "index.md"), "w") as f:
        f.write("# Index\n")
    with open(os.path.join(root, "wiki", "people", "allowlist.md"), "w") as f:
        f.write("# People allowlist\n\n## Active\n\n"
                + "".join(f'- U0{i} {n.lower().replace(" ", "-")} "{n}" — engineer\n' for i, n in enumerate(names))
                + "\n## Candidates\n\n- `kim-poe` — seen 3 times\n")
    for s in ("build_locators.py", "capture_sessions.py"):
        shutil.copy(os.path.join(SCRIPTS, s), os.path.join(root, "scripts", s))


class Classify(unittest.TestCase):
    def test_folders_above_the_docs_root_do_not_type_a_doc(self):
        sys.path.insert(0, SCRIPTS)
        try:
            import build_locators as bl
        finally:
            sys.path.remove(SCRIPTS)
        old = bl.DOCS
        bl.DOCS = "/home/x/bench-results/docs"
        try:
            self.assertEqual(bl.classify("/home/x/bench-results/docs/route/specs/eta-spec.md"), "spec")
            self.assertEqual(bl.classify("/home/x/bench-results/docs/route/bench/latency.md"), "benchmark")
        finally:
            bl.DOCS = old

    def test_folders_above_home_do_not_type_a_doc(self):
        sys.path.insert(0, SCRIPTS)
        try:
            import build_locators as bl
        finally:
            sys.path.remove(SCRIPTS)
        old = bl.DOCS, bl.HOME
        bl.DOCS, bl.HOME = "", "/Users/bench-results"
        try:
            self.assertEqual(bl.classify("/Users/bench-results/route/specs/eta-spec.md"), "spec")
        finally:
            bl.DOCS, bl.HOME = old


class BuildLocatorsRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.a = os.path.join(self.tmp, "a")
        self.b = os.path.join(self.tmp, "b")
        make_wiki(self.a, ["Alex Doe"])
        make_wiki(self.b, ["Sam Roe"])
        os.makedirs(os.path.join(self.tmp, "transcripts"))
        self.env = {k: v for k, v in os.environ.items() if k != "WIKI_ROOT"}
        self.env.update(HOME=self.tmp, WIKI_LOCATORS_CACHE=os.path.join(self.tmp, "cache"),
                        WIKI_LOCATORS_TRANSCRIPTS=os.path.join(self.tmp, "transcripts"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_script(self, wiki, *args, wiki_root_env=None, **extra_env):
        env = dict(self.env, **extra_env)
        if wiki_root_env:
            env["WIKI_ROOT"] = wiki_root_env
        p = subprocess.run([sys.executable, os.path.join(wiki, "scripts", "build_locators.py"), *args, "--dry-run"],
                           capture_output=True, text=True, env=env)
        m = re.search(r"filter=(\S+)", p.stderr)
        return p.returncode, m.group(1) if m else None, p.stderr

    def test_env_naming_another_wiki_exits_4(self):
        code, _, err = self.run_script(self.a, wiki_root_env=self.b)
        self.assertEqual(code, 4, err)

    def test_flag_overrides_env(self):
        code, _, err = self.run_script(self.a, "--wiki-root", self.a, wiki_root_env=os.path.join(self.tmp, "none"))
        self.assertEqual(code, 0, err)

    def test_flag_reaches_the_filter(self):
        own = self.run_script(self.b)
        for args in (("--wiki-root", self.b), ("--wiki-root=" + self.b,)):
            code, fid, err = self.run_script(self.a, *args)
            self.assertEqual(code, 0, err)
            self.assertEqual(fid, own[1])
        self.assertNotEqual(self.run_script(self.a)[1], own[1])

    def test_abbreviated_flag_is_rejected(self):
        code, _, err = self.run_script(self.a, "--wiki", self.b)
        self.assertEqual(code, 2, err)
        self.assertIn("unrecognized arguments", err)

    def test_allowlist_edit_changes_filter_id(self):
        before = self.run_script(self.a)[1]
        with open(os.path.join(self.a, "wiki", "people", "allowlist.md"), "a") as f:
            f.write("- `lee-moe` — seen 3 times\n")
        self.assertNotEqual(self.run_script(self.a)[1], before)

    def test_note_edit_keeps_filter_id(self):
        before = self.run_script(self.a)[1]
        path = os.path.join(self.a, "wiki", "people", "allowlist.md")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("seen 3 times", "seen 3 times; promoted 2026-12-16"))
        self.assertEqual(self.run_script(self.a)[1], before)

    def test_env_changes_filter_id(self):
        base = self.run_script(self.a)[1]
        self.assertNotEqual(self.run_script(self.a, CAPTURE_SKIP_SKILLS="some-skill")[1], base)
        self.assertNotEqual(self.run_script(self.a, CAPTURE_ALLOW_EMPTY_ALLOWLIST="1")[1], base)
        self.assertNotEqual(self.run_script(self.a, WIKI_OWNER_NAME="Alex Doe")[1], base)
        with open(os.path.join(self.a, "scripts", "capture_sessions.py"), "a") as f:
            f.write("\n# rule change\n")
        self.assertNotEqual(self.run_script(self.a)[1], base)

    def test_filter_id_does_not_depend_on_hash_seed(self):
        with open(os.path.join(self.a, "wiki", "people", "allowlist.md"), "a") as f:
            f.write('- U09 alice-smith "Alice Smith" — engineer\n- `alice-smith` — seen 3 times\n')
        ids = {self.run_script(self.a, PYTHONHASHSEED=str(seed))[1] for seed in range(1, 9)}
        self.assertEqual(len(ids), 1, ids)

    def test_missing_flag_value_is_a_usage_error(self):
        code, _, err = self.run_script(self.a, "--wiki-root")
        self.assertEqual(code, 2, err)

    def test_without_capture_sessions_uses_builtin_filter(self):
        os.remove(os.path.join(self.a, "scripts", "capture_sessions.py"))
        code, fid, err = self.run_script(self.a, wiki_root_env=self.b)
        self.assertEqual(code, 0, err)
        self.assertTrue(fid.startswith("builtin:"), fid)

    def test_broken_capture_sessions_fails_closed(self):
        with open(os.path.join(self.a, "scripts", "capture_sessions.py"), "w") as f:
            f.write("import no_such_dep\n")
        code, _, err = self.run_script(self.a)
        self.assertEqual(code, 1, err)


if __name__ == "__main__":
    unittest.main()
