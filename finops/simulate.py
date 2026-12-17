"""A fake model service, for tests and the offline demo. Its numbers are invented."""

import copy
import hashlib
import json
import random
import threading
from collections import Counter

from .client import ModelResponse
from .grading import deterministic_checks
from .pricing import PriceSheet, Usage
from .workload import ModelSpec

# Made-up models and prices, so an illustrative report can never be quoted as a finding about a real one.
DEMO_MODELS = (  # name, role, input, output (USD per 1M tokens), error rate
    ("sim-large", "baseline", 1.00, 8.00, 0.03),
    ("sim-medium", "candidate", 0.25, 2.00, 0.05),
    ("sim-small", "candidate", 0.05, 0.40, 0.14),
    ("sim-judge", "judge", 2.00, 12.00, 0.0),
)


def demo(workload) -> tuple:
    """A copy of the workload with fictional models, their price sheet and error rates."""
    fake = copy.copy(workload)
    fake.models = [ModelSpec(name=n, role=r, deployment=n, price_model=n) for n, r, *_ in DEMO_MODELS]
    prices = PriceSheet({
        "currency": "USD", "unit": "per 1M tokens", "region": "nowhere", "sku": "invented",
        "retrieved": "never (made-up prices)",
        "models": {n: {"input": i, "output": o} for n, _, i, o, _ in DEMO_MODELS},
    })
    return fake, prices, {n: rate for n, *_, rate in DEMO_MODELS}


class SimulatedClient:
    simulated = True

    def __init__(self, workload, error_rates: dict | None = None, seed: int = 1):
        self.workload, self.seed = workload, seed
        self.error_rates = error_rates or {}
        self._seen = Counter()
        self._lock = threading.Lock()

    def _rng(self, *key) -> random.Random:
        with self._lock:
            self._seen[key] += 1
            count = self._seen[key]
        digest = hashlib.sha256(repr((self.seed, key, count)).encode()).digest()
        return random.Random(digest)

    def _response(self, rng, output, prompt_chars, out_tokens) -> ModelResponse:
        response = ModelResponse(output=output, usage=Usage(input_tokens=prompt_chars // 4, output_tokens=out_tokens))
        response.latency_ms = 500 + out_tokens * 4 + rng.random() * 800
        return response

    def create(self, model, *, instructions, input, tools=None, max_output_tokens=None, context=None):
        rng = self._rng(model.name, context["id"], bool(tools), len(input))
        size = len(instructions) + len(json.dumps(input))
        if tools and len(input) == 1:
            call = {"type": "function_call", "name": tools[0]["name"], "call_id": "call_1",
                    "arguments": json.dumps({"query": context["question"]})}
            return self._response(rng, [call], size, rng.randint(40, 90))
        if model.role == "judge":
            text = self._judge(context)
        else:
            text = self._answer(context, rng.random() >= self.error_rates.get(model.name, 0.05))
        message = {"type": "message", "content": [{"type": "output_text", "text": text}]}
        return self._response(rng, [message], size, rng.randint(120, 420))

    def _answer(self, case, correct: bool) -> str:
        phrase = self.workload.refusal_phrase
        if case["expect"] == "refuse":
            return phrase if correct else "The usual value is 42, check with your lead."
        if not correct:
            return phrase
        facts = "; ".join(group[0] for group in case["facts"])
        links = " ".join(f"[{s}](https://storage.example/docs/{s})" for s in case["sources"])
        return f"Simulated answer: {facts}. Sources: {links}"

    def _judge(self, case) -> str:
        checks = deterministic_checks(case, case["answer_under_test"], self.workload.refusal_phrase)
        declined = checks["refusal_phrase"]
        if case["expect"] == "refuse":
            correct, unsupported = declined, not declined
        else:
            correct, unsupported = checks["facts_matched"] == checks["facts_total"], False
        return json.dumps({"correct": correct, "declined": declined,
                           "material_unsupported": unsupported, "minor_unsupported": False,
                           "reason": "simulated"})
