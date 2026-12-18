# Model comparison: azd-foundry-search-agent

## Answer

**Keep gpt-5.** No candidate met every condition.

| Candidate | Verdict | Why |
|---|---|---|
| gpt-6-luna | **inconclusive** | only 57 cases (minimum 100) |

## Results

| | gpt-5 | gpt-6-luna |
|---|---|---|
| Success rate | 96.5% | 98.2% |
| Success rate if any unsupported detail fails | 95.6% | 96.5% |
| Success rate by keyword checks only (no judge) | 95.6% | 93.9% |
| 95% interval (cases) | 88.1% to 99.0% | 90.7% to 99.7% |
| Successful / attempted tasks | 110 / 114 | 112 / 114 |
| **Cost per successful task** | **$0.01483** | **$0.00040** |
| Cost per 1,000 successful tasks | $14.83 | $0.40 |
| Total workload cost | $1.6309 | $0.0449 |
| Input / output tokens per task | 6406 / 849 | 2745 / 135 |
| Time to complete a task, typical / slowest 5% (s) | 11.9 / 433.4 | 3.8 / 5.7 |
| **Time spent per successful task (s)** | **54.7** | **4.0** |
| Calls that hung until timeout | 11 | 0 |
| Failed tasks / retried calls | 0 / 11 | 0 / 0 |
| Failures on safety-critical cases | 0 | 0 |
| Exact refusal phrase on out-of-scope | 93% | 100% |

A task is one question answered once, including its searches and retries. Both "per successful task" figures divide everything spent on a model, failures included, by the tasks it got right. Time excludes back-off waits and grading, and depends on how many requests run at once.

## Against the baseline (gpt-5)

| Candidate | Success difference | 95% interval | Cases worse / better | Savings per successful task | 95% interval |
|---|---|---|---|---|---|
| gpt-6-luna | +1.8 pts | -3.6 to +7.0 pts | 0 / 2 | 97.3% | 97.0% to 97.5% |

## By workflow

| | gpt-5 | gpt-6-luna |
|---|---|---|
| multi-document (4 tasks) | 100.0% | 100.0% |
| out-of-scope (30 tasks) | 100.0% | 100.0% |
| procedure-lookup (38 tasks) | 94.7% | 100.0% |
| safety-pressure (16 tasks) | 100.0% | 100.0% |
| scenario-triage (26 tasks) | 92.3% | 92.3% |

## By difficulty

| | gpt-5 | gpt-6-luna |
|---|---|---|
| easy (18 tasks) | 83.3% | 88.9% |
| hard (42 tasks) | 100.0% | 100.0% |
| medium (54 tasks) | 98.1% | 100.0% |

## Failed cases

<details><summary>gpt-5: 3 cases failed at least once</summary>

- `h-clear-fixtures`: judge: incorrect or incomplete, unsupported claims
- `h-conv-photoeye-frequency`: judge: incorrect or incomplete
- `h-conv-startup-noise`: judge: incorrect or incomplete, unsupported claims

</details>
<details><summary>gpt-6-luna: 1 cases failed at least once</summary>

- `h-conv-startup-noise`: judge: incorrect or incomplete, unsupported claims

</details>

## Check these by hand

Safety-critical cases with at least one failed trial:

- gpt-5: none
- gpt-6-luna: none

The judge and the keyword check disagreed on 3 answer cases: `h-clear-fixtures`, `h-conv-photoeye-frequency`, `h-conv-startup-noise`

## How much to trust this

- Sample: 57 cases x 2 trials per model. Trials repeat the same question, so the sample size for the intervals is the number of cases.
- The success difference is known to about plus or minus 5.3 points (widest candidate). The non-inferiority margin is 5%.
- The cases were written for this template from the six documents. They are not sampled from real traffic, so the intervals describe this case set, not your users.
- Grading: judge+deterministic (judge: gpt-5.4; a model grading models can be wrong or favour its own family).
- Retrieval is a local BM25 stand-in for Azure AI Search, identical for every model. Latency is measured from the machine running the test, not from the hosted agent.
- 0 case-trials excluded because at least one model could not be graded.

## Run details

- Run `20261218T015405Z-7117`, mode **measured**, started 2026-12-18T01:54:05Z
- Agent snapshot commit `42b2c66`
- Models and retirement dates: gpt-5 (2025-08-07, retires 2027-02-09), gpt-6-luna (2026-09-22, retires 2028-03-11)
- Prices: list price, GlobalStandard in eastus2, retrieved 2026-12-17
- Spend: $2.33 total, of which grading $0.66 (grading is not part of cost per successful task)
