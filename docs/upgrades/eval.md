# Upgrade: refresh the eval question set

Verdict: GO on the question set and grading rules. The pre-change baseline on the new questions has not run yet; this doc is updated when it does.

## Idea

The held-out eval (`wiki/eval/questions.jsonl`) had not changed in five months. Two problems followed.

- Keys drift. In the last full run, 4 of 16 answers were graded against current pages because the seeded key was out of date, and 2 more keys pointed at an index page after richer per-person pages existed.
- The set did not test the most common real request. A 60-day scan of interactive sessions found that locating things (a spec, an artifact, a demo video, a benchmark, test results) is the top request shape. None of the 16 questions asked "where is X". None tested a fact that changes daily, though half of the stale-wiki cases in the scan (6 of 12) were PR or CI state.

## Method

1. Pulled real requests from the session scan: the locate asks a sibling upgrade extracted (53 candidate asks, 29 locate-shaped), plus asks matching "since", "merged", "status of" and "gate" that read wiki pages (15 sessions).
2. Picked 8 that map to a concrete, checkable target: 5 locate, 2 "what changed since <date>", 1 volatile (PR merge and CI state).
3. Wrote every key from the source of truth on the day (file system, the code host's PR API, the artifact list), not from the wiki.
4. Refreshed 7 drifted keys in the old set: 5 questions re-aimed at what is true now, 2 with added expected pages.
5. Measured static coverage: whether the exact target string appears anywhere in the wiki.

## Numbers

| Measure | Value |
|---|---|
| Questions in the old set | 16 |
| Old keys refreshed | 7 (5 re-aimed, 2 pages only) |
| New questions | 8 (5 locate, 2 since, 1 volatile) |
| Locate targets recorded in the wiki, exact string | 1 of 5 questions fully; 1 more has a secondary path only |
| Demo-video files mentioned anywhere in the wiki | 0 |
| Expected cost of a run | about 360K subagent tokens per question |
| Pre-change baseline on the 8 new questions | pending |

Prediction before any agent runs: locate 1/5. The wiki records where a project's benchmark directory is, but not where its spec doc, test-strategy files, recordings or design artifacts live.

## What was built

- `skills/wiki-eval/question-types.md`: grading rules for three new question types.
  - locate passes on the right path or URL, checked with `test -e`; "not recorded" is a counted gap, not a wrong answer.
  - since needs dated events inside the window.
  - volatile is graded against a `verify` command run at grading time; a dated-but-stale answer is PASS*.
- `skills/wiki-eval/questions.example.jsonl`: a template with made-up examples of each type. The real questions and keys stay in the private wiki.
- In the live install (not in this PR): the eval skill reads the new optional fields (`category`, `expected_locations`, `pass_rule`, `verify`, `as_of`) and takes `--file` to run a draft question file before the owner adopts it.

## Patches the live wiki needs

None to shared files. The draft question file sits beside the current one until the owner approves the swap. The baseline row goes in the eval score log, which the eval upgrade owns.

## Open questions

- A locate question whose target the wiki never recorded can only pass after a locator index exists. The baseline is meant to be the "before" for that change. If the locator index is built from exactly these targets, the "after" overfits. Index by type (all strategies, all recordings, all docs), then re-run.
- Volatile questions need network access at grading time. A run without it should mark them skipped, not pass them on the stored key.
- Keys older than 60 days should be re-checked before a run. Should the nightly flag them, or only the eval run?
