"""Run every case against every model, logging each request."""

import hashlib
import json
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .client import ModelError
from .grading import JUDGE_INSTRUCTIONS, decide_pass, deterministic_checks, judge_prompt, parse_verdict
from .pricing import PriceSheet, Usage
from .records import JsonlWriter, RequestRecord


CONFIG_STATUS = {401, 403, 404}  # wrong endpoint, role or deployment: not the model's fault


class BudgetExceeded(RuntimeError):
    pass


class ConfigurationError(RuntimeError):
    pass


class Runner:
    def __init__(self, workload, client, prices: PriceSheet, out_dir: Path, *, use_judge=True,
                 trials=None, workers=None, max_cost_usd=None, sleep=time.sleep, seed=7):
        self.workload, self.client, self.prices = workload, client, prices
        self.out_dir = Path(out_dir)
        self.judge = workload.judge if use_judge else None
        self.settings = dict(workload.run)
        for key, value in (("trials", trials), ("workers", workers), ("max_cost_usd", max_cost_usd)):
            if value is not None:
                self.settings[key] = value
        self.sleep, self.seed = sleep, seed
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:4]
        self.spent = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def _call(self, model, meta: dict, **kwargs):
        """One logical model call with retries.

        Returns (response|None, cost, latency_ms, attempts, throttled). Throttling (429) has its
        own, larger retry budget because it reflects the test deployment's quota, not the model.
        """
        cost = latency = 0.0
        attempt = failures = throttles = 0
        while True:
            attempt += 1
            if self._stop.is_set():
                raise BudgetExceeded()
            started = time.monotonic()
            response = error = None
            try:
                response = self.client.create(
                    model, max_output_tokens=self.settings.get("max_output_tokens"), **kwargs)
                usage = response.usage
                if response.status != "completed" or not (response.text or response.tool_calls):
                    error = ModelError(f"status={response.status} with no usable output", retryable=True)
            except ModelError as caught:
                error, usage = caught, caught.usage
            elapsed = response_latency(response, started)
            call_cost = self.prices.cost(model.price_model, usage)
            cost += call_cost
            latency += elapsed
            self.requests.write(RequestRecord(
                ts=datetime.now(timezone.utc).isoformat(), run_id=self.run_id, model=model.name,
                outcome="ok" if error is None else ("incomplete" if response else "error"),
                latency_ms=round(elapsed, 1), cost_usd=call_cost, attempt=attempt,
                error=str(error or "")[:200], **asdict(usage), **meta))
            self._charge(call_cost)
            if error is None:
                return response, cost, latency, attempt, False
            if error.status in CONFIG_STATUS and (attempt >= self.settings["max_attempts"] or not error.retryable):
                self._stop.set()
                raise ConfigurationError(f"{model.deployment}: {error}")
            if error.status == 429:
                throttles += 1
                if throttles >= self.settings.get("max_throttle_retries", 10):
                    return None, cost, latency, attempt, True
            else:
                failures += 1
                if not error.retryable or failures >= self.settings["max_attempts"]:
                    return None, cost, latency, attempt, False
            self.sleep(error.retry_after or min(60, 2 ** (failures + throttles) * 5))  # not counted as latency

    def _charge(self, amount: float) -> None:
        with self._lock:
            self.spent += amount
            if self.spent > self.settings["max_cost_usd"]:
                self._stop.set()

    def _answer(self, model, case: dict, trial: int) -> dict:
        request_id = uuid.uuid4().hex
        items = [{"role": "user", "content": case["question"]}]
        cost = latency = 0.0
        retries = 0
        usage = Usage()
        outcome, answer = "tool_loop_limit", ""
        for round_index in range(self.settings["max_tool_rounds"]):
            meta = dict(workflow=case["workflow"], request_id=request_id, case_id=case["id"],
                        trial=trial, call_index=round_index)
            response, call_cost, call_latency, attempts, throttled = self._call(
                model, meta, instructions=self.workload.instructions, input=items,
                tools=[self.workload.tool_schema()], context=case)
            cost += call_cost
            latency += call_latency
            retries += attempts - 1
            if response is None:
                outcome = "throttled" if throttled else "error"
                break
            usage += response.usage
            if not response.tool_calls:
                outcome, answer = "ok", response.text
                break
            items = items + response.output
            for call in response.tool_calls:
                try:
                    query = json.loads(call.get("arguments") or "{}").get("query", "")
                except (json.JSONDecodeError, AttributeError):
                    query = ""
                items.append({"type": "function_call_output", "call_id": call["call_id"],
                              "output": self.workload.search(query or case["question"])})
        return {"request_id": request_id, "input_sha": hashlib.sha256(case["question"].encode()).hexdigest()[:16],
                "case_id": case["id"], "workflow": case["workflow"],
                "difficulty": case["difficulty"], "expect": case["expect"], "tags": case.get("tags", []),
                "model": model.name, "trial": trial, "outcome": outcome, "answer": answer,
                "cost_usd": cost, "latency_ms": round(latency, 1), "retries": retries,
                "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}

    def _grade(self, case: dict, task: dict) -> dict:
        checks = deterministic_checks(case, task["answer"], self.workload.refusal_phrase)
        verdict, ungraded = None, False
        if self.judge and task["outcome"] == "ok":
            meta = dict(workflow="evaluation", request_id=task["request_id"], case_id=case["id"],
                        trial=task["trial"], purpose="judge")
            for _ in range(2):
                response, *_rest = self._call(
                    self.judge, meta, instructions=JUDGE_INSTRUCTIONS,
                    input=[{"role": "user", "content": judge_prompt(case, task["answer"], self.workload.documents)}],
                    context={**case, "answer_under_test": task["answer"]})
                if response is None:
                    break
                try:
                    verdict = parse_verdict(response.text)
                    break
                except ValueError:
                    continue
            ungraded = verdict is None
        passed, reasons = decide_pass(case, task["outcome"], checks, verdict)
        if ungraded:
            passed, reasons = None, ["judge unavailable"]
        if task["outcome"] == "throttled":  # says nothing about the model; left out of the comparison
            passed, reasons = None, ["rate limited by the test deployment"]
        return {**task, "passed": passed, "reasons": reasons, "checks": checks, "judge": verdict}

    def run(self, models=None, cases=None, progress=lambda done, total, spent: None) -> Path:
        models = models or [self.workload.baseline, *self.workload.by_role("candidate")]
        cases = cases or self.workload.cases
        run_dir = self.out_dir / self.run_id
        self.requests = JsonlWriter(run_dir / "requests.jsonl")
        tasks = JsonlWriter(run_dir / "tasks.jsonl")
        jobs = [(m, c, t) for m in models for c in cases for t in range(self.settings["trials"])]
        random.Random(self.seed).shuffle(jobs)  # interleave models so service conditions even out
        manifest = {
            "run_id": self.run_id, "workload": self.workload.name, "version": __version__,
            "mode": "simulated" if self.client.simulated else "measured",
            "grading": "judge+deterministic" if self.judge else "deterministic",
            "judge": self.judge.name if self.judge else None,
            "models": [asdict(m) for m in models], "cases": len(cases), "trials": self.settings["trials"],
            "snapshot_commit": self.workload.config.get("snapshot_commit"),
            "request_source": self.workload.config.get("request_source", "authored"),
            "case_set": getattr(self.workload, "cases_label", "cases"),
            "prompt": self.workload.prompt_label, "instructions": self.workload.instructions,
            "prices": self.prices.data, "quality": self.workload.quality,
            "settings": self.settings, "started": datetime.now(timezone.utc).isoformat(),
        }
        manifest_path = run_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2))
        done = 0

        def one(job):
            nonlocal done
            model, case, trial = job
            try:
                tasks.write(self._grade(case, self._answer(model, case, trial)))
            except BudgetExceeded:
                return
            with self._lock:
                done += 1
                progress(done, len(jobs), self.spent)

        with ThreadPoolExecutor(max_workers=self.settings["workers"]) as pool:
            list(pool.map(one, jobs))
        manifest.update(finished=datetime.now(timezone.utc).isoformat(), tasks_expected=len(jobs),
                        tasks_completed=done, spent_usd=round(self.spent, 6),
                        budget_exceeded=self._stop.is_set())
        manifest_path.write_text(json.dumps(manifest, indent=2))
        return run_dir


def rerun(runner: "Runner", run_dir: Path, outcome: str) -> int:
    """Re-run only the tasks that ended a given way, after fixing what caused it in the harness.

    Replaced rows are kept in superseded.jsonl and the rerun is recorded in the manifest.
    """
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    if manifest["mode"] != ("simulated" if runner.client.simulated else "measured"):
        raise ValueError("Cannot mix simulated and measured results")
    if manifest.get("instructions", runner.workload.instructions) != runner.workload.instructions:
        raise ValueError("This run used a different prompt; pass the same --instructions")
    rows = [json.loads(line) for line in (run_dir / "tasks.jsonl").read_text().splitlines()]
    redo = [row for row in rows if row["outcome"] == outcome]
    cases = {case["id"]: case for case in runner.workload.cases}
    models = {model.name: model for model in runner.workload.models}
    runner.run_id = manifest["run_id"]
    runner.requests = JsonlWriter(run_dir / "requests.jsonl")
    fresh = {}
    for row in redo:
        case = cases[row["case_id"]]
        result = runner._grade(case, runner._answer(models[row["model"]], case, row["trial"]))
        fresh[row["request_id"]] = result
    superseded = JsonlWriter(run_dir / "superseded.jsonl")
    for row in redo:
        superseded.write(row)
    (run_dir / "tasks.jsonl").write_text(
        "".join(json.dumps(fresh.get(row["request_id"], row)) + "\n" for row in rows))
    manifest.setdefault("reruns", []).append({
        "outcome": outcome, "tasks": len(redo), "at": datetime.now(timezone.utc).isoformat(),
        "max_tool_rounds": runner.settings["max_tool_rounds"], "spent_usd": round(runner.spent, 6)})
    manifest["spent_usd"] = round(manifest.get("spent_usd", 0) + runner.spent, 6)
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return len(redo)


def response_latency(response, started: float) -> float:
    """Wall clock, unless a simulated client supplies its own number."""
    simulated = getattr(response, "latency_ms", None)
    return simulated if simulated is not None else (time.monotonic() - started) * 1000
