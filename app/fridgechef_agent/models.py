from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Task:
    id: str
    tool: str
    instruction: str
    arguments: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"
    result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Plan:
    goal: str
    tasks: list[Task]
    rationale: str = ""
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "rationale": self.rationale,
            "version": self.version,
            "tasks": [task.to_dict() for task in self.tasks],
        }


@dataclass
class Reflection:
    complete: bool
    needs_replan: bool
    reason: str
    missing_information: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

