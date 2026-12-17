"""List prices, per 1M tokens, from the public Azure Retail Prices API."""

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

RETAIL_API = "https://prices.azure.com/api/retail/prices"
RATE_KEYS = ("input", "cached_input", "cache_write", "output")


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0          # includes cached and cache-write tokens
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0         # includes reasoning tokens
    reasoning_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(*(getattr(self, f) + getattr(other, f) for f in self.__dataclass_fields__))


class PriceSheet:
    def __init__(self, data: dict):
        self.data = data
        self.models = data["models"]
        self.retrieved = data["retrieved"]
        self.region = data["region"]

    @classmethod
    def load(cls, path: Path) -> "PriceSheet":
        return cls(json.loads(Path(path).read_text()))

    def cost(self, model: str, usage: Usage) -> float:
        if model not in self.models:
            raise KeyError(f"No price for model {model!r} in the price sheet")
        rate = self.models[model]
        cached = min(usage.cached_input_tokens, usage.input_tokens)
        written = min(usage.cache_write_tokens, usage.input_tokens - cached)
        cached_rate = rate.get("cached_input")
        write_rate = rate.get("cache_write")
        total = (
            (usage.input_tokens - cached - written) * rate["input"]
            + cached * (rate["input"] if cached_rate is None else cached_rate)
            + written * (rate["input"] if write_rate is None else write_rate)
            + usage.output_tokens * rate["output"]
        )
        return total / 1_000_000


def _fetch(meter: str, region: str) -> float:
    escaped = meter.replace("'", "''")
    query = urllib.parse.urlencode({"$filter": (
        f"serviceName eq 'Foundry Models' and armRegionName eq '{region}' "
        f"and priceType eq 'Consumption' and meterName eq '{escaped}'"
    )})
    with urllib.request.urlopen(f"{RETAIL_API}?{query}", timeout=60) as response:
        items = json.load(response)["Items"]
    if not items:
        raise ValueError(f"Meter not found in {region}: {meter}")
    item = items[0]
    per_million = {"1M": 1.0, "1K": 1000.0}[item["unitOfMeasure"]]
    return round(item["retailPrice"] * per_million, 6)


def refresh(path: Path, fetch=_fetch) -> list[str]:
    """Re-read every meter named in the sheet. Returns a description of what changed."""
    data = json.loads(Path(path).read_text())
    changes = []
    for model, rate in data["models"].items():
        for key in RATE_KEYS:
            meter = rate.get("meters", {}).get(key)
            if not meter:
                continue
            value = fetch(meter, data["region"])
            if value != rate.get(key):
                changes.append(f"{model} {key}: {rate.get(key)} -> {value}")
                rate[key] = value
    data["retrieved"] = date.today().isoformat()
    Path(path).write_text(json.dumps(data, indent=2) + "\n")
    return changes
