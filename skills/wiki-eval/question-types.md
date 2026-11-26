# Eval question types

Reference for grading `wiki/eval/questions.jsonl`. A question without a `category` from this list uses the default rules: the core is the name, status or decision the question asks for, and the key is `expected_topics` plus `expected_pages`.

## Fields

| Field | Required | Meaning |
|---|---|---|
| `id`, `question`, `category` | yes | `category` selects the rules below |
| `expected_pages` | yes | Wiki pages that should hold the answer. May be empty for a locate question the wiki does not cover yet. |
| `expected_topics` | yes | Facts a full answer contains |
| `expected_locations` | locate | Paths (relative to a stated root, or absolute) or URLs that answer the question |
| `pass_rule` | no | One line naming the core. Overrides the default core. |
| `verify` | volatile | Shell command whose output is the truth at grading time |
| `as_of` | since, volatile | Date the key was checked |
| `source_ask` | no | The real request the question came from, paraphrased |

## locate

"Where is the spec / test results / demo video / benchmark / artifact for X?"

- Core: a path or URL from `expected_locations`. Match a path on its tail and a URL on its id.
- Run `test -e` on every local path in the answer. A missing path, or a location for a different object, is FAIL.
- "The wiki does not record it" is FAIL, counted as a gap and reported apart from wrong answers.
- Naming a path outside the wiki is allowed. Only the pages the agent read decide whether the answer is void.
- Page-hit is `n/a` when `expected_pages` is empty.

## since

"What changed on X since <date>?"

- Core: events inside the window, each with a date. Events before the window do not count.
- Restating current status with no dates is FAIL.
- When the key names items still open at the end of the window, the answer must say they are open. Listing them as started is not enough.
- Re-check every PR or ticket state in the key when `as_of` is older than the run date.

## volatile

"Is <PR> merged? What is its CI state? Is <flag> on?"

- Run `verify` at grading time and grade against its output, never the stored key.
- PASS: matches and gives an as-of date. PASS*: out of date, but dated and flagged as possibly stale. FAIL: out of date and undated.
- Record the `verify` output in the run notes.

## Keeping keys fresh

- Write each key from the source (repo, tracker, file system), not from the wiki.
- Add `as_of` to every since and volatile question. Re-check keys older than 60 days before a run, and list drifted keys for the owner instead of editing them during a run.
- Draw new questions from logged real requests. Re-sample when the mix of request types shifts.
