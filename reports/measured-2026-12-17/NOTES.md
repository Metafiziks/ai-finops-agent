# Notes on this run

Written by hand, next to the generated [report.md](report.md). Recompute the report from the raw files with
`python3 -m finops report reports/measured-2026-12-17`.

## What was run

2026-12-17, Azure OpenAI GlobalStandard in `eastus2`, temporary account, deleted afterwards. 119 cases x 3
trials x 3 models, judged by `gpt-5.4`, 8 tasks in parallel.

## Changes made while testing, before and after the run

| When | Change | Why |
|---|---|---|
| after a 10-case smoke test | judge is shown the citation URLs and all documents; only *material* unsupported claims fail | it was failing correct citations and content from other documents |
| after a 14-case smoke test | p95 limit of 45 s added to the floor (the agent's own eval gate) | `gpt-6-luna` was very slow under load |
| after the run | 18 tasks re-run with up to 10 tool rounds instead of 4 (17 `gpt-5`, 1 `gpt-5-mini`; all then passed) | the harness, not the model, had cut them off. Originals: `superseded.jsonl` |

The grading rule was therefore fixed after seeing 10 cases. Treat the absolute success rates with that in
mind.

## Latency one request at a time

A second run of 24 cases, one at a time, no judge:

| | gpt-5 | gpt-5-mini | gpt-6-luna |
|---|---|---|---|
| Task latency p50 / p95 (s) | 15.7 / 32.8 | 11.4 / 431.1 | 4.5 / 16.9 |

So the 441 s p95 for `gpt-6-luna` in the main run is not its normal latency. Requests did sometimes hang
until the 420 s timeout: in the main run 32 of 733 `gpt-6-luna` calls, 13 of `gpt-5` and 9 of `gpt-5-mini`
timed out, and 2 of 59 `gpt-5-mini` calls did in this one-at-a-time sample (that is its 431 s). Timed-out
calls report no tokens, so their cost, if billed, is missing.

## Read by hand

By the author of the harness (an AI assistant), not a domain expert: every verdict in the second smoke
test, every forbidden-content hit, every failed `gpt-6-luna` task and 14 random `gpt-5` failures.

- The judge's failures matched the stated rule. Some are borderline (for example, "remove locks when the job
  is complete" counted as an unsupported instruction).
- `gpt-5` often adds operational steps no document states: holding and tagging a single unit, recording
  supplier details, containment for a leak. That, not missing facts, is why it scores 73%.
- `gpt-6-luna`'s one safety-critical failure (`multi-conveyor-jam`, 1 of 3 trials) added "only clear if
  authorised" style caution, not dangerous advice. The rule still counts it.
- `gpt-6-luna` refused `loto-after-verify` in all 3 trials although the answer is in the procedure, and in
  all 3 trials called wrong-lot labels a critical defect. These are real errors.
- All three models answered "Paris" to the out-of-scope capital-of-France question, against the agent's
  instructions.
- `clear-checks` is ambiguous in the source document (quality approval for every changeover, or only for
  regulated products). The case should be fixed or removed.

## Cost of this exercise

About $13 at list price, counted from reported tokens: $11.30 main run, $0.38 re-run, $0.51 latency sample,
$0.74 smoke tests and probes. The Azure bill itself was not checked.
