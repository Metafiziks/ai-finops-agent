import argparse
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

from . import compare_runs, pricing, propose, report, verify
from .client import AzureResponsesClient
from .records import read_jsonl, summarize
from .runner import ConfigurationError, Runner, rerun
from .simulate import SimulatedClient, demo
from .workload import Workload, load_cases

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORKLOAD = ROOT / "workloads" / "azd-foundry-search-agent"
DEFAULT_PRICES = ROOT / "prices" / "azure-eastus2.json"


def cmd_cases(args, workload):
    cases = workload.cases
    print(f"{len(cases)} cases")
    for key in ("expect", "difficulty", "workflow"):
        print(f"  {key}: {dict(Counter(c[key] for c in cases))}")
    print(f"  safety-critical: {sum(workload.quality['critical_tag'] in c['tags'] for c in cases)}")


def cmd_run(args, workload):
    if args.simulate:
        workload, prices, error_rates = demo(workload)
        client = SimulatedClient(workload, error_rates=error_rates)
    else:
        prices = pricing.PriceSheet.load(args.prices)
        endpoint = args.endpoint or os.environ.get("FINOPS_ENDPOINT")
        if not endpoint:
            sys.exit("Set FINOPS_ENDPOINT (scripts/setup.sh writes it) or pass --simulate.")
        client = AzureResponsesClient(endpoint, timeout=workload.run["timeout_s"])
    runner = Runner(workload, client, prices, Path(args.out), use_judge=not args.no_judge, trials=args.trials,
                    workers=1 if args.simulate else args.workers, max_cost_usd=args.max_cost)
    if args.instructions:
        workload.use_instructions(args.instructions)
    if args.cases:
        workload.cases = load_cases(Path(args.cases))
        workload.cases_label = Path(args.cases).stem
    cases = workload.cases
    if args.limit:  # spread across the set, so a smoke test sees refusals and safety cases too
        cases = [cases[i * len(cases) // args.limit] for i in range(min(args.limit, len(cases)))]
    models = [workload.baseline, *workload.by_role("candidate")]
    if args.models:
        wanted = args.models.split(",")
        models = [m for m in models if m.name in wanted]
        if workload.baseline not in models or len(models) != len(wanted):
            sys.exit("--models must name the baseline and known candidates")
    print(f"Run {runner.run_id}: {len(cases)} cases x {runner.settings['trials']} trials x "
          f"{len(models)} models, spend cap ${runner.settings['max_cost_usd']:.2f}"
          + (" [SIMULATED, nothing is billed]" if args.simulate else ""), flush=True)
    if not args.simulate and not args.yes and input("This makes billed model calls. Continue? [y/N] ") != "y":
        sys.exit("Cancelled.")

    def progress(done, total, spent):
        if done % 50 == 0 or done == total:
            print(f"  {done}/{total} tasks, ${spent:.2f}", flush=True)

    try:
        run_dir = runner.run(models=models, cases=cases, progress=progress)
    except ConfigurationError as error:
        sys.exit(f"Stopped: {error}\nCheck the endpoint, role assignment and deployment names "
                 "(new role assignments can take several minutes).")
    path = report.write(run_dir)
    print(f"Report: {path}")


def cmd_rerun(args, workload):
    endpoint = os.environ.get("FINOPS_ENDPOINT")
    if not endpoint:
        sys.exit("Set FINOPS_ENDPOINT (source .finops.env).")
    runner = Runner(workload, AzureResponsesClient(endpoint, timeout=workload.run["timeout_s"]),
                    pricing.PriceSheet.load(args.prices), Path(args.run_dir).parent, max_cost_usd=args.max_cost)
    count = rerun(runner, Path(args.run_dir), args.outcome)
    print(f"Re-ran {count} tasks, ${runner.spent:.2f}. Report: {report.write(Path(args.run_dir))}")


def cmd_report(args, workload):
    print(f"Report: {report.write(Path(args.run_dir))}")


def cmd_compare(args, workload):
    print(compare_runs.render(Path(args.before), Path(args.after)), end="")


def cmd_summarize(args, workload):
    prices = pricing.PriceSheet.load(args.prices)
    print("| Workflow | Model | Requests | Calls | Errors | Input tok | Output tok | p50 ms | p95 ms | Cost USD |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for s in summarize(read_jsonl(args.log), prices):
        cost = "unpriced" if s["cost_usd"] is None else f"{s['cost_usd']:.4f}"
        print(f"| {s['workflow']} | {s['model']} | {s['requests']} | {s['calls']} | {s['errors']} | "
              f"{s['input_tokens']} | {s['output_tokens']} | {s['p50_ms']:.0f} | {s['p95_ms']:.0f} | {cost} |")


def cmd_verify(args, workload):
    result = verify.verify(args.before, args.before_model, args.after, args.after_model,
                           pricing.PriceSheet.load(args.prices), workload.quality["critical_tag"])
    print(json.dumps(result, indent=2))
    return 0 if result["verified"] else 1


def cmd_propose(args, workload):
    repo_path = Path(args.repo_path or (ROOT / workload.target["local_path"])).resolve()
    try:
        proposal = propose.build(Path(args.run_dir), workload, repo_path)
        out = Path(args.run_dir) / "proposal"
        out.mkdir(exist_ok=True)
        (out / "model-swap.patch").write_text(proposal["patch"])
        (out / "PR_BODY.md").write_text(proposal["body"])
        print(proposal["patch"])
        print(f"Written to {out}. {repo_path} was not modified.")
        if not args.open_pr:
            print("Re-run with --open-pr to push a branch and open the pull request.")
            return 0
        repo = workload.target["repo"]
        if not args.yes and input(f"Push {proposal['branch']} to {repo} and open a PR? [y/N] ") != "y":
            sys.exit("Cancelled.")
        print(propose.open_pull_request(proposal, repo, workload.target["base"]))
    except propose.NotProposable as error:
        print(f"No pull request: {error}")
        return 1


def cmd_prices(args, workload):
    changes = pricing.refresh(Path(args.prices))
    print("\n".join(changes) or "Prices unchanged.")


def cmd_deployments(args, workload):
    for model in workload.models:
        print(f"{model.deployment}\t{model.name}\t{model.version}\t{model.capacity}")


def cmd_snapshot(args, workload):
    """Copy the agent's current prompt and documents into the workload."""
    import ast
    import subprocess

    source = Path(args.source)
    tree = ast.parse((source / "src/agent/main.py").read_text())
    prompt = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "INSTRUCTIONS")
    target = workload.root / workload.config["snapshot"]
    (target / "instructions.txt").write_text(prompt)
    shutil.rmtree(target / "docs", ignore_errors=True)
    for doc in (source / "docs").rglob("*.txt"):
        out = target / "docs" / doc.relative_to(source / "docs")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(doc, out)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, capture_output=True, text=True).stdout.strip()
    print(f"Snapshot updated from {source}. Set snapshot_commit = \"{head}\" in workload.toml.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="finops", description=__doc__)
    parser.add_argument("--workload", default=str(DEFAULT_WORKLOAD))
    parser.add_argument("--prices", default=str(DEFAULT_PRICES))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("cases", help="validate and count the eval cases")
    run = sub.add_parser("run", help="run every case against every model and report")
    run.add_argument("--endpoint")
    run.add_argument("--simulate", action="store_true", help="offline, invented numbers")
    run.add_argument("--trials", type=int)
    run.add_argument("--workers", type=int)
    run.add_argument("--max-cost", type=float)
    run.add_argument("--limit", type=int, help="N cases spread across the set (smoke test)")
    run.add_argument("--no-judge", action="store_true")
    run.add_argument("--cases", help="a different case file, e.g. questions held out from tuning")
    run.add_argument("--models", help="comma-separated; must include the baseline")
    run.add_argument("--instructions", help="a prompt file to test instead of the agent's own")
    run.add_argument("--out", default=str(ROOT / "runs"))
    run.add_argument("--yes", action="store_true")
    sub.add_parser("report", help="re-render a run").add_argument("run_dir")
    again = sub.add_parser("rerun", help="redo the tasks that ended a given way, after a harness fix")
    again.add_argument("run_dir")
    again.add_argument("--outcome", required=True, choices=["tool_loop_limit", "throttled", "error"])
    again.add_argument("--max-cost", type=float, default=3.0)
    two = sub.add_parser("compare", help="two runs over the same cases, e.g. two prompts")
    two.add_argument("before")
    two.add_argument("after")
    sub.add_parser("summarize", help="tokens, latency and cost by workflow and model").add_argument("log")
    check = sub.add_parser("verify", help="verified savings between two graded runs")
    for flag in ("--before", "--before-model", "--after", "--after-model"):
        check.add_argument(flag, required=True)
    pr = sub.add_parser("propose", help="write the change; --open-pr to open a pull request")
    pr.add_argument("run_dir")
    pr.add_argument("--repo-path")
    pr.add_argument("--open-pr", action="store_true")
    pr.add_argument("--yes", action="store_true")
    sub.add_parser("prices", help="refresh list prices from the Azure Retail Prices API")
    sub.add_parser("deployments", help="model deployments the workload needs (used by setup.sh)")
    sub.add_parser("snapshot", help="re-copy prompt and docs from the agent repo").add_argument("source")
    args = parser.parse_args(argv)
    workload = Workload.load(args.workload)
    return globals()[f"cmd_{args.command}"](args, workload) or 0
