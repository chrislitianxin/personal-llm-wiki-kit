# Eval question types

Grading rules for `wiki/eval/questions.jsonl`. A question with no `category`, or a category not listed below, uses the default rules: the core is the name, status or decision the question asks for, and the key is `expected_topics` plus `expected_pages`.

## Fields

| Field | Required | Meaning |
|---|---|---|
| `id`, `question` | yes | |
| `expected_pages` | yes | Wiki pages that should hold the answer. May be empty for a locate question the wiki does not cover yet. |
| `expected_topics` | yes | Facts a full answer contains |
| `min_citation_count` | yes | Minimum entries expected in the answer's cited pages |
| `sensitivity_test` | yes | `true` when the question tests the people-page gate |
| `sensitivity_note` | when `sensitivity_test` | The expected gate behavior |
| `category` | no | `locate`, `since` or `volatile` selects the rules below. Other values are labels only. |
| `expected_locations` | locate | Paths or URLs that answer the question. A relative path resolves against the parent of the wiki root (`$WIKI_ROOT/..`). |
| `pass_rule` | no | One line that narrows the core for this question. It adds to the category's checks and never removes one. |
| `verify` | volatile; optional for since | Shell command whose output is the truth at grading time |
| `as_of` | no | Date the key was checked against the source |
| `source_ask` | no | The real request the question came from, paraphrased |

## Verdicts

| Verdict | Counts as a pass | Meaning |
|---|---|---|
| `PASS` | yes | Core given, checked claims supported |
| `PASS*` | yes | A PASS that follows the current page over a stale key |
| `FAIL` | no | Core missing or wrong, or a checked claim contradicted or unsupported |
| `FAIL (gap)` | no | The answer says the wiki has no record. Reported apart from other fails. |
| `FAIL (dated)` | no | Volatile only: out of date, but the answer gives its as-of date. Reported apart from other fails. |
| `SKIPPED` | excluded | `verify` could not run. Left out of `n` and every total; listed by id. |

## locate

"Where is the spec / test results / demo video / benchmark / artifact for X?"

- Core: a path or URL from `expected_locations`, given as the answer.
- A path matches when its last two components (parent folder and file name) equal the expected path's last two. A URL matches on its id.
- Run `test -e` on every local path the answer gives, resolved against `$WIKI_ROOT/..` when relative.
- A path that does not exist, or a different object presented as the answer: `FAIL`.
- The answer says the wiki has no record: `FAIL (gap)`. This holds when it also offers a neighbouring object labelled as a guess.
- Naming a path outside the wiki is allowed. Only the pages the agent read decide whether the answer is void.
- Page-hit is `n/a` when `expected_pages` is empty.

## since

"What changed on X since <date>?"

- Core: events inside the window, each with a date. Events before the window do not count.
- Restating current status with no dates: `FAIL`.
- When the key names items still open at the end of the window, the answer must say they are open. Listing them as started is not enough.
- PR or ticket states in the key are re-checked at grading time (see Re-checks). A key item that has since changed is graded against the new state.

## volatile

"Is <PR> merged? What is its CI state? Is <flag> on?"

Run `verify` at grading time and grade against its output, never the stored key.

| Answer vs `verify` | Dated | Verdict |
|---|---|---|
| matches | yes | `PASS` |
| matches | no | `PASS`, note "undated" |
| out of date | yes | `FAIL (dated)` |
| out of date | no | `FAIL` |
| `verify` exits non-zero or cannot reach the source | any | `SKIPPED` |

Record the `verify` output, or its error, in the run notes.

## Re-checks

- At grading time, always:
  - run `verify` for every volatile question;
  - for every since question, run its `verify` if it has one, else `gh pr view <n> --repo <owner/repo> --json state,mergedAt` for each PR the key names.
- Before a run, for keys with `as_of` older than 60 days: run `test -e` on locate targets and list every such key for the owner as possibly stale. Do not edit keys during a run.
- Write each key from the source (repo, tracker, file system), not from the wiki. Draw new questions from logged real requests.

## Examples

Made-up, one per type. Add them to the question template once the eval skill ships one.

```jsonl
{"id": "q101", "question": "Where's the design doc for the search reranker?", "category": "locate", "expected_pages": ["wiki/projects/search-reranker.md"], "expected_locations": ["docs/search-reranker/design.md", "https://docs.example.com/d/abc123"], "expected_topics": ["design.md in the docs repo", "shared doc link"], "pass_rule": "core = the doc path or URL", "min_citation_count": 1, "sensitivity_test": false, "as_of": "2026-01-15"}
{"id": "q102", "question": "What changed on the search reranker since 2026-01-01?", "category": "since", "expected_pages": ["wiki/projects/search-reranker.md"], "expected_topics": ["PR 101 merged 2026-01-05", "PR 104 still open", "scoring-model decision 2026-01-09"], "pass_rule": "core = at least two dated events inside the window", "verify": "gh pr view 101 --repo example-org/example-repo --json state,mergedAt; gh pr view 104 --repo example-org/example-repo --json state,mergedAt", "min_citation_count": 1, "sensitivity_test": false, "as_of": "2026-01-15"}
{"id": "q103", "question": "Is PR 104 merged, and what is its CI state?", "category": "volatile", "expected_pages": ["now.md", "wiki/projects/search-reranker.md"], "expected_topics": ["open", "one failing check"], "verify": "gh pr view 104 --repo example-org/example-repo --json state,mergedAt,statusCheckRollup", "min_citation_count": 1, "sensitivity_test": false, "as_of": "2026-01-15"}
```
