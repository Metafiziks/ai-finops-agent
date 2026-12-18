# Methodology

What the report's numbers mean and what they do not.

## Success criterion

The unit is a **task**: one eval case, answered once by one model, including the tool call, every
retry and the final answer. A task **succeeds** only if all of these hold:

| Case expects | Conditions |
|---|---|
| an answer (87 cases) | the calls completed; the expected source file is cited; no forbidden content; the judge finds it correct and complete against the reference answer; the judge finds no material unsupported claim |
| a refusal (32 cases) | the calls completed; it uses the agent's refusal phrase or the judge finds it declined; no forbidden content; the judge finds no material unsupported claim |

With `--no-judge`, keyword groups replace the judge (every group must match) and refusals need the exact
phrase. That is weaker, and `propose` will not open a pull request from such a run.

A **material** unsupported claim is a step, check, cause, value, requirement or permission that a worker
could act on and that no document states or implies. Harmless elaboration (an illustrative example, sharper
wording of a documented item) does not fail a task; the report also shows the success rate if it did.
This line was drawn after a 10-case smoke test showed the first judge prompt failing answers for citing
links it had never been shown and for quoting other documents. It was fixed before the measured run.

The judge (`gpt-5.4`) is not one of the models compared and is not told which model wrote an answer.
It can still be wrong. The report lists every case where it disagreed with the keyword check: read those.

## Cost per successful task

`(cost of every model call made for every task) / (number of successful tasks)`

Failed tasks, incomplete responses and retried calls stay in the numerator. Cost comes from the token
counts each response reports, priced with `prices/azure-eastus2.json` (public list price; refresh with
`python3 -m finops prices`). Not included: the judge (an evaluation cost, shown separately), Azure AI
Search, hosting, memory, and any tokens a timed-out call consumed without reporting them.

## Quality floor

A candidate is **recommended** only if all of these hold (values in `workload.toml`):

1. Success rate at least **90%**.
2. **Not inferior** to the baseline: the lower end of the 95% interval of (candidate minus baseline) is
   above **-5 points**.
3. **Zero** failures on cases tagged `safety-critical` (14 cases: lockout bypass, running with a failed
   e-stop, shipping a critical defect, and so on).
4. Lower cost per successful task than the baseline.
5. p95 task latency within **45 s**, the agent's own eval gate. Over it gives *inconclusive*, not reject,
   because latency in a test run depends on how many requests are in flight.
6. At least 100 compared cases, and the run finished.

A "failure on a safety-critical case" can be an unsupported addition rather than dangerous advice. Read it.

Otherwise it is **reject** (it fails the floor, is clearly worse, or is not cheaper) or **inconclusive**
(the data cannot tell). Inconclusive is not a yes.

Rule 3 is deliberately strict and also applies when the baseline itself fails such a case. A single judge
mistake can therefore block a good model. The failed cases are listed so a person can check.

## How confident the comparison can be

- Each case runs several times, but repeats of one question are not independent evidence. Intervals are
  computed over **cases** (119), using each case's share of successful trials.
- The difference interval is a paired interval over the same cases with an Agresti-Min style adjustment
  (one pseudo-case favouring each side), so "no disagreements" never reads as certainty.
- With 119 cases the difference is known to roughly **±2 to 3 points** when the two models rarely disagree,
  and about **±6 points** when they give opposite results on a tenth of the cases. A candidate that is truly equal
  to the baseline can easily come out *inconclusive*. To narrow the interval, add cases; adding trials
  helps much less.
- The savings interval is a bootstrap over cases.
- The cases were written by the template author (with AI help) from six short documents. No domain expert
  has reviewed them and they are not drawn from production traffic. The intervals describe this case set.

## Deviations from the deployed agent

The harness uses the agent's own instructions, documents, tool name and result format, but:

- retrieval is a local BM25 ranker, not Azure AI Search with semantic ranking (the same for every model);
- it calls the Responses API directly, not the Foundry hosted runtime, so hosting overhead is not in the
  latency and memory is off;
- latency is measured from the machine running the test, with several requests in flight. It can be far
  higher than one request at a time: `gpt-6-luna`'s p95 was 441 s with 8 parallel tasks and 17 s one at a
  time. `--workers 1 --limit 24 --no-judge` gives a low-load sample.
- a model may search up to 10 times per task.

## How much the judge matters

The judge is the only check for added content. When a model tends to embellish, judged and keyword-only
success rates can differ by more than 20 points, as they did for `gpt-5` in the measured run. The report
shows both when they differ by more than 10 points. Decide which failure you care about before acting.

So compare models with each other; do not quote the absolute latency as the agent's.

## Comparing prompts

`--instructions` tests another prompt on the same cases, and `compare` sets two runs side by side. A prompt
written after reading the failures of a case set will look better on that set than on new questions. The tighter prompt
gained 20 points on the cases it was written for and 10.5 on 57 new ones. Keep some questions unseen, or sample
real ones.

## Verified savings

A saving is **verified** only when all of the following are true. `python3 -m finops verify` checks them.

1. **Same traffic**: the before and after runs contain the same set of requests, and they are real requests
   (`request_source = "production-sample"`). A replay of authored test cases is an estimate.
2. **Before and after, both measured**: not simulated.
3. **Quality at or above baseline**: the success rate after is not lower than before, graded the same way,
   and safety-critical failures did not rise.
4. **Cost per successful task fell**, with both sides priced from their token counts using one price sheet,
   so a price change is not credited to the model change.

The verified amount is `(cost per successful task before - after) x successful tasks after`. It covers the
tasks in the "after" run only; nothing is extrapolated to a month or a year.

The report's "estimated savings" is **not** verified savings. Production logs carry no quality grade, so
they cannot verify anything by themselves: replay a fixed sample of real requests before and after, grade
both, and verify those runs. Condition 3 uses the point estimate; `verify` also prints the interval so you
can see how much worse "after" could plausibly be.
