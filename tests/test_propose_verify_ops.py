import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

from helpers import PERFECT, ROOT, prices, simulated_run, workload

from finops import propose
from finops.records import read_jsonl
from finops.report import write
from finops.verify import verify

AGENT_REPO = ROOT.parent / "azd-foundry-search-agent"
PINS = ('MODEL_NAME="${AZURE_AI_MODEL_NAME:-gpt-5}"\n'
        'MODEL_VERSION="${AZURE_AI_MODEL_VERSION:-2025-08-07}"\n')


class Temp(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)


class Propose(Temp):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "agent"
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / "scripts/postprovision.sh").write_text(PINS)

    def run_dir(self, **kwargs):
        run_dir = simulated_run(self.tmp / "runs", **kwargs)
        write(run_dir)
        return run_dir

    def test_simulated_runs_are_never_proposed(self):
        with self.assertRaisesRegex(propose.NotProposable, "simulated"):
            propose.build(self.run_dir(), workload(), self.repo)

    def test_nothing_to_propose_without_a_passing_candidate(self):
        run_dir = self.run_dir(mode="measured", error_rates={**PERFECT, "gpt-5-mini": 0.6, "gpt-6-luna": 0.6})
        with self.assertRaisesRegex(propose.NotProposable, "No candidate"):
            propose.build(run_dir, workload(), self.repo)

    def test_patch_changes_the_pin_and_leaves_the_repo_alone(self):
        proposal = propose.build(self.run_dir(mode="measured"), workload(), self.repo)
        self.assertIn("+MODEL_NAME=\"${AZURE_AI_MODEL_NAME:-gpt-6-luna}\"", proposal["patch"])
        self.assertIn("2026-09-22", proposal["patch"])
        self.assertIn("Not verified savings", proposal["body"])
        self.assertEqual((self.repo / "scripts/postprovision.sh").read_text(), PINS)

    @unittest.skipUnless((AGENT_REPO / ".git").exists(), "agent repo not checked out next to this one")
    def test_patch_applies_to_the_real_agent_repo(self):
        proposal = propose.build(self.run_dir(mode="measured"), workload(), AGENT_REPO)
        patch = self.tmp / "swap.patch"
        patch.write_text(proposal["patch"])
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=AGENT_REPO, check=True)

    def test_a_new_prompt_is_proposed_together_with_the_model(self):
        wl = workload()
        (self.repo / "src/agent").mkdir(parents=True)
        source = 'INSTRUCTIONS = """' + wl.snapshot_instructions + '"""\n'
        (self.repo / "src/agent/main.py").write_text(source)
        run_dir = self.run_dir(mode="measured")
        manifest = json.loads((run_dir / "manifest.json").read_text())
        manifest["instructions"] = wl.snapshot_instructions + "Only use the documents.\n"
        (run_dir / "manifest.json").write_text(json.dumps(manifest))
        proposal = propose.build(run_dir, wl, self.repo)
        self.assertIn("+Only use the documents.", proposal["patch"])
        self.assertIn("also changes the agent's instructions", proposal["body"])

    def test_no_push_without_permission(self):
        calls = []

        def run(*args, cwd=None):
            calls.append(args)
            return "false"

        with self.assertRaisesRegex(propose.NotProposable, "cannot push"):
            propose.open_pull_request({}, "o/r", "main", run=run)
        self.assertEqual(len(calls), 1)

    def test_nothing_can_merge(self):
        source = (ROOT / "finops/propose.py").read_text()
        for word in ('"merge"', "--auto", "--admin", "--force"):
            self.assertNotIn(word, source)


class Verify(Temp):
    def pair(self, after_rates=PERFECT, mode="measured", after_cases=None, source="production-sample"):
        cases = workload().cases[:20]
        before = simulated_run(self.tmp, cases=cases, mode=mode)
        after = simulated_run(self.tmp, error_rates=after_rates, cases=after_cases or cases, mode=mode)
        for run_dir in (before, after):  # tests only: pretend the cases are sampled traffic
            manifest = json.loads((run_dir / "manifest.json").read_text())
            manifest["request_source"] = source
            (run_dir / "manifest.json").write_text(json.dumps(manifest))
        return verify(before, "gpt-5", after, "gpt-5-mini", prices())

    def test_same_traffic_cheaper_and_no_worse_is_verified(self):
        result = self.pair()
        self.assertTrue(result["verified"], result["failures"])
        self.assertGreater(result["verified_savings_usd"], 0)

    def test_quality_drop_is_not_a_saving(self):
        result = self.pair(after_rates={**PERFECT, "gpt-5-mini": 0.5})
        self.assertFalse(result["verified"])
        self.assertIsNone(result["verified_savings_usd"])

    def test_different_traffic_is_not_compared(self):
        result = self.pair(after_cases=workload().cases[20:40])
        self.assertIn("not the same traffic", " ".join(result["failures"]))

    def test_authored_cases_are_not_traffic(self):
        result = self.pair(source="authored")
        self.assertFalse(result["verified"])
        self.assertIn("not your traffic", result["failures"][0])

    def test_simulated_numbers_are_never_verified(self):
        self.assertFalse(self.pair(mode=None)["verified"])


class AgentIntegration(Temp):
    @unittest.skipUnless((AGENT_REPO / ".git").exists(), "agent repo not checked out next to this one")
    def test_logging_patch_still_applies(self):
        patch = ROOT / "integrations/azd-foundry-search-agent/usage-logging.patch"
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=AGENT_REPO, check=True)

    def test_middleware_logs_both_response_styles(self):
        stub = types.ModuleType("agent_framework")
        stub.ChatMiddleware = object
        stub.ChatContext = object
        sys.modules["agent_framework"] = stub
        self.addCleanup(sys.modules.pop, "agent_framework")
        spec = importlib.util.spec_from_file_location(
            "usage_middleware", ROOT / "integrations/azd-foundry-search-agent/usage_middleware.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        log = self.tmp / "usage.jsonl"
        os.environ["FINOPS_USAGE_LOG"] = str(log)
        self.addCleanup(os.environ.pop, "FINOPS_USAGE_LOG")
        response = types.SimpleNamespace(model="gpt-5", usage_details={
            "input_token_count": 50, "output_token_count": 5, "cache_read_input_token_count": 2})

        async def turn(stream):
            context = types.SimpleNamespace(stream=stream, messages=[types.SimpleNamespace(role="user")],
                                            stream_result_hooks=[], result=None)

            async def call_next():
                context.result = response

            await module.UsageLoggingMiddleware().process(context, call_next)
            for hook in context.stream_result_hooks:
                hook(response)

        asyncio.run(turn(False))
        asyncio.run(turn(True))
        rows = read_jsonl(log)
        self.assertEqual([(r["input_tokens"], r["cached_input_tokens"], r["outcome"]) for r in rows],
                         [(50, 2, "ok")] * 2)


class Teardown(Temp):
    """Runs the real script against a fake `az`, so no cloud is touched."""

    def run_teardown(self, tag):
        shutil.copytree(ROOT / "scripts", self.tmp / "scripts")
        (self.tmp / ".finops.env").write_text(
            "FINOPS_SUBSCRIPTION=s\nFINOPS_RG=rg\nFINOPS_ACCOUNT=a\nFINOPS_LOCATION=l\n")
        fake = self.tmp / "az"
        fake.write_text(f"""#!/usr/bin/env bash
echo "$*" >> "{self.tmp}/az.log"
case "$*" in
  "group exists"*) echo true ;;
  "group show"*) echo "{tag}" ;;
esac
""")
        fake.chmod(0o755)
        env = {**os.environ, "PATH": f"{self.tmp}:{os.environ['PATH']}"}
        result = subprocess.run(["bash", str(self.tmp / "scripts/teardown.sh"), "--yes"],
                                env=env, capture_output=True, text=True)
        return result, (self.tmp / "az.log").read_text()

    def test_deletes_and_purges_what_setup_made(self):
        result, log = self.run_teardown("ai-finops-agent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("group delete", log)
        self.assertIn("account purge", log)

    def test_refuses_a_group_it_did_not_create(self):
        result, log = self.run_teardown("someone-else")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("group delete", log)


if __name__ == "__main__":
    unittest.main()
