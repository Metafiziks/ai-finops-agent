"""Two graded runs over the same cases: what a prompt (or harness) change did."""

from pathlib import Path

from .decide import compare, load_run, model_metrics, paired_tasks
from .report import money, pct


def _load(run_dir: Path):
    manifest, tasks, _ = load_run(run_dir)
    names = [m["name"] for m in manifest["models"]]
    by_model, _ = paired_tasks(tasks, names)
    return manifest, names, by_model


def _difference(comparison: dict) -> str:
    low, high = comparison["difference_interval"]
    return f"{comparison['difference'] * 100:+.1f} pts ({low * 100:+.1f} to {high * 100:+.1f})"


def render(before_dir: Path, after_dir: Path) -> str:
    before_manifest, before_names, before = _load(before_dir)
    after_manifest, after_names, after = _load(after_dir)
    for key in ("mode", "grading", "judge", "trials", "cases"):
        if before_manifest.get(key) != after_manifest.get(key):
            raise ValueError(f"The runs differ in {key!r}, so they cannot be compared")
    tag = after_manifest["quality"]["critical_tag"]
    first = before_manifest.get("prompt", "snapshot")
    second = after_manifest.get("prompt", "snapshot")
    lines = [f"# {first} prompt vs {second} prompt", "",
             "Same cases and judge. Intervals are 95%, paired over cases. Estimates on a test set.", "",
             "## Each model, before and after", "",
             "| Model | Success | Difference | Keyword checks only | Failed safety-critical | "
             "Cost per 1,000 successes | p95 s |", "|---|---|---|---|---|---|---|"]
    for name in [n for n in before_names if n in after_names]:
        a, b = model_metrics(before[name], tag), model_metrics(after[name], tag)
        cost = [None if m["cost_per_success"] is None else m["cost_per_success"] * 1000 for m in (a, b)]
        lines.append(
            f"| {name} | {pct(a['success_rate'])} -> {pct(b['success_rate'])} | "
            f"{_difference(compare(before[name], after[name]))} | "
            f"{pct(a['keyword_only_success_rate'])} -> {pct(b['keyword_only_success_rate'])} | "
            f"{a['critical_failures']} -> {b['critical_failures']} | "
            f"{money(cost[0], 2)} -> {money(cost[1], 2)} | {a['p95_ms'] / 1000:.0f} -> {b['p95_ms'] / 1000:.0f} |")

    baseline = next(m["name"] for m in before_manifest["models"] if m["role"] == "baseline")
    lines += ["", f"## Against what runs today ({baseline} with the {first} prompt)", "",
              f"| Model with the {second} prompt | Difference | Savings per successful task |", "|---|---|---|"]
    for name in after_names:
        result = compare(before[baseline], after[name])
        lines.append(f"| {name} | {_difference(result)} | {pct(result['savings'])} |")
    return "\n".join(lines) + "\n"
