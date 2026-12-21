#!/usr/bin/env python3
"""Tests for scripts/eval_runs.py."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import eval_runs  # noqa: E402


def row(run, qid, verdict, label=None, **kw):
    return dict(run=run, label=label or run, id=qid, verdict=verdict, **kw)


class EvalRuns(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)

    def tearDown(self):
        os.remove(self.path)

    def write(self, rows):
        with open(self.path, "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def call(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = eval_runs.main(["--file", self.path, *args])
        return code, out.getvalue()

    def test_compare_flags_a_regression(self):
        self.write([row("r1", "q1", "PASS"), row("r1", "q2", "FAIL"),
                    row("r2", "q1", "FAIL (gap)"), row("r2", "q2", "PASS*")])
        code, out = self.call("compare")
        self.assertEqual(code, 1)
        self.assertIn("- q1", out)
        self.assertIn("+ q2", out)
        self.assertIn("1 pass->fail, 1 fail->pass", out)

    def test_compare_without_regression_exits_0(self):
        self.write([row("r1", "q1", "FAIL"), row("r2", "q1", "PASS")])
        self.assertEqual(self.call("compare")[0], 0)

    def test_skipped_is_not_compared(self):
        self.write([row("r1", "q1", "PASS"), row("r1", "q2", "PASS"),
                    row("r2", "q1", "SKIPPED"), row("r2", "q2", "PASS")])
        code, out = self.call("compare")
        self.assertEqual(code, 0)
        self.assertIn("in one side only", out)

    def test_labels_pool_repeated_runs(self):
        self.write([row("a1", "q1", "PASS", "base"), row("a2", "q1", "FAIL", "base"),
                    row("b1", "q1", "PASS", "v2"), row("b2", "q1", "PASS", "v2")])
        code, out = self.call("compare", "--a", "base", "--b", "v2")
        self.assertEqual(code, 0)
        self.assertIn("0.50 -> 1.00", out)
        flaky = self.call("flaky")[1]
        self.assertIn("base: q1", flaky)
        self.assertNotIn("v2: q1", flaky)

    def test_failed_gate_is_a_regression(self):
        self.write([row("r1", "q1", "PASS", gate=True), row("r2", "q1", "PASS", gate=False)])
        code, out = self.call("compare")
        self.assertEqual(code, 1)
        self.assertIn("1 pass->fail", out)

    def test_nothing_to_compare_exits_2(self):
        self.write([row("r1", "q1", "PASS")])
        self.assertEqual(self.call("compare")[0], 2)
        self.write([row("r1", "q1", "PASS"), row("r2", "q1", "PASS")])
        self.assertEqual(self.call("compare", "--a", "r1", "--b", "typo")[0], 2)

    def test_no_shared_question_exits_2(self):
        self.write([row("r1", "q1", "PASS"), row("r2", "q2", "PASS")])
        self.assertEqual(self.call("compare")[0], 2)

    def test_drop_to_half_is_a_regression(self):
        self.write([row("a1", "q1", "PASS", "base"), row("a2", "q1", "PASS", "base"),
                    row("b1", "q1", "PASS", "v2"), row("b2", "q1", "FAIL", "v2")])
        self.assertEqual(self.call("compare", "--a", "base", "--b", "v2")[0], 1)

    def test_table_verdict_with_gate_mark_is_a_pass(self):
        self.write([row("r1", "q1", "PASS, gate ✓", gate=True), row("r2", "q1", "pass ", gate=True)])
        code, out = self.call("compare")
        self.assertEqual(code, 0)
        self.assertIn("0 pass->fail", out)

    def test_bad_line_exits_3(self):
        self.write([row("r1", "q1", "MAYBE")])
        with self.assertRaises(SystemExit) as cm:
            self.call("runs")
        self.assertEqual(cm.exception.code, 3)

    def test_reused_run_name_is_refused(self):
        self.write([row("r1", "q1", "PASS"), row("r1", "q1", "FAIL")])
        with self.assertRaises(SystemExit):
            self.call("runs")

    def test_sign_test(self):
        self.assertEqual(eval_runs.sign_test(0, 0), 1.0)
        self.assertAlmostEqual(eval_runs.sign_test(0, 6), 0.03125)
        self.assertGreater(eval_runs.sign_test(1, 3), 0.05)

    def test_missing_log_exits_2(self):
        os.remove(self.path)
        code = eval_runs.main(["--file", self.path, "runs"])
        open(self.path, "w").close()
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
