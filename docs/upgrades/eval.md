# Upgrade: refresh the eval question set

Verdict: GO. The owner adopted the refreshed set. The baseline on the 8 new questions passed 3 of 8: locate 1/5, since 1/2, volatile 1/1.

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
| Baseline on the 8 new questions | 3/8 pass: locate 1/5, since 1/2, volatile 1/1 |
| Locate fails that were honest gaps | 4 of 4 (0 wrong paths) |
| Seeded-page recall on the 8 | 9/10 |
| Subagent tokens per answer, median | 122K (previous full run: 356K) |

Prediction before any agent runs: locate 1/5. It held. The wiki records where a project's benchmark directory is, but not where its spec doc, test-strategy files, recordings or design artifacts live.

## Baseline findings

- Every locate fail said the wiki had no record. Two offered a neighbouring document and labelled it a guess. None invented a path.
- The wiki records where things were posted (a chat thread, a wiki page title) more often than where they are stored (a file path, a doc URL).
- The "since" question that failed had every event with dates but did not say which PRs were still open. The grading rule now asks for open items explicitly when the key names them.
- The volatile question passed because the nightly had refreshed PR and CI state that morning, and the answer dated its claim.
- The run barred the generated locator page so it measures the wiki before that change. The after run uses the same questions without the bar.

## What was built

- `skills/wiki-eval/question-types.md`: fields, verdicts and grading rules for three new question types, with one made-up example of each. The real questions and keys stay in the private wiki.
  - locate passes on the right path or URL, checked with `test -e`. "Not recorded" is `FAIL (gap)`, reported apart from wrong answers, also when the answer offers a labelled guess.
  - since needs dated events inside the window and must say which named items are still open.
  - volatile is graded against a `verify` command run at grading time. Out of date but dated is `FAIL (dated)`; a `verify` that cannot run is `SKIPPED`.
- In the live install (not in this PR): the eval skill applies these rules and takes `--file` to run a draft question file before the owner adopts it. The kit's eval skill does not read `question-types.md` yet. That needs one line in `skills/wiki-eval/SKILL.md` once the eval-skill port merges.

## Patches the live wiki needs

None to shared files. The draft question file sits beside the current one until the owner approves the swap. The baseline row goes in the eval score log, which the eval upgrade owns.

## Open questions

- A locate question whose target the wiki never recorded can only pass after a locator index exists. The baseline is meant to be the "before" for that change. If the locator index is built from exactly these targets, the "after" overfits. Index by type (all strategies, all recordings, all docs), then re-run.
- Keys older than 60 days should be re-checked before a run. Should the nightly flag them, or only the eval run?
