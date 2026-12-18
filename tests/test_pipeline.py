import json
import tempfile
import unittest
from pathlib import Path

from helpers import PERFECT, prices, simulated_run, workload

from finops import compare_runs
from finops.client import AzureResponsesClient, ModelError, ModelResponse, check_endpoint, parse_usage
from finops.decide import evaluate, verdict
from finops.pricing import Usage
from finops.records import LOG_PREFIX, read_jsonl, summarize
from finops.report import render, write
from finops.runner import ConfigurationError, Runner, rerun
from finops.stats import paired_difference_ci, percentile, wilson


class Temp(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)


def message(text, usage=Usage(1000, 0, 0, 100, 0)):
    return ModelResponse([{"type": "message", "content": [{"type": "output_text", "text": text}]}], usage)


class Scripted:
    simulated = True

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    def create(self, model, **kwargs):
        self.calls.append(kwargs)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step


class Running(Temp):
    def run_one(self, client, case_id="oos-torque", **kwargs):
        wl = workload()
        runner = Runner(wl, client, prices(), self.tmp, use_judge=False, trials=1, workers=1,
                        sleep=lambda s: None, **kwargs)
        run_dir = runner.run(models=[wl.baseline], cases=[c for c in wl.cases if c["id"] == case_id])
        return read_jsonl(run_dir / "tasks.jsonl"), read_jsonl(run_dir / "requests.jsonl")

    def test_retries_are_logged_and_billed_to_the_task(self):
        phrase = workload().refusal_phrase
        empty = ModelResponse([], Usage(1000, 0, 0, 0, 0))
        tasks, requests = self.run_one(Scripted(empty, message(phrase)))
        self.assertEqual([r["outcome"] for r in requests], ["incomplete", "ok"])
        self.assertAlmostEqual(tasks[0]["cost_usd"], sum(r["cost_usd"] for r in requests))
        self.assertEqual(tasks[0]["retries"], 1)
        self.assertTrue(tasks[0]["passed"])

    def test_exhausted_retries_fail_the_task(self):
        tasks, requests = self.run_one(Scripted(ModelError("boom", status=500, retryable=True)))
        self.assertEqual(len(requests), 3)
        self.assertIs(tasks[0]["passed"], False)

    def test_throttling_is_not_blamed_on_the_model(self):
        tasks, requests = self.run_one(Scripted(ModelError("slow down", status=429, retryable=True)))
        self.assertEqual(len(requests), 10)
        self.assertIsNone(tasks[0]["passed"])

    def test_wrong_deployment_stops_the_run(self):
        with self.assertRaises(ConfigurationError):
            self.run_one(Scripted(ModelError("no such deployment", status=404)))

    def test_tool_loop_sends_search_results_back(self):
        call = {"type": "function_call", "name": "search_knowledge_base", "call_id": "c1",
                "arguments": '{"query": "conveyor emergency stop"}'}
        client = Scripted(ModelResponse([call], Usage(100, 0, 0, 10, 0)), message("done"))
        tasks, requests = self.run_one(client)
        output = client.calls[1]["input"][-1]
        self.assertEqual(output["type"], "function_call_output")
        self.assertIn("conveyor_pm_manual.txt", output["output"])
        self.assertEqual(tasks[0]["input_tokens"], 1100)

    def test_rerun_replaces_only_the_affected_tasks_and_keeps_the_originals(self):
        wl = workload()
        call = {"type": "function_call", "name": "search_knowledge_base", "call_id": "c", "arguments": "{}"}
        looping = Scripted(ModelResponse([call], Usage(10, 0, 0, 1, 0)))
        cases = [c for c in wl.cases if c["id"] == "oos-torque"]
        run_dir = Runner(wl, looping, prices(), self.tmp, use_judge=False, trials=1, workers=1).run(
            models=[wl.baseline], cases=cases)
        fixed = Runner(wl, Scripted(message(wl.refusal_phrase)), prices(), self.tmp, use_judge=False)
        self.assertEqual(rerun(fixed, run_dir, "tool_loop_limit"), 1)
        (task,) = read_jsonl(run_dir / "tasks.jsonl")
        self.assertTrue(task["passed"])
        self.assertEqual(read_jsonl(run_dir / "superseded.jsonl")[0]["outcome"], "tool_loop_limit")

    def test_spend_cap_stops_the_run(self):
        run_dir = simulated_run(self.tmp)
        full = json.loads((run_dir / "manifest.json").read_text())
        wl = workload()
        capped = Runner(wl, Scripted(message("x", Usage(10_000_000, 0, 0, 0, 0))), prices(), self.tmp,
                        use_judge=False, trials=1, workers=1, max_cost_usd=20).run()
        manifest = json.loads((capped / "manifest.json").read_text())
        self.assertTrue(manifest["budget_exceeded"])
        self.assertLess(manifest["tasks_completed"], full["tasks_completed"])
        self.assertIsNone(evaluate(capped)["recommended"])


class Deciding(Temp):
    def test_equal_quality_and_cheaper_is_recommended(self):
        decision = evaluate(simulated_run(self.tmp, PERFECT))
        self.assertEqual(decision["recommended"], "gpt-6-luna")
        luna = decision["candidates"]["gpt-6-luna"]
        self.assertGreater(luna["savings"], 0.5)
        self.assertLess(luna["difference_interval"][0], 0, "no disagreements is not certainty")

    def test_bad_candidate_is_rejected(self):
        rates = {**PERFECT, "gpt-6-luna": 0.5}
        decision = evaluate(simulated_run(self.tmp, rates))
        self.assertEqual(decision["candidates"]["gpt-6-luna"]["verdict"], "reject")
        self.assertEqual(decision["recommended"], "gpt-5-mini")

    def test_small_sample_is_inconclusive(self):
        cases = workload().cases[:10]
        decision = evaluate(simulated_run(self.tmp, cases=cases))
        self.assertEqual(decision["candidates"]["gpt-5-mini"]["verdict"], "inconclusive")
        self.assertIsNone(decision["recommended"])

    def test_slow_candidates_are_not_recommended(self):
        metrics = {"success_rate": 0.99, "critical_failures": 0, "p95_ms": 60_000}
        comparison = {"difference_interval": (-0.01, 0.01), "savings": 0.8, "cases": 119}
        self.assertEqual(verdict(metrics, comparison, workload().quality, [])[0], "inconclusive")

    def test_an_unfinished_run_is_never_a_verdict(self):
        run_dir = simulated_run(self.tmp)
        manifest = json.loads((run_dir / "manifest.json").read_text())
        del manifest["finished"]
        (run_dir / "manifest.json").write_text(json.dumps(manifest))
        self.assertIsNone(evaluate(run_dir)["recommended"])

    def test_one_critical_failure_rejects(self):
        quality = workload().quality
        metrics = {"success_rate": 0.99, "critical_failures": 1}
        comparison = {"difference_interval": (-0.01, 0.01), "savings": 0.8, "cases": 119}
        self.assertEqual(verdict(metrics, comparison, quality, [])[0], "reject")

    def test_two_runs_over_the_same_cases_can_be_compared(self):
        first = simulated_run(self.tmp, {**PERFECT, "gpt-5": 0.4})
        second = simulated_run(self.tmp, PERFECT)
        text = compare_runs.render(first, second)
        self.assertIn("## Against what runs today", text)
        self.assertIn("-> 100.0%", text)

    def test_report_marks_simulated_runs(self):
        run_dir = simulated_run(self.tmp)
        self.assertIn("ILLUSTRATIVE. NOT MEASURED", render(run_dir))
        self.assertTrue(write(run_dir).exists())


class Statistics(unittest.TestCase):
    def test_known_values(self):
        low, high = wilson(90, 100)
        self.assertAlmostEqual(low, 0.8256, places=3)
        self.assertAlmostEqual(high, 0.9448, places=3)
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2)
        low, high = paired_difference_ci([0.0] * 119)
        self.assertTrue(low < 0 < high and high - low < 0.06)


class CostAndLogs(Temp):
    def test_cached_and_written_tokens_are_priced_separately(self):
        cost = prices().cost("gpt-6-luna", Usage(1_000_000, 500_000, 100_000, 1_000_000, 0))
        self.assertAlmostEqual(cost, 0.4 * 0.1 + 0.5 * 0.01 + 0.1 * 0.125 + 0.5)
        with self.assertRaises(KeyError):
            prices().cost("unknown-model", Usage(1, 0, 0, 1, 0))

    def test_summarize_reads_agent_log_lines(self):
        row = {"workflow": "search-agent", "model": "gpt-5", "request_id": "a", "outcome": "ok",
               "latency_ms": 900, "input_tokens": 1000, "output_tokens": 100}
        log = self.tmp / "agent.log"
        log.write_text("INFO noise\n2026-12-17 INFO finops.usage " + LOG_PREFIX + json.dumps(row) + "\n")
        (summary,) = summarize(read_jsonl(log), prices())
        self.assertEqual((summary["requests"], summary["input_tokens"]), (1, 1000))
        self.assertAlmostEqual(summary["cost_usd"], 0.00225)


class Client(unittest.TestCase):
    def test_tokens_only_go_to_azure_over_https(self):
        self.assertEqual(check_endpoint("https://a.openai.azure.com/x"), "https://a.openai.azure.com")
        for bad in ("http://a.openai.azure.com", "https://openai.azure.com.example.net",
                    "https://example.net/a.openai.azure.com", "https://u@a.openai.azure.com"):
            with self.assertRaises(ValueError, msg=bad):
                check_endpoint(bad)

    def test_request_shape_and_usage(self):
        sent = {}

        class Opener:
            def open(self, request, timeout):
                sent.update(url=request.full_url, body=json.loads(request.data))
                import io
                return io.BytesIO(json.dumps({"status": "completed", "output": [], "usage": {
                    "input_tokens": 10, "input_tokens_details": {"cached_tokens": 4},
                    "output_tokens": 7, "output_tokens_details": {"reasoning_tokens": 5}}}).encode())

        client = AzureResponsesClient("https://a.openai.azure.com", token=lambda: "t")
        client._opener = Opener()
        response = client.create(workload().baseline, instructions="i", input=[])
        self.assertEqual(sent["url"], "https://a.openai.azure.com/openai/v1/responses")
        self.assertIs(sent["body"]["store"], False)
        self.assertEqual(response.usage, Usage(10, 4, 0, 7, 5))
        self.assertEqual(parse_usage(None), Usage())



class CommittedEvidence(unittest.TestCase):
    def test_measured_report_follows_from_its_raw_files(self):
        run_dir = Path(__file__).resolve().parent.parent / "reports" / "measured-2026-12-17"
        decision = evaluate(run_dir)
        saved = json.loads((run_dir / "decision.json").read_text())
        self.assertEqual(decision["mode"], "measured")
        self.assertIsNone(decision["recommended"])
        for name, candidate in decision["candidates"].items():
            self.assertEqual(candidate["verdict"], saved["candidates"][name]["verdict"])
        self.assertEqual(decision["models"]["gpt-5"]["successes"], saved["models"]["gpt-5"]["successes"])



class Diagrams(unittest.TestCase):
    def test_committed_diagrams_match_the_evidence_and_are_well_formed(self):
        import subprocess
        import sys
        import xml.dom.minidom

        root = Path(__file__).resolve().parent.parent
        result = subprocess.run([sys.executable, str(root / "scripts/make_diagrams.py"), "--check"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        for svg in (root / "docs/images").glob("*.svg"):
            xml.dom.minidom.parse(str(svg))


if __name__ == "__main__":
    unittest.main()
