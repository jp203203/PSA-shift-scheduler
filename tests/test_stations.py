import pytest

from conftest import A, E, M, MON, make_emp, make_problem
from scheduler.evaluation import Weights, evaluate
from scheduler.models import ContractType, Schedule
from scheduler.stations import FLOOR


def civil(name, skills=()):
    return make_emp(name, ContractType.CIVIL, 0, 30, skills=skills)


def problem_with(employees, required, needs):
    """Jedna zmiana (poranna) w poniedziałek z zadanym zapotrzebowaniem."""
    from scheduler.config import Settings
    from scheduler.models import Problem, Slot
    slot = Slot(MON, M, 100, required, 10.0, 6.0, needs)
    return Problem(tuple(employees), (slot,), Settings(), 48.0)


def schedule_of(*names):
    s = Schedule()
    for n in names:
        s.assign(n, MON, M)
    return s


def test_weights_require_unqualified_penalty_below_shortage():
    with pytest.raises(ValueError):
        Weights(unqualified=1.0, shortage=1.0)
    Weights()  # domyślne wagi są poprawne


def test_unqualified_person_fills_station_when_no_one_else():
    # obsada 2: kasa 1 + hala 1; dwie osoby bez umiejętności -> jedna na kasie z karą 'unqualified'
    p = problem_with([civil("A"), civil("B")], 2, {"cashier": 1})
    ev = evaluate(p, schedule_of("A", "B"))
    assert (ev.shortage, ev.surplus, ev.unqualified) == (0, 0, 1)
    layout = ev.stations[(MON, M)]
    assert len(layout.stations["cashier"]) == 1 and len(layout.unqualified) == 1


def test_qualified_person_preferred_on_station():
    p = problem_with([civil("A", ("cashier",)), civil("B")], 2, {"cashier": 1})
    ev = evaluate(p, schedule_of("A", "B"))
    assert ev.unqualified == 0
    assert ev.stations[(MON, M)].stations["cashier"] == ["A"]


def test_unqualified_cheaper_than_empty_seat():
    w = Weights()
    p = problem_with([civil("A"), civil("B")], 2, {"cashier": 1})
    with_unq = evaluate(p, schedule_of("A", "B"), w).staffing_term
    one_person = evaluate(p, schedule_of("A"), w).staffing_term
    assert with_unq < one_person  # 0.5 < brak osoby


def test_no_double_counting_of_person_with_two_skills():
    # kasa 1 + magazyn 1 + hala 1; jedna osoba z oboma umiejętnościami + dwie bez
    p = problem_with([civil("A", ("cashier", "warehouse")), civil("B"), civil("C")], 3,
                     {"cashier": 1, "warehouse": 1})
    ev = evaluate(p, schedule_of("A", "B", "C"))
    assert ev.unqualified == 1  # A zajmuje tylko JEDNO stanowisko
    layout = ev.stations[(MON, M)]
    assert sum(len(v) for v in layout.stations.values()) == 3


def test_hard_minimum_forces_unqualified_person_onto_station():
    # kasa wymaga min. 1 osoby: jedyna (niekwalifikowana) osoba MUSI stanąć na kasie
    p = problem_with([civil("A")], 2, {"cashier": 1})
    ev = evaluate(p, schedule_of("A"))
    layout = ev.stations[(MON, M)]
    assert layout.stations["cashier"] == ["A"] and layout.unfilled == {"floor": 1}
    assert (ev.shortage, ev.unqualified) == (1, 1) and ev.is_feasible


def test_station_without_anyone_is_hard_violation():
    p = problem_with([civil("A")], 2, {"cashier": 1})
    ev = evaluate(p, Schedule())
    assert not ev.is_feasible
    assert any(v.kind == "station_minimum" for v in ev.violations)
    assert ev.hard_term == 1000 * len(ev.violations)


def test_second_person_is_soft_by_default_hard_with_full_hard_skills():
    from scheduler.config import Settings
    from scheduler.models import Problem, Slot
    slot = Slot(MON, M, 100, 2, 10.0, 6.0, {"warehouse": 2})
    one = Schedule(); one.assign("A", MON, M)
    soft = Problem((civil("A", ("warehouse",)), civil("B", ("warehouse",))), (slot,), Settings(), 48.0)
    ev = evaluate(soft, one)
    assert ev.is_feasible and ev.shortage == 1          # druga osoba: tylko kara
    hard = Problem(soft.employees, (slot,), Settings(full_hard_skills=frozenset({"warehouse"})), 48.0)
    assert not evaluate(hard, one).is_feasible          # pełny stan wymagany twardo


def test_surplus_person_goes_to_floor():
    p = problem_with([civil("A"), civil("B")], 1, {})
    ev = evaluate(p, schedule_of("A", "B"))
    assert (ev.shortage, ev.surplus, ev.unqualified) == (0, 1, 0)
