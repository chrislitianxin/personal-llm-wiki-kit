#!/usr/bin/env python3
"""False-stale regression test for scripts/check_volatile.py.

Every line in sentences-*.txt is a sentence that is TRUE for the live PR
state written after it. The checker must not report any of them stale.

  python3 tests/volatile/run.py          # exit 0 = no false stale

Line formats (both are read):
  <sentence> ||| ("web#6200", OPEN_OK), ("api#120", MERGED)
  <sentence> || {"api-service#12": live(ci="FAILURE"), "*": live()}
Lines starting with // are comments.
"""
import glob, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["VOLATILE_CONFIG"] = os.path.join(HERE, "config.json")
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import check_volatile as cv  # noqa: E402


def live(state="OPEN", draft=False, rd="REVIEW_REQUIRED", mg="MERGEABLE", ci="SUCCESS"):
    return {"state": state, "isDraft": draft, "mergedAt": "2026-11-25", "closedAt": None,
            "reviewDecision": rd, "mergeable": mg, "ci": ci, "pass2": state == "OPEN"}


OPEN_OK = live()
OPEN_APPR = live(rd="APPROVED")
DRAFT = live(draft=True)
MERGED = live(state="MERGED")
NAMES = {"live": live, "OPEN_OK": OPEN_OK, "OPEN_APPR": OPEN_APPR, "DRAFT": DRAFT,
         "MERGED": MERGED, "None": None, "dict": dict}


def parse(line):
    if " ||| " in line:
        sent, spec = line.split(" ||| ", 1)
        return sent, dict(eval("[" + spec + "]", {"__builtins__": {}}, NAMES)) if spec.strip() else {}
    sent, spec = line.split(" || ", 1)
    return sent, eval(spec, {"__builtins__": {}}, NAMES)


def main():
    failures = total = 0
    for path in sorted(glob.glob(os.path.join(HERE, "sentences-*.txt"))):
        for line in open(path, encoding="utf-8"):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("//"):
                continue
            sent, lv = parse(line)
            total += 1
            for c in cv.extract("p.md", sent + "\n", "2026-11-26"):
                key = f"{c['repo']}#{c['number']}"
                if key not in lv and "*" not in lv:
                    continue
                bad, _ = cv.verdict(c["claims"], lv.get(key, lv.get("*")), c["inferred_repo"])
                if bad:
                    failures += 1
                    print(f"FALSE STALE  {os.path.basename(path)}: {sent}  ->  {key} {c['claims']} {bad}")
    print(f"{failures} false stale in {total} sentences")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
