# Upgrade: inbox items with stable ids, auto-close rules and a debrief hook

Verdict: **go**. The inbox did not pile items up as expected. It forgot them. Most items appear in one or two nightly runs and then disappear with no decision. The exceptions are candidate people who recur for weeks and are never decided, and review asks that stay listed after their PR has closed. Stable ids and a few mechanical rules fix both. A morning message gives the recurring items a place to be answered in one word.

## Idea

The nightly overwrites `inbox.md` every run. The `wiki-inbox` triage skill was not run once in the 60 days reviewed. Candidate people, ADR candidates, conflicts and open asks were restated in "Carried:" lines or dropped. The owner does read a daily morning-debrief message. The idea: track each item with an id and an age, close low-risk items by rule, and put the few decisions that need a human into that morning message.

## Backtest method

- Recovered 49 versions of `inbox.md` over four months from the nightly's own session transcripts (each run's write of the file), replaying same-session edits.
- People: the dated run bullets in the allowlist's Candidates section, merged with the candidate lines in the snapshots.
- ADR candidates and conflicts: the "Needs review" sections of 35 snapshots, 398 mentions. Open asks: the "Open asks" lists of 30 snapshots, 217 bullets. A model pass grouped mentions into unique items. Outcomes were matched against the decision pages filed later.
- PR state: one GitHub GraphQL lookup for the 300 PR refs named in asks and ADR gates (289 resolved).

## Numbers

| Category | Unique items | Outcome | Runs listed, median |
|---|---|---|---|
| Candidate person | 135 | 0 promoted in the 6 months since the last manual triage | 1 (33 people seen in 5+ runs, median 47 days on the list) |
| ADR candidate | 174 | 19 filed (median 3 days after first seen), 144 dropped, 11 open | 1 (p90 span 5 days) |
| Conflict | 40 | 5 resolved, 33 dropped, 2 open | 1 (p90 span 6 days) |
| Open ask | 412, 272 of them PR reviews | 60 done, 332 dropped, 20 open | 1 (p90 span 3 days) |

Median age of open items on the last day: people 45 days, ADR candidates 1 day, conflicts 1.5 days.

## Rules: what each would have done

| Rule | What happened | What the rule does on the same history |
|---|---|---|
| Expire a candidate person after 14 days with no sighting | All 135 stayed in the allowlist's Candidates section (about 490 lines) | 141 expiries; 29% were sighted again later and reopen under the same id with their count. 7 days: 40% return. 21 days: 23% return. |
| Ask about a person seen in 5+ runs over 7+ days | 0 decisions | 33 qualify; 18–21 on any recent day. At 2 per message the backlog clears in about 10 working days. |
| Never auto-promote a person | — | Kept. "Yes" queues a promotion for the nightly; "no" hides the handle for 60 days. |
| File an ADR candidate when its gate PRs merge | 11 named a PR; 7 of those merged; 0 of the 7 were filed | 7 ready-to-file prompts |
| Expire an ADR candidate after 14 days unseen | 144 dropped, mostly after one run | Same end state, now recorded with a reason. Candidates seen in 3+ runs (42) become questions first. |
| Close a conflict when the body of a page it names changes; expire after 7 days | 5 resolved, 33 dropped | Not backtested: no page history existed. The 7-day expiry matches the p90 of 6 days. A frontmatter-only edit does not count. A later sighting reopens the conflict. |
| Close a review ask when its PRs merge or close | 245 of 263 PRs named in asks are closed. 72 asks stayed listed after the PR closed (22 for 3+ days). 82 left the inbox while the PR was still open (median 2 days early). | Closes all 245 on the next run after the PR closes. An ask whose PR is still open stays listed for up to 60 days. |

Caveats: sighting dates come from the nightly's own lists, which mix fresh sightings with carried names, so expiry counts are an upper bound. Grouping free text into items is model judgment; about 8 merges were flagged uncertain. Reply-type asks (125) have no mechanical close signal and rely on the TTL.

## What was built

- `scripts/inbox_items.py`: stable ids (`w1`, `w2`, ...), sightings and ages in `$WIKI_ROOT/state/inbox-items.json`, the rules above, and the debrief selection (at most 3 questions, at most 2 per category, not repeated within 3 days, "later" snoozes 7 days). TTL rules apply to open items only, and only when the run's Slack pass completed (`resolve --pass1 complete`), so a Slack outage does not expire everything; an answered item waits for `done`. `seed` accepts only `open` and `expired` rows. `pending` closes a person already in Active and an ADR whose decision file exists, so an interrupted run does not apply an answer twice. Commands: `upsert`, `resolve`, `render`, `top`, `asked`, `last-asked`, `answer`, `parse-replies`, `pending`, `done`, `list`, `seed`. PR refs are `owner/repo#123`; short aliases work through `$WIKI_ROOT/state/inbox-config.json` (`{"repos": {"api": "my-org/api-service"}}`). A GitHub pull URL also parses; a ref that does not parse is reported as `unparsed_refs` and keeps the item gated. PR lookups are one `gh api graphql` call per repo; a failed or null response changes nothing. One bad row in an `upsert` batch is reported and the rest are saved. Errors exit 1 with a JSON message.
- `scripts/test_inbox_items.py`: 20 tests, including no promotion without a reply from the owner, `y/n?` and `n/a` not counting as answers, a later "no" retracting an unapplied "yes", no expiry on a run without a complete Slack pass, and a `gh` response of `data: null`.
- `scheduled-tasks/wiki-nightly/SKILL.md`: the nightly upserts this run's fresh sightings, runs `resolve`, applies `pending` answers, and pastes `render` into "Needs review" instead of "Carried:" lists. A script failure falls back to the old format.

Add `state/inbox-items.json*` to the wiki's `.gitignore` (INSTALL.md and the bootstrap scaffold do this). The state file holds candidate names.

## Optional integration: morning debrief

The kit has no morning-debrief skill. If you run one that posts to your own Slack DM, add a step to it:

1. `inbox_items.py open-posts` lists every recent post that still has open answers. Read each thread and send every message, with its `user` and `ts`, to `parse-replies` in one call, passing `owner` and, per post, its ts as `post_ts` and the `ids` that `open-posts` printed. `owner` and `post_ts` are required. It counts only messages from the owner posted after the post, in the form `w12 yes`, `w12 no` or `w12 later`, with the verdict followed by a space, `.`, `,`, `!` or the end of the message (`w12 y/n?` and `w12 n/a` do not count). Per id the latest reply wins. Run `answer <id> <verdict> --ts <post_ts>` for each entry in `answers`, in order; `answer` rejects an id that was not in that post. A later "no" or "later" replaces a "yes" the nightly has not applied yet. Nothing else in a reply is acted on.
2. `inbox_items.py top --n 3` returns up to 3 questions. Append them to the message:

   ```
   *Wiki: 2 decisions* (reply in thread: `<id> yes`, `<id> no` or `<id> later`)
   • `w12` Add `some-handle` to the people allowlist? Seen in 24 nightly runs since 09-14.
   • `w31` File as a decision: <one-line decision>?
   ```

   Keep the header's placeholders. A post that writes a real id next to yes, no or later reads as an answer if the owner's account sends the post.

3. After the send, `inbox_items.py asked --channel <channel> --ts <ts> --ids <id>,<id>`.

The nightly runs the same answer-collection step, so a reply given in the morning is applied that night. Answers are idempotent.

## Open questions

- A "yes" reply in the debrief thread lets the nightly add a person to the allowlist, next to `/wiki-inbox` triage. It is still a per-person human decision. Check it fits your sensitivity rules before you enable the debrief hook-in.
- The conflict rule is backed by unit tests only; the wiki had no page history to backtest it against.
- The Candidates section of the allowlist still grows by one entry per new or reopened candidate and is not pruned. Pruning edits a sensitive file and stays a manual step.
- `wiki-inbox` still reads `inbox.md` only. It could read the item list from the script instead.
