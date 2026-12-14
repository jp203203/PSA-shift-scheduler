from datetime import timedelta

from conftest import A, E, M, MON, make_emp, make_problem
from scheduler.constraints import employee_violations
from scheduler.models import ContractType


def kinds(problem, emp, row):
    return {v.kind for v in employee_violations(problem, emp, row)}


def test_daily_rest_evening_to_morning_violates_for_labor_code():
    emp = make_emp()
    p = make_problem([emp])
    assert "daily_rest" in kinds(p, emp, {MON: E, MON + timedelta(1): M})  # 6 h odpoczynku


def test_daily_rest_not_applied_to_civil_contract():
    emp = make_emp(contract=ContractType.CIVIL, hours=0)
    p = make_problem([emp])
    assert kinds(p, emp, {MON: E, MON + timedelta(1): M}) == set()


def test_evening_to_afternoon_ok_exactly_12h():
    emp = make_emp()
    p = make_problem([emp])
    assert kinds(p, emp, {MON: E, MON + timedelta(1): A}) == set()


def test_weekly_rest_needs_35h_block():
    emp = make_emp()
    p = make_problem([emp])
    # Pn-Pt rano + sobota popołudnie => najdłuższa przerwa < 35 h (sobota do 18:00 + niedziela = 30 h)
    row = {MON + timedelta(i): M for i in range(5)}
    row[MON + timedelta(5)] = A
    assert "weekly_rest" in kinds(p, emp, row)
    # sobota rano kończy się o 12:00 => 36 h do końca tygodnia
    row[MON + timedelta(5)] = M
    assert "weekly_rest" not in kinds(p, emp, row)


def test_weekly_hours_cap_part_time():
    emp = make_emp(contract=ContractType.PART_TIME, hours=20, cap=20)
    p = make_problem([emp])
    four = {MON + timedelta(i): M for i in range(4)}  # 24 h > 20 h
    assert "weekly_hours" in kinds(p, emp, four)


def test_shift_availability_weekday_unavailability_and_sunday():
    emp = make_emp(shifts=(M,), unavailable_weekdays=frozenset({1}))
    p = make_problem([emp])
    assert "availability" in kinds(p, emp, {MON: E})
    assert "unavailable" in kinds(p, emp, {MON + timedelta(1): M})
    assert "no_slot" in kinds(p, emp, {MON + timedelta(6): M})  # niedziela niehandlowa
