#!/usr/bin/env python3
"""Tests for bench/run.py's regression check."""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# evals/run.py is also a module named "run"; load bench/run.py under its own name.
_spec = importlib.util.spec_from_file_location("bench_run", os.path.join(ROOT, "bench", "run.py"))
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)


class BenchRun(unittest.TestCase):
    def score(self, baseline):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            json.dump(baseline, fh)
        old_base, old_argv = bench.BASELINE, sys.argv
        bench.BASELINE, sys.argv = path, ["run.py", "locate"]
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                code = bench.main()
            return code, out.getvalue()
        finally:
            bench.BASELINE, sys.argv = old_base, old_argv
            os.remove(path)

    def test_score_below_baseline_exits_1(self):
        code, out = self.score({"locate": {"dev": 1.5, "holdout": 0.0}})
        self.assertEqual(code, 1)
        self.assertIn("REGRESSION locate/dev", out)

    def test_score_at_baseline_exits_0(self):
        self.assertEqual(self.score({"locate": {"dev": 0.0, "holdout": 0.0}})[0], 0)


if __name__ == "__main__":
    unittest.main()
