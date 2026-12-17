"""One JSON line per model request: the unit every summary is built from."""

import json
import threading
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from .pricing import PriceSheet, Usage
from .stats import percentile

LOG_PREFIX = "FINOPS_USAGE "  # how the agent middleware tags its log lines


@dataclass
class RequestRecord:
    ts: str
    run_id: str
    workflow: str
    model: str
    request_id: str
    outcome: str                 # ok | error | incomplete
    latency_ms: float
    input_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float | None = None
    case_id: str = ""
    trial: int = 0
    call_index: int = 0
    attempt: int = 1
    purpose: str = "workload"    # workload | judge
    error: str = ""

    @property
    def usage(self) -> Usage:
        return Usage(self.input_tokens, self.cached_input_tokens, self.cache_write_tokens,
                     self.output_tokens, self.reasoning_tokens)


class JsonlWriter:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record) -> None:
        line = json.dumps(record if isinstance(record, dict) else asdict(record))
        with self._lock, self.path.open("a") as handle:
            handle.write(line + "\n")


def read_jsonl(path: Path) -> list[dict]:
    """Reads plain JSONL, or any log stream in which usage lines carry LOG_PREFIX."""
    rows = []
    for line in Path(path).read_text().splitlines():
        if LOG_PREFIX in line:
            line = line.split(LOG_PREFIX, 1)[1]
        line = line.strip()
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def summarize(rows: list[dict], prices: PriceSheet) -> list[dict]:
    """Totals per (workflow, model). Unknown prices give cost None, never zero."""
    groups = defaultdict(list)
    for row in rows:
        if row.get("purpose", "workload") == "workload":
            groups[(row.get("workflow", ""), row.get("model", ""))].append(row)
    summaries = []
    for (workflow, model), items in sorted(groups.items()):
        usage = Usage()
        for row in items:
            usage += Usage(*(row.get(f) or 0 for f in Usage.__dataclass_fields__))
        priced = model in prices.models
        summaries.append({
            "workflow": workflow,
            "model": model,
            "requests": len({r.get("request_id") for r in items}),
            "calls": len(items),
            "errors": sum(r.get("outcome") != "ok" for r in items),
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "p50_ms": percentile([r.get("latency_ms", 0) for r in items], 50),
            "p95_ms": percentile([r.get("latency_ms", 0) for r in items], 95),
            "cost_usd": sum(prices.cost(model, Usage(*(r.get(f) or 0 for f in Usage.__dataclass_fields__)))
                            for r in items) if priced else None,
        })
    return summaries
