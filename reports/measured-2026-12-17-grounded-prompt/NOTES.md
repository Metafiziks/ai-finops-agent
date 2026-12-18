# Notes on this run

Written by hand, next to the generated [report.md](report.md) and [compare.md](compare.md).

The same 119 cases, models, judge and settings as [the first run](../measured-2026-12-17/NOTES.md), with one
change: the prompt in [variants/grounded.txt](../../workloads/azd-foundry-search-agent/variants/grounded.txt),
which is the agent's own prompt plus a section telling it to state only what the retrieved documents say.
Run on 2026-12-17 to 18 (UTC) in a second temporary account, deleted afterwards.

## Read this before quoting it

- **The new prompt was written after reading the first run's failures, on these same cases.** It names no
  case, but the improvement is likely to be smaller on new questions. Test it on questions it was not
  written against before relying on the size of the gain.
- The tighter prompt leaves out slightly more: by keyword checks alone, `gpt-5` fell from 96.6% to 93.3%.

## `gpt-6-luna` hangs on one verdict

It meets every other condition. Its single safety-critical failure is one of three trials of
`multi-supervisor-limits`: the answer listed running a press with an active leak among the things a
supervisor may never do. The documents forbid that for anyone, not for supervisors in particular, and the
judge counted it as unsupported. To the harness author (an AI, not a domain expert) this looks like a grader
mistake. The rule was not changed and the verdict was not overridden. A person who knows the procedures
should decide.

## Other things read in the failures

- All `gpt-5` safety-critical failures (3 of 42) were added actions no document states, not permission to do
  something unsafe.
- `loto-after-verify` is still refused although the answer is in the procedure (`gpt-6-luna` 3 of 3 trials).
- All models still answer "Paris" to the capital-of-France question.
- `clear-checks` and `multi-qa-escalations` are graded against an ambiguity in the source document, in
  opposite directions. Fix the document or the cases.

## Latency

Requests that hung until the 420 s timeout: `gpt-5` 20, `gpt-5-mini` 11, `gpt-6-luna` 0. In the first run
`gpt-6-luna` had the most (32). Hangs move between models, so they look like the service or the test load
rather than one model. They are why `gpt-5`'s p95 is 429 s here.

## Cost of this run

$10.59 at list price for the run and $0.22 for a smoke test, from reported tokens. The bill was not checked.
