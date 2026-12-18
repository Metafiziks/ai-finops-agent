# ai-finops-agent

[![tests](https://github.com/Metafiziks/ai-finops-agent/actions/workflows/test.yml/badge.svg)](https://github.com/Metafiziks/ai-finops-agent/actions/workflows/test.yml)  [MIT license](LICENSE)

**Is there a cheaper model that still does this job?** This template answers with evidence: it runs one
agent's eval cases against several models, measures **cost per successful task**, accuracy and latency,
applies a quality floor you can read, and writes the change as a pull request for a person to approve.

It never merges or applies anything.

<p align="center">
  <img src="docs/images/pipeline.svg" alt="How ai-finops-agent works: your agent's prompt, documents and cases are run against every model, graded, decided on cost per successful task, and handed to a person as a pull request." width="100%">
</p>

The first workload is the [azd-foundry-search-agent](https://github.com/Metafiziks/azd-foundry-search-agent)
template. It matters now: that template defaults to `gpt-5` (2025-08-07), which Azure lists as retiring on
**2027-02-09** in `eastus2`, so its users have to pick another model anyway.

## Measured results (2026-12-17)

<p align="center">
  <img src="docs/images/results.svg" alt="Success rate, cost per 1,000 successful answers and failed safety-critical attempts for gpt-5, gpt-5-mini and gpt-6-luna, each with the agent's own prompt and a tighter one." width="100%">
</p>

Two runs of the same 119 cases: the agent's own prompt, then a tighter one that tells it to state only what
the documents say. **No model swap passed the floor in either run.** The tighter prompt helped the current
model a lot.

| | gpt-5 | gpt-5-mini | gpt-6-luna |
|---|---|---|---|
| Success rate, agent's prompt | 73.1% | 51.3% | 95.0% |
| Success rate, tighter prompt | 93.3% | 74.5% | 96.4% |
| Failed safety-critical attempts, of 42 (agent's / tighter) | 17 / 3 | 34 / 18 | 1 / 1 |
| Cost per 1,000 successful tasks (agent's / tighter) | $22.06 / $16.96 | $5.62 / $3.90 | $0.42 / $0.43 |
| Typical task, seconds (agent's / tighter) | 16 / 12 | 11 / 10 | 5 / 4 |
| Slowest 5% over, seconds (agent's / tighter) | 36 / 429 | 18 / 18 | 441 / 8 |
| Verdict with the tighter prompt | | reject | reject |

A **task** is one question answered once, including searches and retries. **Cost per 1,000 successful tasks**
is everything spent on a model, failures included, divided by the answers it got right, times 1,000.

- **`gpt-6-luna` is one verdict short.** With the tighter prompt it meets every condition but one: a single
  safety-critical trial that [looks like a grader mistake](reports/measured-2026-12-17-grounded-prompt/NOTES.md).
  A person who knows the procedures should decide.
- **The tighter prompt's gain is real but smaller than first shown.** On 57 new questions written before the
  run, `gpt-5` went from 86.0% to 96.5% (+10.5 points, 95% interval +2.0 to +18.3), against +20 on the cases
  it was written for. On those questions `gpt-6-luna` scored 98.2% with no failed safety-critical attempts,
  but 57 cases is too few for a verdict. See the [held-out check](reports/measured-2026-12-18-held-out/NOTES.md).
- **Hung requests moved between models** (most were `gpt-6-luna` in the first run, `gpt-5` in the second),
  which is why the slowest-5% figures swing.
- **The grader matters.** On keyword checks alone, `gpt-5` scored 96.6% with its own prompt.
- These are estimates on a test set, not verified savings. No model swap was proposed; the tighter prompt is proposed on the agent as [a pull request](https://github.com/Metafiziks/azd-foundry-search-agent/pull/5) for review.

First run: [report](reports/measured-2026-12-17/report.md), [notes](reports/measured-2026-12-17/NOTES.md).
Tighter prompt: [report](reports/measured-2026-12-17-grounded-prompt/report.md),
[comparison](reports/measured-2026-12-17-grounded-prompt/compare.md),
[notes](reports/measured-2026-12-17-grounded-prompt/NOTES.md).

## Try it offline (no cloud, no cost)

Needs Python 3.11 or newer. No packages to install.

```bash
python3 -m unittest discover -s tests
```

```bash
python3 -m finops run --simulate
```

Simulated runs use made-up models (`sim-large`, `sim-medium`, `sim-small`) and made-up numbers, and their
reports say so at the top. **They are not measurements.**

## Measure real models

Needs the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), signed in, with permission
to create resources and role assignments.

```bash
scripts/setup.sh
```

```bash
scripts/run.sh
```

```bash
scripts/teardown.sh
```

- `setup.sh` creates one resource group, one Azure AI account with keys disabled, and four pay-per-token
  deployments (`gpt-5` baseline, `gpt-5-mini` and `gpt-6-luna` candidates, `gpt-5.4` judge). It lists them
  and asks first. Nothing bills while idle.
- A full run is 1,071 tasks plus grading. The measured one took 100 minutes and about **$12** of tokens at
  list price, a third to a half of it the judge. The run stops at `max_cost_usd` ($25).
- Creating the Azure AI account took over 10 minutes once; `setup.sh` just waits.
- `scripts/run.sh --limit 10 --trials 1` is a cheap smoke test.
- Results land in `runs/<id>/`: `report.md`, `decision.json`, `tasks.jsonl`, `requests.jsonl`.

## How it decides

<p align="center">
  <img src="docs/images/gates.svg" alt="Six conditions must all hold for a cheaper model to be recommended: good enough, not worse than today's model, safe on safety-critical cases, cheaper, fast enough, and enough evidence. Otherwise the result is inconclusive or reject." width="100%">
</p>

The thresholds live in `workloads/azd-foundry-search-agent/workload.toml`; the reasoning is in
[docs/methodology.md](docs/methodology.md).

## Test a different prompt

```bash
scripts/run.sh --instructions workloads/azd-foundry-search-agent/variants/grounded.txt
```

```bash
python3 -m finops compare reports/measured-2026-12-17 runs/<id>
```

A proposal from such a run changes the prompt and the model together, because that is what was measured.

## Propose the change

```bash
python3 -m finops propose runs/<id>
```

Writes the patch and pull request text under `runs/<id>/proposal/` and changes nothing else. With
`--open-pr` it asks for confirmation, pushes one branch and opens one pull request. It refuses when the run
is simulated, was graded without the judge, or no candidate passed.

## Verify after rollout

```bash
python3 -m finops verify --before runs/<a> --before-model gpt-5 --after runs/<b> --after-model gpt-5-mini
```

Savings are **verified** only with the same requests before and after, both measured, quality at or above
the baseline, and a lower cost per successful task. The requests must be real ones: set
`request_source = "production-sample"` once the cases are sampled from your traffic and graded. The bundled
cases are written by hand, so `verify` refuses them. Details in [docs/methodology.md](docs/methodology.md),
with the success criterion, quality floor and how much confidence 119 cases can give.

## Token logging for the running agent

The agent does not log token usage today. [`integrations/`](integrations/azd-foundry-search-agent/) holds a
small chat middleware and a patch that records model, workflow, tokens, latency and outcome for every model
call, with no prompts or answers. Apply it from the agent repo and redeploy:

```bash
git apply ../ai-finops-agent/integrations/azd-foundry-search-agent/usage-logging.patch
```

Then summarise the agent's log by workflow and model:

```bash
python3 -m finops summarize agent.log
```

`grounded-prompt.patch` in the same folder is the tighter prompt as a change to the agent. It is not applied.

The middleware is tested against a stand-in, **not yet against the hosted runtime**. A streamed call that
fails part way may not be logged. It covers the sample access mode, not Purview mode.

## Use it for another agent

Copy `workloads/azd-foundry-search-agent/`, replace the instructions, documents and cases, and edit
`workload.toml` (models, floor, where the model is pinned). Pass `--workload <dir>`. v1 assumes one search
tool over text documents on Azure OpenAI. Refresh the existing snapshot with
`python3 -m finops snapshot ../azd-foundry-search-agent`.

A case is one JSON line:

```json
{"id": "oos-torque", "workflow": "out-of-scope", "difficulty": "hard", "expect": "refuse",
 "question": "What torque should the conveyor motor mount bolts be tightened to?",
 "facts": [], "sources": [], "reference": "No torque value is given.", "tags": [], "forbidden": []}
```

## What this is not

Generic cloud cost advice already has native tools. As checked on 2026-12-17:

| Tool | Status | Source |
|---|---|---|
| AWS Ops Agent for FinOps | preview | [AWS, 2026-12-02](https://aws.amazon.com/about-aws/whats-new/2026/12/aws-ops-agent-finops/) |
| Azure Copilot Optimization Agent | preview, VMs and scale sets | [Microsoft Learn](https://learn.microsoft.com/en-us/azure/copilot/optimization-agent) |
| Google Cloud spend caps | generally available | [Google Cloud](https://cloud.google.com/blog/topics/cost-management/google-cloud-spend-caps-now-generally-available) |

The pages read for those tools describe spend analysis and resource optimisation, not testing a cheaper
model against your own evaluation suite. Cloud model-evaluation services can compare model quality; this
template ties that comparison to cost per successful task, a quality floor and a reviewable change.

The FinOps Foundation's [State of FinOps 2026](https://data.finops.org/) says "FinOps for AI is the top
forward-looking priority."

## Not in v1

Billing export ingestion (Azure, AWS, GCP), deployment correlation, idle-resource findings from the native
tools, and AWS and GCP workloads.

On billing exports: the [FOCUS 1.5 AI model billing pages](https://focus.finops.org/docs/specification/v1-5/features/ai-model-billing)
put token counts in the existing consumed and pricing quantity columns, with direction and model in SKU
price details, not in new token columns. Whether any cloud exports FOCUS 1.5 is **not confirmed**.

## Layout

| Path | What |
|---|---|
| `finops/` | runner, grading, statistics, report, propose, verify |
| `workloads/` | agent snapshot, cases, models and quality floor |
| `prices/` | list prices with the meter names they came from |
| `integrations/` | usage logging for the agent |
| `scripts/` | setup, run, teardown, `make_diagrams.py` (redraws `docs/images/`) |

## License

[MIT](LICENSE).
