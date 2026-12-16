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
        f.write("# Allowlist\n\n## Active\n\n" + "".join(f"- {n.lower().replace(' ', '-')} — {n}\n" for n in names))
    for s in ("build_locators.py", "capture_sessions.py"):
        shutil.copy(os.path.join(SCRIPTS, s), os.path.join(root, "scripts", s))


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

    def run_script(self, wiki, *args, wiki_root_env=None):
        env = dict(self.env)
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
            f.write("- kim-poe — Kim Poe\n")
        self.assertNotEqual(self.run_script(self.a)[1], before)


if __name__ == "__main__":
    unittest.main()
