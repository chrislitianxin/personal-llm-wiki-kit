# Upgrade: nightly cost and housekeeping

Verdict: **go** on three low-risk changes (collector output caps, a dedup state file, a 30-day log archive). Together they cut about 2% of nightly cost. The two larger levers (keep the machine awake overnight, a lean collector agent) need the owner's decision.

## Idea

Cut the nightly's token cost and wall-clock time, and fix housekeeping. Five candidate changes were proposed:

1. Move the `Processed …` id lines (Slack thread timestamps, PR ids, Drive note ids) out of `log.md` into `state/processed.json`.
2. Archive old log entries (proposed at 30 days, shipped at 90 to match the dedup window).
3. Split `index.md`.
4. Fix or drop a local semantic-search MCP server that failed to connect most nights.
5. Cap collector output.

## Method

Source: the Claude Code transcripts of 44 nightly runs over 60 days, plus each run's `subagents/` transcripts (the nightly fans out to four read-only collectors: chat channels, DMs and announcements, PRs, meeting notes and calendar). Per-run averages use 20 normal runs from the last month.

- Usage is counted once per API message id. Counting per content block, and matching any prompt that mentions the nightly, overstated the 60-day total about 5×.
- Tool-result cost is estimated as chars / 3.6 tokens, times the number of later calls that carry it.
- `eq` = input-equivalent tokens: in + 0.1 × cache_read + 1.25 × cache_write + 5 × output. The weights are list-price ratios, not a bill.

## Numbers

44 runs: 570M tokens (526M cache read, 40M cache write, 3.84M output).

A normal run: 14.8M tokens, 3.13M eq, 12–15 minutes.

| line | eq / run | share |
|---|---|---|
| collector cache writes | 857k | 27% |
| collector cache reads | 757k | 24% |
| main cache reads | 623k | 20% |
| collector output | 401k | 13% |
| main cache writes | 282k | 9% |
| main output | 212k | 7% |

What dominates:

- Fixed context per call: 54% of tokens. The main session starts at 89k tokens, each collector at 69k. About 30k of each collector's start is the skill listing, deferred-tool names, agent listing and MCP instructions, none of which a collector uses.
- Chat payloads inside the collectors: ~167k tokens added per run, ~1.45M cache reads. ~205 channel reads per run. One busy ops channel returns ~40k chars every night and is read in full before filtering.
- Collector reports read twice: the hand-back reply (~7.8k tokens) repeats the findings file (~6.2k tokens) the main session reads anyway.
- Reads of `log.md`, `index.md`, `CLAUDE.md`: ~12k tokens added per run, about 5% of tokens. The nightly never loads the whole log. It greps the last 40 entry headers, which had grown to ~1,000 chars each.

Why runs finished hours late: 3 of 44 runs took 1.9–6.5 hours. All three logged "computer went to sleep mid-response". In the latest one the laptop ran on battery at 5–7% all night. The task fired in a 45-second maintenance wake 2 h 10 m after its slot and then advanced only in short wake windows until the charger was connected. Each wake expired the prompt cache, so that run cost 2.2× a normal one. Tokens did not cause the delay.

## Savings by candidate

| # | change | eq saved / run | risk | verdict |
|---|---|---|---|---|
| 5 | collector caps (80-word reply, 16 KB findings file) | ~45k (1.5%) | low | go |
| 1 | state file (+ 250-char header cap) | ~3k now, ~18k once headers turn over | low | go |
| 2 | log archive | ~0 for the nightly; log 517 KB → 204 KB at 90 days | low after #1 | go |
| 3 | split `index.md` | ≤ 5k | medium | no-go for cost |
| 4 | fix search MCP | 0 | none | fix for search, not cost |

Larger levers, owner's call:

| lever | saving | risk |
|---|---|---|
| keep the machine on power overnight (optionally a scheduled wake) | removes the 2.2× runs and multi-hour delays | none |
| lean collector agent with a read-only tool allowlist | ~370k eq per run (12%) | medium: MCP connector ids changed twice in two months, so the nightly must check prefixes and fall back to general-purpose |
| collectors on a smaller model | collectors are 64% of eq | distillation quality, unmeasured |

Search MCP diagnosis: the server's launcher is `#!/usr/bin/env node`, so it runs on whichever Node is first on PATH. A version manager's Node 22 put first in the shell PATH could not load a native module built for Node 26, and a minimal PATH had no `node` at all. Setting `env.PATH` in the MCP server config to put the Node it was built with first fixes the handshake. No run ever called the server, so dropping it would not change cost either.

## What was built

- `scripts/processed_state.py`: `migrate` (log → state file), `seen` (writes seen-id files for a window), `add` (records a run's ids, rejects malformed ids), `check-log`, `strip-log`, `export-lines` (prints old-format lines, for rollback). Idempotent: a run that changes no id leaves the file untouched. Atomic writes. The Drive kinds fill only when PASS 2b (Drive notes) is on.
  - `migrate` rebuilds the state from the log on every run, so an id removed from the log (a reverted entry, a hand correction) leaves the seen sets. After `add` or `strip-log` the state holds ids the log does not, the file is flagged `records_outside_log`, and a rebuild refuses; `--add-only` only adds.
  - `headers --days 90` prints the nightly entry headers oldest first, from log.md and log-archive/ when it exists, so the nightly needs no shell glob.
  - Tests: `python3 -m unittest discover -s tests`.
  - Field parsing: the leading id of each comma field; commas inside parentheses do not split; a bare `#N` after `repo#M` in the same line takes that repo; a field with no leading id contributes id-shaped tokens found inside it.
  - `check-log` and `strip-log` refuse when any field is neither `none` nor parseable. After reviewing the printed fields, pass `--allow-unparsed <exact count>`. A new malformed field changes the count and blocks again.
  - The nightly mark on an id is permanent: a later non-nightly record moves its date forward but keeps it in `seen --nightly-only`.
  - `strip-log` removes only the four line types `migrate` reads.
- `scripts/archive_log.py`: moves entries older than 90 days (the dedup window, so the log fallback still works) to `log-archive/<first>_to_<last>.md`, rewrites the pointer line, refuses while any id in those entries is missing from the state file. Entries are matched on full text, so a different entry with a repeated header is still archived. A re-run moves nothing.
- `scripts/run_tokens.py`: prints one `Run tokens:` line for the newest nightly transcript, collectors included.
- `scripts/lint.py`: finds the wiki root from the cwd or from the script's own location, and exits 2 with a message when pointed at a non-wiki directory. It used to fail unless run from the wiki root.
- `scheduled-tasks/wiki-nightly/SKILL.md`: seen sets from the state file with the log parse as fallback, header cap, token line, collector output caps.

Tested on a copy of a live wiki: `migrate` reproduced the seen sets a real run had built (exact match apart from that run's own ids); `strip-log` + `archive_log.py` kept all 505 entry headers; second runs of every command changed nothing.

## Rollout

The kit ships Phase A only.

- Phase A (in this kit): the nightly rebuilds the state file from the log and dedups against it. The log still carries the ids and stays the record. Rollback: revert the nightly prompt; delete `state/`.
- Phase B (later cutover, not in the kit nightly): the run records ids with `processed_state.py add` and writes a one-line count instead of id lists; then `strip-log --allow-unparsed N` and `archive_log.py` shrink the log. After Phase B the state file is the only record, which is the failure mode an earlier state file hit (see ARCHITECTURE.md). Run Phase A for at least 3 clean nights first, keep `state/processed.json` under version control, and back up the log before stripping. Rollback: restore the pre-strip backup, or `export-lines --since <date>` to rebuild old-format lines.

## Open questions

- Does a narrow `tools:` allowlist on a custom subagent drop the skill and deferred-tool listings in a scheduled-task run? Measured yes in an interactive session; not yet in a nightly.
- Whether the collectors can move to a smaller model without losing distillation quality.
- Whether a chat collector can filter high-volume announcement channels server-side (search by keyword) instead of reading them in full.
