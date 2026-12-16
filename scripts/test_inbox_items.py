#!/usr/bin/env python3
"""Tests for inbox_items.py. Run: python3 scripts/test_inbox_items.py"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inbox_items.py")
OWNER = "UOWNER"


class InboxItemsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "wiki", "people"))
        os.makedirs(os.path.join(self.root, "wiki", "projects"))
        os.makedirs(os.path.join(self.root, "wiki", "decisions"))
        open(os.path.join(self.root, "index.md"), "w").close()
        with open(os.path.join(self.root, "wiki", "people", "allowlist.md"), "w") as f:
            f.write("# People allowlist\n\n## Active\n- U1 known-person \"Known\" — x\n\n## Candidates (auto-surfaced)\n")
        self.env = dict(os.environ)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *args, stdin=None, ok=True):
        p = subprocess.run([sys.executable, SCRIPT, "--wiki-root", self.root, *args],
                           input=json.dumps(stdin) if stdin is not None else None,
                           capture_output=True, text=True, env=self.env)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        out = p.stdout.strip()
        try:
            return json.loads(out), p.returncode
        except ValueError:
            return out, p.returncode

    def upsert(self, rows, date):
        return self.run_cmd("upsert", "--date", date, stdin=rows)[0]

    def person_asked(self):
        row = {"cat": "person", "key": "new-person", "question": "Add `new-person`?"}
        for d in ("2026-11-01", "2026-11-03", "2026-11-05", "2026-11-07", "2026-11-09"):
            self.upsert([row], d)
        top, _ = self.run_cmd("top", "--date", "2026-11-09")
        self.assertEqual([t["id"] for t in top], ["w1"])
        self.run_cmd("asked", "--channel", "D1", "--ts", "100.0", "--ids", "w1", "--date", "2026-11-09")

    def parse(self, replies, owner=OWNER, post_ts="100.0", ok=True):
        data = {"ids": ["w1"], "replies": replies}
        if owner is not None:
            data["owner"] = owner
        if post_ts is not None:
            data["post_ts"] = post_ts
        return self.run_cmd("parse-replies", stdin=data, ok=ok)

    def pending_ids(self):
        return [p["id"] for p in self.run_cmd("pending")[0]]

    def test_no_promotion_without_owner_reply(self):
        self.person_asked()
        parent = {"user": OWNER, "ts": "100.0", "text": "*Wiki* (reply in thread, e.g. `w1 yes`)\n• `w1` Add?"}
        other = {"user": "USOMEONE", "ts": "101.0", "text": "w1 yes"}
        no_ts = {"user": OWNER, "text": "w1 yes"}
        res, _ = self.parse([parent, other, no_ts])
        self.assertEqual(res["answers"], [])
        self.assertEqual(res["ignored_replies"], 3)
        self.assertEqual(self.pending_ids(), [])

    def test_missing_owner_or_post_ts_is_an_error(self):
        self.person_asked()
        reply = {"user": OWNER, "ts": "101.0", "text": "w1 yes"}
        for kw in ({"owner": None}, {"owner": ""}, {"post_ts": None}):
            res, code = self.parse([reply], ok=False, **kw)
            self.assertEqual(code, 1)
            self.assertIn("error", res)
        self.assertEqual(self.pending_ids(), [])

    def test_owner_yes_queues_promotion_once(self):
        self.person_asked()
        res, _ = self.parse([{"user": OWNER, "ts": "101.0", "text": "w1 yes"}])
        self.assertEqual([(a["id"], a["verdict"]) for a in res["answers"]], [("w1", "yes")])
        self.run_cmd("answer", "w1", "yes", "--ts", "100.0", "--date", "2026-11-10")
        self.assertEqual(self.pending_ids(), ["w1"])
        again, _ = self.parse([{"user": OWNER, "ts": "101.0", "text": "w1 yes"}])
        self.assertEqual(again["answers"], [])
        self.assertEqual(again["already_recorded"], ["w1"])
        skip, _ = self.run_cmd("answer", "w1", "yes", "--ts", "100.0")
        self.assertIn("skipped", skip)

    def test_later_no_retracts_unapplied_yes(self):
        self.person_asked()
        self.run_cmd("answer", "w1", "yes", "--ts", "100.0", "--date", "2026-11-10")
        posts = self.run_cmd("open-posts", "--date", "2026-11-10")[0]
        self.assertEqual([p["ids"] for p in posts], [["w1"]])
        res, _ = self.parse([{"user": OWNER, "ts": "101.0", "text": "w1 yes"},
                             {"user": OWNER, "ts": "102.0", "text": "actually w1 no"}])
        self.assertEqual([(a["id"], a["verdict"]) for a in res["answers"]], [("w1", "no")])
        out, _ = self.run_cmd("answer", "w1", "no", "--ts", "100.0", "--date", "2026-11-11")
        self.assertEqual(out["retracted"], "yes")
        self.assertEqual(self.pending_ids(), [])
        self.assertEqual(self.run_cmd("open-posts", "--date", "2026-11-10")[0], [])

    def test_short_verdict_needs_a_word_boundary(self):
        self.person_asked()
        for text in ("w1 y/n? who is this", "w1 n/a for now", "w1 yesterday", "w1 nope"):
            res, _ = self.parse([{"user": OWNER, "ts": "101.0", "text": text}])
            self.assertEqual(res["answers"], [], text)
        for text, verdict in (("w1 y.", "yes"), ("w1 n", "no"), ("w1 yes, thanks", "yes")):
            res, _ = self.parse([{"user": OWNER, "ts": "101.0", "text": text}])
            self.assertEqual(res["answers"][0]["verdict"], verdict, text)
        self.assertEqual(self.pending_ids(), [])

    def test_answer_ts_requires_id_in_post(self):
        self.person_asked()
        self.upsert([{"cat": "adr", "key": "other"}], "2026-11-09")
        res, code = self.run_cmd("answer", "w2", "yes", "--ts", "100.0", ok=False)
        self.assertEqual(code, 1)
        self.assertEqual(self.pending_ids(), [])

    def test_seed_rejects_answered_status(self):
        path = os.path.join(self.root, "seed.json")
        with open(path, "w") as f:
            json.dump([{"cat": "person", "key": "x", "sightings": ["2026-11-01"], "status": "answered"}], f)
        res, code = self.run_cmd("seed", path, ok=False)
        self.assertEqual(code, 1)
        self.assertEqual(self.pending_ids(), [])

    def test_ttl_waits_for_a_complete_slack_pass(self):
        self.upsert([{"cat": "person", "key": "p"}, {"cat": "adr", "key": "a"}], "2026-11-01")
        self.assertEqual(self.run_cmd("resolve", "--pass1", "incomplete", "--no-gh", "--date", "2026-12-20")[0], [])
        changes = self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-12-21")[0]
        self.assertEqual(sorted(c["key"] for c in changes), ["a", "p"])

    def test_state_dir_holds_only_ignored_names(self):
        self.upsert([{"cat": "adr", "key": "a"}], "2026-11-01")
        names = os.listdir(os.path.join(self.root, "state"))
        self.assertTrue(all(n.startswith("inbox-items.json") for n in names), names)

    def test_pending_closes_person_already_in_active(self):
        self.upsert([{"cat": "person", "key": "known-person"}], "2026-11-01")
        self.run_cmd("answer", "w1", "yes", "--date", "2026-11-02")
        self.assertEqual(self.pending_ids(), [])
        listed = self.run_cmd("list", "--all")[0]
        self.assertEqual(listed[0]["status"], "promoted")

    def test_answered_items_do_not_expire(self):
        self.upsert([{"cat": "conflict", "key": "c"}, {"cat": "ask", "key": "a"}], "2026-11-01")
        self.run_cmd("answer", "w1", "yes", "--date", "2026-11-02")
        self.run_cmd("answer", "w2", "yes", "--date", "2026-11-02")
        self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-12-30")
        self.assertEqual(sorted(self.pending_ids()), ["w1", "w2"])

    def write_cache(self, cache):
        path = os.path.join(self.root, "state", "inbox-items.json")
        with open(path) as f:
            data = json.load(f)
        data["pr_cache"] = cache
        with open(path, "w") as f:
            json.dump(data, f)

    def test_review_ask_stays_while_pr_open(self):
        self.upsert([{"cat": "ask", "key": "review", "refs": {"prs": ["org/repo#5"]}}], "2026-11-01")
        self.write_cache({"org/repo#5": {"state": "open"}})
        self.assertEqual(self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-11-30")[0], [])
        self.write_cache({"org/repo#5": {"state": "merged"}})
        changes = self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-12-01")[0]
        self.assertEqual(changes[0]["status"], "done")

    def test_gh_data_null_does_not_crash(self):
        bindir = os.path.join(self.root, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "gh")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho \'{"data": null, "errors": [{"message": "x"}]}\'\n')
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        self.env["PATH"] = bindir + os.pathsep + self.env["PATH"]
        self.upsert([{"cat": "adr", "key": "g", "refs": {"prs": ["org/repo#1"]}},
                     {"cat": "person", "key": "p"}], "2026-11-01")
        changes = self.run_cmd("resolve", "--pass1", "complete", "--date", "2026-11-20")[0]
        self.assertEqual([c["key"] for c in changes], ["p"])

    def test_bad_row_keeps_rest_of_batch(self):
        out = self.upsert([{"cat": "adr", "key": "good"}, {"cat": "adr", "key": "bad", "refs": {"prs": 5}},
                           "not an object", {"cat": "nope", "key": "x"}], "2026-11-01")
        self.assertEqual(out[0]["state"], "new")
        self.assertEqual(sum("error" in o for o in out), 3)
        self.assertEqual([i["key"] for i in self.run_cmd("list")[0]], ["good"])

    def test_unparsed_ref_keeps_adr_gated(self):
        out = self.upsert([{"cat": "adr", "key": "g", "question": "File?", "refs": {"prs": ["see the PR"]}}],
                          "2026-11-01")
        self.assertEqual(out[0]["unparsed_refs"], ["see the PR"])
        listed = self.run_cmd("list")[0][0]
        self.assertEqual((listed["question"], listed["refs"]), ("File?", {"pages": [], "prs": [], "unparsed": ["see the PR"]}))
        for d in ("2026-11-02", "2026-11-03"):
            self.upsert([{"cat": "adr", "key": "g"}], d)
        self.assertEqual(self.run_cmd("top", "--date", "2026-11-04")[0], [])
        self.assertEqual(self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-11-20")[0], [])

    def test_shared_pr_does_not_merge_items(self):
        self.upsert([{"cat": "ask", "key": "a", "refs": {"prs": ["org/repo#1"]}},
                     {"cat": "ask", "key": "b", "refs": {"prs": ["org/repo#1"]}}], "2026-11-01")
        self.assertEqual(len(self.run_cmd("list")[0]), 2)

    def test_later_snoozes_seven_days(self):
        self.person_asked()
        self.run_cmd("answer", "w1", "later", "--date", "2026-11-09")
        self.upsert([{"cat": "person", "key": "new-person"}], "2026-11-15")
        self.assertEqual(self.run_cmd("top", "--date", "2026-11-15")[0], [])
        self.assertEqual(len(self.run_cmd("top", "--date", "2026-11-16")[0]), 1)

    def test_conflict_ignores_frontmatter_bump_and_reopens(self):
        page = os.path.join(self.root, "wiki", "projects", "p.md")
        with open(page, "w") as f:
            f.write("---\nupdated: 2026-11-01\n---\n# P\nbody\n")
        self.upsert([{"cat": "conflict", "key": "c", "refs": {"pages": ["p"]}}], "2026-11-01")
        with open(page, "w") as f:
            f.write("---\nupdated: 2026-11-03\n---\n# P\nbody\n")
        self.assertEqual(self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-11-03")[0], [])
        with open(page, "w") as f:
            f.write("---\nupdated: 2026-11-04\n---\n# P\nnew body\n")
        self.assertEqual(self.run_cmd("resolve", "--pass1", "complete", "--no-gh", "--date", "2026-11-04")[0][0]["status"], "resolved")
        out = self.upsert([{"cat": "conflict", "key": "c"}], "2026-11-05")
        self.assertEqual(out[0]["state"], "reopened")
        render = self.run_cmd("render", "--date", "2026-11-05")[0]
        self.assertNotIn("Closed by rule", render)

    def test_owner_no_is_final(self):
        self.upsert([{"cat": "adr", "key": "k"}], "2026-11-01")
        self.run_cmd("answer", "w1", "no", "--date", "2026-11-02")
        self.assertEqual(self.upsert([{"cat": "adr", "key": "k"}], "2026-11-03")[0]["state"], "declined")

    def test_done_requires_pending(self):
        self.upsert([{"cat": "adr", "key": "k"}], "2026-11-01")
        res, code = self.run_cmd("done", "w1", ok=False)
        self.assertEqual(code, 1)
        res, code = self.run_cmd("done", "w9", ok=False)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
