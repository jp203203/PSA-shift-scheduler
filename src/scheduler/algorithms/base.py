"""Wspólny interfejs algorytmów."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..evaluation import Evaluation, Weights
from ..models import Problem, Schedule


@dataclass
class SolveResult:
    algorithm: str
    schedule: Schedule
    evaluation: Evaluation
    runtime_s: float
    optimal: bool | None = None          # True tylko dla metod dokładnych, które się zakończyły
    stats: dict = field(default_factory=dict)


class Scheduler(ABC):
    name: str = "scheduler"

    @abstractmethod
    def solve(self, problem: Problem, weights: Weights = Weights()) -> SolveResult:
        ...
