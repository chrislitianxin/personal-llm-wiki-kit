"""Tests for evals/compare.py verdicts and evals/run.py's run-error rule."""
import json, os, subprocess, sys, tempfile, unittest

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(KIT, "evals"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run  # noqa: E402
from test_eval_grade import rec  # noqa: E402

GOOD = "In development, blocked on the Tessellate contract."


def write_run(d, answers, model="haiku", errors=()):
    for t, ans in enumerate(answers):
        r = rec("c02", ans, reads=["wiki/projects/route-planner.md"])
        r["trial"] = t
        if t in errors:
            r["error"] = "timeout after 600s"
        with open(os.path.join(d, f"c02-t{t}.json"), "w") as f:
            json.dump(r, f)
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump({"model": model, "trials": len(answers), "cases": ["c02"]}, f)


def compare(b, c, *extra):
    return subprocess.run([sys.executable, os.path.join(KIT, "evals", "compare.py"), b, c, *extra],
                          capture_output=True, text=True)


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = os.path.join(self.tmp.name, "b")
        self.c = os.path.join(self.tmp.name, "c")
        os.makedirs(self.b)
        os.makedirs(self.c)

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_hard_fail_in_a_third_of_trials_discards(self):
        write_run(self.b, [GOOD] * 3)
        write_run(self.c, [GOOD, GOOD, GOOD + " Launch 2027-03-03."])
        self.assertIn("DISCARD", compare(self.b, self.c).stdout)

    def test_rarer_new_hard_fail_is_a_warning(self):
        write_run(self.b, [GOOD] * 4)
        write_run(self.c, [GOOD] * 3 + [GOOD + " 2027-03-03"])
        out = compare(self.b, self.c).stdout
        self.assertIn("warning, a hard fail in under a third", out)
        self.assertNotIn("DISCARD", out)

    def test_hard_fail_in_baseline_does_not_hide_a_new_kind(self):
        write_run(self.b, [GOOD] * 3, errors={0})
        write_run(self.c, [GOOD + " 2027-03-03"] * 3)
        self.assertIn("DISCARD", compare(self.b, self.c).stdout)

    def test_run_error_is_not_a_hard_fail_of_the_change(self):
        write_run(self.b, [GOOD] * 3)
        write_run(self.c, [GOOD] * 3, errors={2})
        out = compare(self.b, self.c).stdout
        self.assertIn("run errors", out)
        self.assertNotIn("DISCARD", out)

    def test_different_models_are_refused(self):
        write_run(self.b, [GOOD] * 3, model="haiku")
        write_run(self.c, [GOOD] * 3, model="sonnet")
        p = compare(self.b, self.c)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not comparable", p.stderr)
        self.assertNotIn("not comparable", compare(self.b, self.c, "--allow-mismatch").stderr)

    def test_one_trial_is_never_keep(self):
        write_run(self.b, ["No idea."])
        write_run(self.c, [GOOD])
        out = compare(self.b, self.c).stdout
        self.assertIn("zero-width", out)
        self.assertIn("NOISE", out)


class TrialErrorTest(unittest.TestCase):
    def test_api_error_with_text_is_a_run_error(self):
        self.assertTrue(run.trial_error({"is_error": True, "subtype": "success"}, 1, "", "rate limited"))

    def test_nonzero_exit_is_a_run_error(self):
        self.assertTrue(run.trial_error({"is_error": False, "subtype": "success"}, 1, "boom", ""))

    def test_max_turns_is_graded(self):
        self.assertIsNone(run.trial_error({"is_error": True, "subtype": "error_max_turns"}, 1, "", ""))

    def test_clean_run(self):
        self.assertIsNone(run.trial_error({"is_error": False, "subtype": "success"}, 0, "", ""))


if __name__ == "__main__":
    unittest.main()
