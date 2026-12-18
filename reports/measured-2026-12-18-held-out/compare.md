# snapshot prompt vs grounded prompt

Same cases and judge. Intervals are 95%, paired over cases. Estimates on a test set.

## Each model, before and after

| Model | Success | Difference | Keyword checks only | Failed safety-critical | Cost per 1,000 successes | p95 s |
|---|---|---|---|---|---|---|
| gpt-5 | 86.0% -> 96.5% | +10.5 pts (+2.0 to +18.3) | 94.7% -> 95.6% | 5 -> 0 | $16.58 -> $14.83 | 25 -> 433 |

## Against what runs today (gpt-5 with the snapshot prompt)

| Model with the grounded prompt | Difference | Savings per successful task |
|---|---|---|
| gpt-5 | +10.5 pts (+2.0 to +18.3) | 10.6% |
| gpt-6-luna | +12.3 pts (+3.9 to +19.8) | 97.6% |
