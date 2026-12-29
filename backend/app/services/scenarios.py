import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Scenario:
    index: int
    name: str
    body: dict[str, Any]

    @property
    def request_id(self) -> str | None:
        value = self.body.get("request_id")
        return value if isinstance(value, str) else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "request_id": self.request_id,
            "body": self.body,
        }


class ScenarioCatalog:
    def __init__(self, initial_state: dict[str, Any], scenarios: list[Scenario]) -> None:
        self.initial_state = initial_state
        self.scenarios = scenarios

    @classmethod
    def from_file(cls, path: Path) -> "ScenarioCatalog":
        data = json.loads(path.read_text(encoding="utf-8"))
        scenarios = [
            Scenario(index, item["scenario"], item["body"])
            for index, item in enumerate(data["requests"])
        ]
        return cls(data["initial_state"], scenarios)

    def get(self, index: int) -> Scenario:
        return self.scenarios[index]

    def prerequisites(self, index: int) -> list[Scenario]:
        """A repeated delivery can only be replayed after its original delivery."""
        target = self.scenarios[index]
        original = next(
            (
                s
                for s in self.scenarios[:index]
                if s.request_id and s.request_id == target.request_id
            ),
            None,
        )
        return [original] if original else []
