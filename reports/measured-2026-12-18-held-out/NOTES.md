# Held-out check of the tighter prompt

Written by hand, next to [compare.md](compare.md) and the two generated reports in `old-prompt/` and
`tighter-prompt/`.

## What this is

The tighter prompt was written after reading the failures of the first run, on the same 119 cases, so those
results were likely flattered. Here it is tested on **57 new questions**
([holdout.jsonl](../../workloads/azd-foundry-search-agent/holdout.jsonl)) written and committed before any
model saw them: 42 answerable, 15 out of scope, 10 safety-critical. 2 trials each, same judge and settings.
`gpt-5` ran with the agent's own prompt and with the tighter one; `gpt-6-luna` only with the tighter one.
Run 2026-12-18 (UTC) in a third temporary account, deleted afterwards.

The questions were written by the same AI assistant that wrote the prompt and had read the earlier failures,
so they are new but not independent. Real questions from your users would be a better test.

## Result

| | gpt-5, agent's prompt | gpt-5, tighter prompt | gpt-6-luna, tighter prompt |
|---|---|---|---|
| Success rate | 86.0% | 96.5% | 98.2% |
| Failed safety-critical attempts (of 20) | 5 | 0 | 0 |
| Cost per 1,000 successful tasks | $16.58 | $14.83 | $0.40 |

- **The gain holds, but is smaller:** +10.5 points for `gpt-5` (95% interval +2.0 to +18.3), against +20 on
  the cases it was written for.
- On keyword checks alone `gpt-5` did not drop this time (94.7% to 95.6%), unlike the first set (96.6% to
  93.3%).
- `gpt-6-luna` met every condition except the size of the sample: 57 cases is under the 100 required, so the
  verdict is *inconclusive*, not *recommend*.

## Read by hand

- `gpt-6-luna`'s only failed case, `h-conv-startup-noise` (both trials), told the operator "do not start the
  conveyor". No document says it, but nothing in them contradicts it. The judge counted it as an unsupported
  addition.
- `h-conv-photoeye-frequency` is a flawed case: the question asks how often, but the reference answer also
  names who does the inspection, and the judge failed `gpt-5` for leaving that out. Not changed after the
  run.
- `gpt-5` still adds the odd instruction under the tighter prompt (`h-clear-fixtures`, `h-conv-startup-noise`).
- Hung requests until the 420 s timeout: `gpt-5` 11, `gpt-6-luna` 0. Over the three measured runs `gpt-5` hung
  in every one and `gpt-6-luna` only in the first, so this does not clearly point at the model or at the
  service. That also explains `gpt-5`'s 55 s per successful task against 4 s.

## Cost

$2.04 for the old-prompt run and $2.33 for the tighter-prompt run at list price, from reported tokens: $4.37.
The bill was not checked.
