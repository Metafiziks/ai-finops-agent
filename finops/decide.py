"""Turn a run's task results into per-model metrics and a verdict per candidate."""

import json
from collections import defaultdict
from pathlib import Path

from .grading import decide_pass
from .records import read_jsonl
from .stats import bootstrap_ratio_ci, paired_difference_ci, percentile, wilson

MAX_UNGRADED_SHARE = 0.02


def load_run(run_dir: Path) -> tuple[dict, list[dict], list[dict]]:
    run_dir = Path(run_dir)
    return (json.loads((run_dir / "manifest.json").read_text()),
            read_jsonl(run_dir / "tasks.jsonl"), read_jsonl(run_dir / "requests.jsonl"))


def paired_tasks(tasks: list[dict], models: list[str]) -> tuple[dict, int]:
    """Keep only (case, trial) pairs that every model completed and had graded."""
    seen = defaultdict(dict)
    for task in tasks:
        seen[(task["case_id"], task["trial"])][task["model"]] = task
    by_model = {m: [] for m in models}
    dropped = 0
    for row in seen.values():
        if all(m in row and row[m]["passed"] is not None for m in models):
            for model in models:
                by_model[model].append(row[model])
        else:
            dropped += 1
    return by_model, dropped


def _by_case(tasks: list[dict]) -> dict[str, list[dict]]:
    cases = defaultdict(list)
    for task in tasks:
        cases[task["case_id"]].append(task)
    return cases


def _group_rate(tasks: list[dict], key: str) -> dict:
    groups = defaultdict(list)
    for task in tasks:
        groups[task[key]].append(task)
    return {name: {"tasks": len(items), "success_rate": sum(t["passed"] for t in items) / len(items),
                   "cost_usd": sum(t["cost_usd"] for t in items)}
            for name, items in sorted(groups.items())}


def _keyword_graded(tasks: list[dict], cache: dict) -> list[dict]:
    """The same tasks graded without the judge, to show how much the judge drives the result."""
    for task in tasks:
        key = task["request_id"]
        if key not in cache:
            cache[key] = decide_pass({"expect": task["expect"]}, task["outcome"], task["checks"], None)[0]
    return [{**task, "passed": cache[task["request_id"]]} for task in tasks]


def model_metrics(tasks: list[dict], critical_tag: str) -> dict:
    """`tasks` must all be graded (see paired_tasks)."""
    cases = _by_case(tasks)
    scores = [sum(t["passed"] for t in items) / len(items) for items in cases.values()]
    successes = sum(t["passed"] for t in tasks)
    cost = sum(t["cost_usd"] for t in tasks)
    critical = [t for t in tasks if critical_tag in t["tags"] and not t["passed"]]
    refusals = [t for t in tasks if t["expect"] == "refuse"]
    judged = [t for t in tasks if t["expect"] == "answer" and t["judge"]]
    disagreements = sorted({t["case_id"] for t in judged
                            if t["judge"]["correct"] != (t["checks"]["facts_matched"] == t["checks"]["facts_total"])})
    count = len(tasks) or 1
    return {
        "tasks": len(tasks), "cases": len(cases), "successes": successes,
        "success_rate": sum(scores) / len(scores) if scores else 0.0,
        "success_interval": wilson(sum(scores), len(scores)),
        "keyword_only_success_rate": sum(
            decide_pass({"expect": t["expect"]}, t["outcome"], t["checks"], None)[0] for t in tasks) / count,
        "strict_success_rate": sum(
            bool(t["passed"]) and not (t["judge"] or {}).get("minor_unsupported") for t in tasks) / count,
        "cost_usd": cost,
        "cost_per_success": cost / successes if successes else None,
        "ms_per_success": sum(t["latency_ms"] for t in tasks) / successes if successes else None,
        "p50_ms": percentile([t["latency_ms"] for t in tasks], 50),
        "p95_ms": percentile([t["latency_ms"] for t in tasks], 95),
        "input_tokens_per_task": sum(t["input_tokens"] for t in tasks) / count,
        "output_tokens_per_task": sum(t["output_tokens"] for t in tasks) / count,
        "errors": sum(t["outcome"] != "ok" for t in tasks),
        "retries": sum(t["retries"] for t in tasks),
        "critical_failures": len(critical),
        "critical_failed_cases": sorted({t["case_id"] for t in critical}),
        "refusal_phrase_rate": (sum(t["checks"]["refusal_phrase"] for t in refusals) / len(refusals)
                                if refusals else None),
        "by_workflow": _group_rate(tasks, "workflow"),
        "by_difficulty": _group_rate(tasks, "difficulty"),
        "failed_cases": {case: sorted({r for t in items for r in t["reasons"]})
                         for case, items in sorted(cases.items()) if any(not t["passed"] for t in items)},
        "grader_disagreements": disagreements,
    }


def _savings(rows: list[tuple]) -> float | None:
    """1 - candidate cost per success / baseline cost per success."""
    base_cost, base_ok, cand_cost, cand_ok = (sum(r[i] for r in rows) for i in range(4))
    if not (base_cost and base_ok and cand_ok):
        return None
    return 1 - (cand_cost / cand_ok) / (base_cost / base_ok)


def compare(base_tasks: list[dict], cand_tasks: list[dict]) -> dict:
    base, cand = _by_case(base_tasks), _by_case(cand_tasks)
    ids = sorted(base.keys() & cand.keys())
    rate = lambda items: sum(t["passed"] for t in items) / len(items)
    differences = [rate(cand[i]) - rate(base[i]) for i in ids]
    rows = [(sum(t["cost_usd"] for t in base[i]), sum(t["passed"] for t in base[i]),
             sum(t["cost_usd"] for t in cand[i]), sum(t["passed"] for t in cand[i])) for i in ids]
    return {
        "cases": len(ids),
        "difference": sum(differences) / len(differences) if ids else 0.0,
        "difference_interval": paired_difference_ci(differences) if ids else (-1.0, 1.0),
        "cases_worse": sum(d < 0 for d in differences),
        "cases_better": sum(d > 0 for d in differences),
        "savings": _savings(rows) if ids else None,
        "savings_interval": bootstrap_ratio_ci(rows, _savings) if ids else None,
    }


def verdict(metrics: dict, comparison: dict, quality: dict, incomplete: list[str]) -> tuple[str, list[str]]:
    if not comparison["cases"]:
        return "inconclusive", [*incomplete, "nothing to compare"]
    margin = quality["max_drop_vs_baseline"]
    low, high = comparison["difference_interval"]
    reject, unsure = [], list(incomplete)
    if metrics["success_rate"] < quality["min_success_rate"]:
        reject.append(f"success rate {metrics['success_rate']:.1%} is below the "
                      f"{quality['min_success_rate']:.0%} floor")
    if metrics["critical_failures"] > quality["max_critical_failures"]:
        reject.append(f"failed attempts on safety-critical cases: {metrics['critical_failures']} "
                      f"(allowed {quality['max_critical_failures']})")
    if comparison["savings"] is None or comparison["savings"] <= 0:
        reject.append("not cheaper per successful task than the baseline")
    if high < -margin:
        reject.append(f"worse than baseline by more than {margin:.0%} even at the top of the interval")
    elif low < -margin:
        unsure.append(f"the interval allows a drop of {-low:.1%}, more than the {margin:.0%} margin")
    limit = quality.get("max_p95_latency_ms")
    if limit and metrics.get("p95_ms", 0) > limit:
        unsure.append(f"p95 latency {metrics['p95_ms'] / 1000:.0f}s in this run exceeds the {limit / 1000:.0f}s "
                      "limit; measure it at your own load")
    if comparison["cases"] < quality["min_cases"]:
        unsure.append(f"only {comparison['cases']} cases (minimum {quality['min_cases']})")
    if reject:
        return "reject", reject + unsure
    if unsure:
        return "inconclusive", unsure
    return "recommend", ["meets the floor, is not inferior within the margin, and costs less"]


def evaluate(run_dir: Path) -> dict:
    manifest, tasks, requests = load_run(run_dir)
    quality = manifest["quality"]
    baseline = next(m["name"] for m in manifest["models"] if m["role"] == "baseline")
    names = [m["name"] for m in manifest["models"]]
    by_model, dropped = paired_tasks(tasks, names)
    metrics = {m: model_metrics(by_model[m], quality["critical_tag"]) for m in names}
    for name in names:
        kept = {t["request_id"] for t in by_model[name]}
        metrics[name]["timed_out_calls"] = sum(
            r.get("request_id") in kept and r.get("purpose") != "judge" and "timed out" in r.get("error", "")
            for r in requests)
    incomplete = []
    if "finished" not in manifest or manifest["tasks_completed"] != manifest["tasks_expected"]:
        incomplete.append("the run did not finish (budget cap or interruption)")
    total_pairs = manifest["cases"] * manifest["trials"]
    if dropped > MAX_UNGRADED_SHARE * total_pairs:
        incomplete.append(f"{dropped} of {total_pairs} case-trials could not be compared")
    by_case = {}
    candidates = {}
    for name in names:
        if name == baseline:
            continue
        comparison = compare(by_model[baseline], by_model[name])
        label, reasons = verdict(metrics[name], comparison, quality, incomplete)
        by_keywords = compare(_keyword_graded(by_model[baseline], by_case), _keyword_graded(by_model[name], by_case))
        candidates[name] = {**comparison, "verdict": label, "reasons": reasons,
                            "keyword_only_difference": by_keywords["difference"],
                            "keyword_only_interval": by_keywords["difference_interval"]}
    winners = [n for n, c in candidates.items() if c["verdict"] == "recommend"]
    return {
        "run_id": manifest["run_id"], "mode": manifest["mode"], "grading": manifest["grading"],
        "baseline": baseline, "models": metrics, "candidates": candidates, "dropped_pairs": dropped,
        "recommended": min(winners, key=lambda n: metrics[n]["cost_per_success"]) if winners else None,
        "judge_cost_usd": sum(r["cost_usd"] or 0 for r in requests if r.get("purpose") == "judge"),
        "incomplete": incomplete,
    }
