# snapshot prompt vs grounded prompt

Same cases and judge. Intervals are 95%, paired over cases. Estimates on a test set.

## Each model, before and after

| Model | Success | Difference | Keyword checks only | Failed safety-critical | Cost per 1,000 successes | p95 s |
|---|---|---|---|---|---|---|
| gpt-5 | 73.1% -> 93.3% | +20.2 pts (+13.7 to +25.9) | 96.6% -> 93.3% | 17 -> 3 | $22.06 -> $16.96 | 36 -> 429 |
| gpt-5-mini | 51.3% -> 74.5% | +23.2 pts (+16.7 to +29.0) | 82.1% -> 80.7% | 34 -> 18 | $5.62 -> $3.90 | 18 -> 18 |
| gpt-6-luna | 95.0% -> 96.4% | +1.4 pts (-1.7 to +4.5) | 95.0% -> 93.3% | 1 -> 1 | $0.42 -> $0.43 | 441 -> 8 |

## Against what runs today (gpt-5 with the snapshot prompt)

| Model with the grounded prompt | Difference | Savings per successful task |
|---|---|---|
| gpt-5 | +20.2 pts (+13.7 to +25.9) | 23.1% |
| gpt-5-mini | +1.4 pts (-4.4 to +7.2) | 82.3% |
| gpt-6-luna | +23.2 pts (+16.1 to +29.6) | 98.0% |
