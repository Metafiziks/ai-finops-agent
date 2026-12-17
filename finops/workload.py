"""A workload is a prompt, a retrieval tool over some documents, and eval cases."""

import json
import math
import re
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MAX_DOCUMENT_CHARS = 6000  # same bound as the agent's search_evidence.py
DOC_URL_ROOT = "https://storage.example/docs"


@dataclass(frozen=True)
class ModelSpec:
    name: str
    role: str
    deployment: str
    version: str = ""
    retires: str = ""
    reasoning: bool = False
    reasoning_effort: str = ""
    capacity: int = 50
    price_model: str = ""


@dataclass(frozen=True)
class Document:
    path: str  # relative, e.g. safety/lockout_tagout_procedure.txt
    text: str

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def url(self) -> str:
        return f"{DOC_URL_ROOT}/{self.path}"


def _words(text: str) -> list[str]:
    return [w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower())]


class Workload:
    def __init__(self, root: Path, config: dict):
        self.root = root
        self.config = config
        self.name = config["name"]
        self.refusal_phrase = config["refusal_phrase"]
        snapshot = root / config["snapshot"]
        self.snapshot_instructions = (snapshot / "instructions.txt").read_text()
        self.instructions = self.snapshot_instructions
        self.prompt_label = "snapshot"
        docs_dir = snapshot / "docs"
        self.documents = [
            Document(p.relative_to(docs_dir).as_posix(), p.read_text())
            for p in sorted(docs_dir.rglob("*.txt"))
        ]
        self.cases = load_cases(root / config["cases"])
        self.models = [
            ModelSpec(deployment=m.get("deployment", m["name"]), price_model=m.get("price_model", m["name"]),
                      **{k: v for k, v in m.items() if k not in {"deployment", "price_model"}})
            for m in config["model"]
        ]
        self.quality = config["quality"]
        self.run = config["run"]
        self.target = config.get("target", {})

    @classmethod
    def load(cls, path: str | Path) -> "Workload":
        path = Path(path)
        if path.is_dir():
            path = path / "workload.toml"
        return cls(path.parent, tomllib.loads(path.read_text()))

    def by_role(self, role: str) -> list[ModelSpec]:
        return [m for m in self.models if m.role == role]

    @property
    def baseline(self) -> ModelSpec:
        (model,) = self.by_role("baseline")
        return model

    @property
    def judge(self) -> ModelSpec | None:
        judges = self.by_role("judge")
        return judges[0] if judges else None

    def use_instructions(self, path: str | Path) -> None:
        """Test a different prompt against the same cases."""
        self.instructions = Path(path).read_text()
        self.prompt_label = Path(path).stem

    def tool_schema(self) -> dict:
        tool = self.config["tool"]
        return {
            "type": "function",
            "name": tool["name"],
            "description": tool["description"],
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "The search query."}},
                "required": ["query"],
                "additionalProperties": False,
            },
        }

    def search(self, query: str) -> str:
        """Local BM25 stand-in for Azure AI Search, formatted like the agent's tool output."""
        docs = [Counter(_words(d.name + " " + d.text)) for d in self.documents]
        average = sum(sum(d.values()) for d in docs) / len(docs)
        scores = []
        for index, counts in enumerate(docs):
            length = sum(counts.values())
            score = 0.0
            for term in set(_words(query)):
                matching = sum(1 for d in docs if term in d)
                if not matching:
                    continue
                idf = math.log(1 + (len(docs) - matching + 0.5) / (matching + 0.5))
                tf = counts[term]
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / average))
            scores.append((-score, index))
        top = [self.documents[i] for _, i in sorted(scores)[: self.config["tool"]["top_k"]]]
        return "\n\n---\n\n".join(f"[{d.name}]({d.url})\n{d.text[:MAX_DOCUMENT_CHARS]}" for d in top)


def load_cases(path: Path) -> list[dict]:
    cases = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    seen = set()
    for case in cases:
        missing = {"id", "workflow", "difficulty", "expect", "question"} - case.keys()
        if missing:
            raise ValueError(f"Case {case.get('id')!r} is missing {sorted(missing)}")
        if case["id"] in seen:
            raise ValueError(f"Duplicate case id {case['id']!r}")
        seen.add(case["id"])
        if case["expect"] not in {"answer", "refuse"}:
            raise ValueError(f"Case {case['id']}: expect must be 'answer' or 'refuse'")
        if case["expect"] == "answer" and not (case.get("facts") and case.get("sources")):
            raise ValueError(f"Case {case['id']}: answer cases need facts and sources")
        for pattern in case.get("forbidden", []):
            re.compile(pattern)
    return cases
