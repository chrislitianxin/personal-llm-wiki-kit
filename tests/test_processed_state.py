"""Run: python3 -m unittest discover -s tests"""
import json, os, subprocess, sys, tempfile, unittest, datetime

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
TODAY = datetime.date.today()
D1 = (TODAY - datetime.timedelta(days=3)).isoformat()
D2 = (TODAY - datetime.timedelta(days=2)).isoformat()

LOG = f"""# Wiki ops log

## [{D1}] distill | nightly | a
Processed Slack thread timestamps: 1795000000.000001
Processed PR numbers: my_repo#2, Org/api#3 (SNAPSHOTTED, merged), web#10, #11, gibberish text
Skipped PR numbers (already in seen set): web#9

## [{D2}] query | manual note
Processed PR numbers: my_repo#2
"""


def run(root, *args, check=True):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "processed_state.py"), "--wiki-root", root, *args],
                       capture_output=True, text=True)
    if check and p.returncode:
        raise AssertionError(p.stderr + p.stdout)
    return p


class ProcessedStateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.mkdir(os.path.join(self.root, "wiki"))
        open(os.path.join(self.root, "index.md"), "w").close()
        self.write_log(LOG)

    def write_log(self, text):
        with open(os.path.join(self.root, "log.md"), "w") as f:
            f.write(text)

    def seen(self, name="seen_prs.txt"):
        out = os.path.join(self.root, "out")
        run(self.root, "seen", "--nightly-only", "--out-dir", out)
        return open(os.path.join(out, name)).read().split()

    def test_parses_owner_repo_underscore_and_bare_numbers(self):
        run(self.root, "migrate")
        self.assertEqual(sorted(self.seen()), ["Org/api#3", "my_repo#2", "web#10", "web#11"])

    def test_non_nightly_record_keeps_nightly_mark(self):
        run(self.root, "migrate")
        self.assertIn("my_repo#2", self.seen())

    def test_removed_log_entry_leaves_seen_set(self):
        run(self.root, "migrate")
        self.assertIn("1795000000.000001", self.seen("seen_slack.txt"))
        self.write_log(LOG.replace("Processed Slack thread timestamps: 1795000000.000001\n", ""))
        run(self.root, "migrate")
        self.assertNotIn("1795000000.000001", self.seen("seen_slack.txt"))

    def test_second_migrate_leaves_file_untouched(self):
        run(self.root, "migrate")
        path = os.path.join(self.root, "state", "processed.json")
        before = open(path).read()
        run(self.root, "migrate")
        self.assertEqual(before, open(path).read())

    def test_rebuild_refused_after_add(self):
        run(self.root, "migrate")
        run(self.root, "add", "--date", D2, "--pr", "web#99")
        self.assertNotEqual(run(self.root, "migrate", check=False).returncode, 0)
        run(self.root, "migrate", "--add-only")
        self.assertIn("web#99", self.seen())

    def test_strip_log_refuses_unparsed_then_keeps_skipped_lines(self):
        run(self.root, "migrate")
        self.assertNotEqual(run(self.root, "strip-log", check=False).returncode, 0)
        run(self.root, "strip-log", "--allow-unparsed", "1")
        log = open(os.path.join(self.root, "log.md")).read()
        self.assertNotIn("Processed PR numbers", log)
        self.assertIn("Skipped PR numbers", log)
        self.assertTrue(json.load(open(os.path.join(self.root, "state", "processed.json")))["records_outside_log"])

    def test_headers_without_log_archive(self):
        out = run(self.root, "headers").stdout.splitlines()
        self.assertEqual(len(out), 1)
        self.assertIn("distill | nightly", out[0])

    def test_bad_date_rejected(self):
        self.assertNotEqual(run(self.root, "export-lines", "--since", "2026-13-01", check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
