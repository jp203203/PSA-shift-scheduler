import pytest

from conftest import make_problem, make_emp
from scheduler.algorithms import BruteForceScheduler, GreedyScheduler
from scheduler.evaluation import evaluate
from scheduler.models import ContractType


def test_greedy_is_feasible(small_problem):
    res = GreedyScheduler().solve(small_problem)
    assert res.evaluation.is_feasible


def test_brute_force_not_worse_than_greedy(small_problem):
    g = GreedyScheduler().solve(small_problem)
    b = BruteForceScheduler().solve(small_problem)
    assert b.optimal and b.evaluation.is_feasible
    assert b.evaluation.total <= g.evaluation.total + 1e-9


def test_pruned_equals_exhaustive(small_problem):
    full = BruteForceScheduler(prune=False).solve(small_problem)
    pruned = BruteForceScheduler(prune=True).solve(small_problem)
    assert pruned.evaluation.total == pytest.approx(full.evaluation.total)
    assert full.stats["leaves"] == full.stats["search_space"]  # naprawdę wszystkie kombinacje


def test_reported_score_matches_independent_evaluation(small_problem):
    b = BruteForceScheduler(prune=False).solve(small_problem)
    assert b.evaluation.total == pytest.approx(evaluate(small_problem, b.schedule).total)


def test_full_dataset_greedy_has_no_hard_violations():
    from pathlib import Path
    from scheduler.data_loader import load_problem
    root = Path(__file__).resolve().parents[1] / "data" / "processed"
    if not (root / "employees.csv").exists():
        pytest.skip("brak danych przetworzonych")
    p = load_problem(root / "employees.csv", root / "footfall.csv")
    assert GreedyScheduler().solve(p).evaluation.is_feasible


def test_pruned_equals_exhaustive_with_station_requirements():
    emps = [make_emp("E1", skills=("cashier", "warehouse")), make_emp("E2", skills=("cashier",)),
            make_emp("E3", ContractType.CIVIL, 0, 24, skills=()),
            make_emp("E4", ContractType.PART_TIME, 20, 20, skills=("warehouse",))]
    p = make_problem(emps, days=2, required=2, cashier=1)
    full = BruteForceScheduler(prune=False, max_combinations=10**9).solve(p)
    pruned = BruteForceScheduler(prune=True).solve(p)
    assert pruned.evaluation.total == pytest.approx(full.evaluation.total)
