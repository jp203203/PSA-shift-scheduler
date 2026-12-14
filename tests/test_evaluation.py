import pytest

from conftest import A, E, M, MON, make_emp, make_problem
from scheduler.evaluation import Weights, evaluate
from scheduler.models import Schedule


def test_empty_schedule_is_all_shortage(small_problem):
    ev = evaluate(small_problem, Schedule())
    assert ev.shortage == sum(s.required_staff for s in small_problem.slots)
    assert ev.surplus == 0 and ev.unqualified == 0
    # pusta zmiana nie ma kasjera => naruszenie twardego minimum na KAŻDEJ zmianie
    assert len(ev.violations) == len(small_problem.slots) and not ev.is_feasible


def test_surplus_and_cost():
    emp1, emp2 = make_emp("E1"), make_emp("E2")
    p = make_problem([emp1, emp2], days=1)
    s = Schedule()
    s.assign("E1", MON, M)
    s.assign("E2", MON, M)
    ev = evaluate(p, s)
    assert ev.surplus == 1 and ev.shortage == 2  # M: 2 vs 1 wymagane; A, E puste
    assert ev.wage_cost_pln == pytest.approx(2 * 10.0 * 6 * 1.2048)


def test_hard_violation_is_penalised():
    emp = make_emp()
    p = make_problem([emp], days=2)
    s = Schedule()
    s.assign("E", MON, E)
    s.assign("E", MON.replace(day=4), M)
    ev = evaluate(p, s, Weights(hard_violation=1000))
    assert not ev.is_feasible and ev.hard_term == 1000


def test_better_performer_in_peak_has_lower_efficiency_penalty():
    from scheduler.models import ContractType, Employee
    strong = Employee("S", ContractType.CIVIL, 0, 24, 1.0, frozenset(), {M: 90.0}, frozenset({M}))
    weak = Employee("W", ContractType.CIVIL, 0, 24, 1.0, frozenset(), {M: 10.0}, frozenset({M}))
    p = make_problem([strong, weak], days=1)
    a, b = Schedule(), Schedule()
    a.assign("S", MON, M)
    b.assign("W", MON, M)
    assert evaluate(p, a).efficiency_penalty < evaluate(p, b).efficiency_penalty
