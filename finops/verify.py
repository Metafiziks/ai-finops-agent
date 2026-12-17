"""Verified savings: same traffic, before and after, quality at or above baseline."""

from collections import Counter
from pathlib import Path

from .decide import compare, load_run, model_metrics
from .pricing import PriceSheet, Usage


def _side(run_dir: Path, model: str, prices: PriceSheet):
    manifest, tasks, requests = load_run(run_dir)
    costs = Counter()
    for request in requests:
        if request.get("purpose", "workload") == "workload" and request["model"] == model:
            usage = Usage(*(request.get(f) or 0 for f in Usage.__dataclass_fields__))
            costs[request["request_id"]] += prices.cost(model, usage)
    # Both sides are re-priced with one sheet, so a price change is never counted as a model saving.
    chosen = [{**t, "cost_usd": costs[t["request_id"]]} for t in tasks if t["model"] == model]
    if not chosen:
        raise ValueError(f"No tasks for model {model!r} in {run_dir}")
    return manifest, chosen


def verify(before_dir, before_model, after_dir, after_model, prices: PriceSheet, critical_tag="safety-critical") -> dict:
    if any(load_run(d)[0]["mode"] != "measured" for d in (before_dir, after_dir)):
        return {"verified": False, "failures": ["both sides must be measured, not simulated"],
                "verified_savings_usd": None}
    if any(load_run(d)[0].get("request_source") != "production-sample" for d in (before_dir, after_dir)):
        return {"verified": False, "verified_savings_usd": None, "failures": [
            "these are authored test cases, not your traffic: the difference is an estimate"]}
    before_manifest, before = _side(before_dir, before_model, prices)
    after_manifest, after = _side(after_dir, after_model, prices)
    failures = []
    if {t["input_sha"] for t in before} != {t["input_sha"] for t in after}:
        failures.append("not the same traffic: the request sets differ")
    ungraded = sum(t["passed"] is None for t in before + after)
    if ungraded:
        failures.append(f"{ungraded} tasks have no quality grade")
    if before_manifest["grading"] != after_manifest["grading"] or before_manifest["judge"] != after_manifest["judge"]:
        failures.append("the two sides were graded differently")

    before = [t for t in before if t["passed"] is not None]
    after = [t for t in after if t["passed"] is not None]
    b, a = model_metrics(before, critical_tag), model_metrics(after, critical_tag)
    if a["success_rate"] < b["success_rate"]:
        failures.append(f"quality fell: {a['success_rate']:.1%} after vs {b['success_rate']:.1%} before")
    if a["critical_failures"] / a["tasks"] > b["critical_failures"] / b["tasks"]:
        failures.append("safety-critical failures rose")
    saving = None
    if a["cost_per_success"] is None or b["cost_per_success"] is None:
        failures.append("no successful tasks on one side")
    else:
        saving = b["cost_per_success"] - a["cost_per_success"]
        if saving <= 0:
            failures.append("cost per successful task did not fall")
    return {
        "verified": not failures, "failures": failures,
        "before": {k: b[k] for k in ("tasks", "successes", "success_rate", "cost_per_success")},
        "after": {k: a[k] for k in ("tasks", "successes", "success_rate", "cost_per_success")},
        "difference_interval": compare(before, after)["difference_interval"],
        "saving_per_successful_task": saving,
        "verified_savings_usd": saving * a["successes"] if not failures else None,
    }
