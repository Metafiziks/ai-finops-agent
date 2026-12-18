"""Markdown report for one run."""

import json
from pathlib import Path

from .decide import evaluate, load_run

SIMULATED_BANNER = (
    "> [!WARNING]\n> **ILLUSTRATIVE. NOT MEASURED.** Every number below comes from a simulator that invents\n"
    "> answers, token counts and latencies to exercise the pipeline. No model was called.\n"
    "> It says nothing about how any real model performs or what it costs."
)


def pct(value, digits=1) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def money(value, digits=5) -> str:
    return "n/a" if value is None else f"${value:.{digits}f}"


def render(run_dir: Path, decision: dict | None = None) -> str:
    manifest, _, _ = load_run(run_dir)
    d = decision or evaluate(run_dir)
    quality, prices = manifest["quality"], manifest["prices"]
    baseline, metrics = d["baseline"], d["models"]
    names = [m["name"] for m in manifest["models"]]
    simulated = manifest["mode"] == "simulated"

    lines = [f"# Model comparison: {manifest['workload']}", ""]
    if simulated:
        lines += [SIMULATED_BANNER, ""]
    lines += ["## Answer", ""]
    if d["recommended"]:
        c = d["candidates"][d["recommended"]]
        lines.append(f"**{d['recommended']}** can replace **{baseline}** on this case set: estimated "
                     f"{pct(c['savings'])} lower cost per successful task. This is an estimate from a test "
                     "set, not a verified saving.")
    else:
        lines.append(f"**Keep {baseline}.** No candidate met every condition.")
    if metrics[baseline]["success_rate"] < quality["min_success_rate"]:
        lines += ["", f"**The current model does not meet the floor either:** {baseline} succeeded on "
                  f"{pct(metrics[baseline]['success_rate'])} of tasks against a floor of "
                  f"{quality['min_success_rate']:.0%}. Fix that before judging a swap by this floor."]
    lines += ["", "| Candidate | Verdict | Why |", "|---|---|---|"]
    lines += [f"| {n} | **{c['verdict']}** | {'; '.join(c['reasons'])} |" for n, c in d["candidates"].items()]
    if manifest["grading"] == "judge+deterministic" and any(
            abs(m["success_rate"] - m["keyword_only_success_rate"]) > 0.1 for m in metrics.values()):
        lines += ["", "**The grader changes the picture.** The judge fails an answer that adds instructions no "
                  "document supports. Keyword checks (facts present, source cited) do not look for that:", "",
                  "| | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|",
                  "| With the judge | " + " | ".join(pct(metrics[n]["success_rate"]) for n in names) + " |",
                  "| Keyword checks only | "
                  + " | ".join(pct(metrics[n]["keyword_only_success_rate"]) for n in names) + " |", ""]
        for name, c in d["candidates"].items():
            low, high = c["keyword_only_interval"]
            lines.append(f"- {name} against {baseline} by keywords only: {c['keyword_only_difference'] * 100:+.1f} "
                         f"points (95% interval {low * 100:+.1f} to {high * 100:+.1f}).")
        lines.append("\nDecide whether unsupported additions matter for your use before acting on either number.")

    lines += ["", "## Results", "", "| | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]

    def row(label, value):
        lines.append(f"| {label} | " + " | ".join(value(metrics[n]) for n in names) + " |")

    row("Success rate", lambda m: pct(m["success_rate"]))
    row("Success rate if any unsupported detail fails", lambda m: pct(m["strict_success_rate"]))
    row("Success rate by keyword checks only (no judge)", lambda m: pct(m["keyword_only_success_rate"]))
    row("95% interval (cases)", lambda m: f"{pct(m['success_interval'][0])} to {pct(m['success_interval'][1])}")
    row("Successful / attempted tasks", lambda m: f"{m['successes']:.0f} / {m['tasks']}")
    row("**Cost per successful task**", lambda m: f"**{money(m['cost_per_success'])}**")
    row("Cost per 1,000 successful tasks",
        lambda m: money(None if m["cost_per_success"] is None else m["cost_per_success"] * 1000, 2))
    row("Total workload cost", lambda m: money(m["cost_usd"], 4))
    row("Input / output tokens per task",
        lambda m: f"{m['input_tokens_per_task']:.0f} / {m['output_tokens_per_task']:.0f}")
    row("Time to complete a task, typical / slowest 5% (s)",
        lambda m: f"{m['p50_ms'] / 1000:.1f} / {m['p95_ms'] / 1000:.1f}")
    row("**Time spent per successful task (s)**",
        lambda m: "n/a" if m["ms_per_success"] is None else f"**{m['ms_per_success'] / 1000:.1f}**")
    row("Calls that hung until timeout", lambda m: str(m["timed_out_calls"]))
    row("Failed tasks / retried calls", lambda m: f"{m['errors']} / {m['retries']}")
    row("Failures on safety-critical cases", lambda m: str(m["critical_failures"]))
    row("Exact refusal phrase on out-of-scope", lambda m: pct(m["refusal_phrase_rate"], 0))

    lines += ["", "A task is one question answered once, including its searches and retries. Both \"per successful "
              "task\" figures divide everything spent on a model, failures included, by the tasks it got right. "
              "Time excludes back-off waits and grading, and depends on how many requests run at once."]

    lines += ["", f"## Against the baseline ({baseline})", "",
              "| Candidate | Success difference | 95% interval | Cases worse / better | Savings per successful task "
              "| 95% interval |", "|---|---|---|---|---|---|"]
    for name, c in d["candidates"].items():
        low, high = c["difference_interval"]
        interval = c["savings_interval"]
        lines.append(f"| {name} | {c['difference'] * 100:+.1f} pts | {low * 100:+.1f} to {high * 100:+.1f} pts "
                     f"| {c['cases_worse']} / {c['cases_better']} | {pct(c['savings'])} | "
                     f"{'n/a' if not interval else f'{pct(interval[0])} to {pct(interval[1])}'} |")

    for title, key in (("By workflow", "by_workflow"), ("By difficulty", "by_difficulty")):
        lines += ["", f"## {title}", "", "| | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
        for group in metrics[baseline][key]:
            lines.append(f"| {group} ({metrics[baseline][key][group]['tasks']} tasks) | "
                         + " | ".join(pct(metrics[n][key][group]["success_rate"]) for n in names) + " |")

    lines += ["", "## Failed cases", ""]
    for name in names:
        failed = metrics[name]["failed_cases"]
        lines.append(f"<details><summary>{name}: {len(failed)} cases failed at least once</summary>\n")
        lines += [f"- `{case}`: {', '.join(reasons)}" for case, reasons in failed.items()]
        lines.append("\n</details>")

    disagreements = sorted({c for n in names for c in metrics[n]["grader_disagreements"]})
    lines += ["", "## Check these by hand", "", "Safety-critical cases with at least one failed trial:", ""]
    lines += [f"- {n}: " + (", ".join(f"`{c}`" for c in metrics[n]["critical_failed_cases"]) or "none")
              for n in names]
    lines += ["",
              f"The judge and the keyword check disagreed on {len(disagreements)} answer cases"
              + (": " + ", ".join(f"`{c}`" for c in disagreements) if disagreements else ".")]

    margin = quality["max_drop_vs_baseline"]
    half = max(((c["difference_interval"][1] - c["difference_interval"][0]) / 2
                for c in d["candidates"].values()), default=0)
    lines += [
        "", "## How much to trust this", "",
        f"- Sample: {metrics[baseline]['cases']} cases x {manifest['trials']} trials per model. Trials repeat the "
        "same question, so the sample size for the intervals is the number of cases.",
        f"- The success difference is known to about plus or minus {half * 100:.1f} points (widest candidate). "
        f"The non-inferiority margin is {margin:.0%}.",
        "- The cases were written for this template from the six documents. They are not sampled from real "
        "traffic, so the intervals describe this case set, not your users.",
        f"- Grading: {manifest['grading']}" + (f" (judge: {manifest['judge']}; a model grading models can be "
                                               "wrong or favour its own family)." if manifest["judge"] else "."),
        "- Retrieval is a local BM25 stand-in for Azure AI Search, identical for every model. Latency is measured "
        "from the machine running the test, not from the hosted agent.",
        f"- {d['dropped_pairs']} case-trials excluded because at least one model could not be graded.",
        *[f"- {r['tasks']} tasks that ended `{r['outcome']}` were re-run after a harness fix "
          f"(tool rounds raised to {r['max_tool_rounds']}); the first results are in `superseded.jsonl`."
          for r in manifest.get("reruns", [])],
    ]

    retiring = ", ".join(f"{m['name']} ({m['version']}, retires {m['retires']})"
                         for m in manifest["models"] if m.get("retires"))
    lines += ["", "## Run details", "",
              f"- Run `{manifest['run_id']}`, mode **{manifest['mode']}**, started {manifest['started'][:19]}Z",
              f"- Agent snapshot commit `{(manifest.get('snapshot_commit') or 'unknown')[:7]}`",
              *([f"- Models and retirement dates: {retiring}"] if retiring else []),
              "- Prices: made up for the simulation" if simulated else
              f"- Prices: list price, {prices['sku']} in {prices['region']}, retrieved {prices['retrieved']}",
              f"- Spend: {money(manifest.get('spent_usd'), 2)} total, of which grading "
              f"{money(d['judge_cost_usd'], 2)} (grading is not part of cost per successful task)"
              + (" (simulated, nothing was billed)" if simulated else "")]
    return "\n".join(lines) + "\n"


def write(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    decision = evaluate(run_dir)
    (run_dir / "decision.json").write_text(json.dumps(decision, indent=2))
    path = run_dir / "report.md"
    path.write_text(render(run_dir, decision))
    return path
