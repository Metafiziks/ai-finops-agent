"""Write the model change as a pull request for a person to review. Never merges."""

import difflib
import json
import subprocess
import tempfile
from pathlib import Path

from .decide import load_run
from .report import money, pct


PROMPT_NOTE = (" **It also changes the agent's instructions** (see the diff). Both models below were "
               "measured with the new instructions, so merge the two together or re-measure.")


class NotProposable(RuntimeError):
    pass


def build(run_dir: Path, workload, repo_path: Path) -> dict:
    run_dir = Path(run_dir)
    manifest, _, _ = load_run(run_dir)
    decision = json.loads((run_dir / "decision.json").read_text())
    name = decision["recommended"]
    if manifest["mode"] != "measured":
        raise NotProposable("This run is simulated. Only a measured run can justify a change.")
    if manifest["grading"] != "judge+deterministic":
        raise NotProposable("This run was graded by keywords only. Re-run with the judge.")
    if not name:
        raise NotProposable("No candidate met the quality floor, so there is nothing to propose.")
    model = next(m for m in manifest["models"] if m["name"] == name)

    originals, updated = {}, {}
    for edit in workload.target["edit"]:
        file = edit["file"]
        originals.setdefault(file, (Path(repo_path) / file).read_text())
        text = updated.get(file, originals[file])
        replacement = edit["replace"].replace("{name}", model["name"]).replace("{version}", model["version"])
        if text.count(edit["find"]) != 1:
            raise NotProposable(f"{file}: expected exactly one {edit['find']!r}; the target repo has changed")
        updated[file] = text.replace(edit["find"], replacement)
    prompt = manifest.get("instructions", workload.snapshot_instructions)
    prompt_changed = prompt != workload.snapshot_instructions
    if prompt_changed:  # the evidence is for this model with this prompt, so both change together
        file = workload.target["prompt_file"]
        originals.setdefault(file, (Path(repo_path) / file).read_text())
        text = updated.get(file, originals[file])
        if text.count(workload.snapshot_instructions) != 1:
            raise NotProposable(f"{file}: the prompt no longer matches the snapshot; refresh it and re-run")
        updated[file] = text.replace(workload.snapshot_instructions, prompt)
    patch = "".join(
        line for file in updated for line in difflib.unified_diff(
            originals[file].splitlines(True), updated[file].splitlines(True), f"a/{file}", f"b/{file}"))
    if not patch:
        raise NotProposable(f"The target already uses {name}.")
    return {"model": name, "patch": patch, "updated": updated,
            "title": f"Switch default model from {decision['baseline']} to {name}",
            "branch": f"finops/{name}-{manifest['run_id']}".lower(),
            "body": body(manifest, decision, name, prompt_changed)}


def body(manifest: dict, decision: dict, name: str, prompt_changed: bool = False) -> str:
    baseline = decision["baseline"]
    b, c = decision["models"][baseline], decision["models"][name]
    comparison = decision["candidates"][name]
    low, high = comparison["difference_interval"]
    return f"""Proposed by ai-finops-agent. **A person decides; nothing here merges or deploys itself.**

Change the default chat model from `{baseline}` to `{name}`.{PROMPT_NOTE if prompt_changed else ""}

| | {baseline} | {name} |
|---|---|---|
| Success rate | {pct(b['success_rate'])} | {pct(c['success_rate'])} |
| Cost per successful task | {money(b['cost_per_success'])} | {money(c['cost_per_success'])} |
| Latency p95 (s) | {b['p95_ms'] / 1000:.1f} | {c['p95_ms'] / 1000:.1f} |
| Failures on safety-critical cases | {b['critical_failures']} | {c['critical_failures']} |

- Estimated saving per successful task: {pct(comparison['savings'])}. **Not verified savings**: verify after rollout.
- Success difference: {comparison['difference'] * 100:+.1f} points (95% interval {low * 100:+.1f} to {high * 100:+.1f}).
- {comparison['cases']} author-written cases x {manifest['trials']} trials, run `{manifest['run_id']}`, list prices
  retrieved {manifest['prices']['retrieved']}. Retrieval was a local stand-in for Azure AI Search.

Before merging:
- [ ] Read the failed cases in the run report.
- [ ] Check that {name} has quota in your region.
- [ ] `postprovision.sh` will not repoint an existing deployment: set a new `AZURE_AI_MODEL_DEPLOYMENT_NAME`
      for environments that already exist.
- [ ] `scripts/run_evals.py` uses the agent's deployment as its judge, so this change also changes that judge.

Rollback: revert this commit and redeploy.
"""


def _run(*args: str, cwd=None) -> str:
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if result.returncode:
        raise NotProposable(f"{' '.join(args[:3])} failed: {result.stderr.strip()[:300]}")
    return result.stdout.strip()


def open_pull_request(proposal: dict, repo: str, base: str, run=_run) -> str:
    """Clone to a temporary directory, push one branch, open one PR. No merge, no auto-merge."""
    if run("gh", "api", f"repos/{repo}", "--jq", ".permissions.push") != "true":
        raise NotProposable(f"The active gh account cannot push to {repo}. Switch accounts with `gh auth switch`.")
    with tempfile.TemporaryDirectory() as temp:
        clone = Path(temp) / "repo"
        run("gh", "repo", "clone", repo, str(clone), "--", "--depth=1", "--branch", base)
        run("git", "checkout", "-b", proposal["branch"], cwd=clone)
        for file, text in proposal["updated"].items():
            current = (clone / file).read_text() if (clone / file).exists() else None
            if current is None:
                raise NotProposable(f"{file} is missing on {repo}@{base}")
            (clone / file).write_text(text)
        changed = run("git", "diff", cwd=clone)
        expected = sum(1 for l in proposal["patch"].splitlines() if l.startswith("+") and not l.startswith("+++"))
        added = sum(1 for l in changed.splitlines() if l.startswith("+") and not l.startswith("+++"))
        if added != expected:
            raise NotProposable(f"Your local copy differs from {repo}@{base}. Update it and propose again.")
        run("git", "commit", "-am", proposal["title"], cwd=clone)
        run("git", "push", "origin", proposal["branch"], cwd=clone)
        return run("gh", "pr", "create", "--repo", repo, "--base", base, "--head", proposal["branch"],
                   "--title", proposal["title"], "--body", proposal["body"], cwd=clone)
