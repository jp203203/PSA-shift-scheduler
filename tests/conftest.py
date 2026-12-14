from datetime import date, timedelta

import pytest

from scheduler.config import Settings
from scheduler.models import ContractType, Employee, Problem, ShiftType, Slot

M, A, E = ShiftType.MORNING, ShiftType.AFTERNOON, ShiftType.EVENING
MON = date(2025, 11, 3)  # poniedziałek


def make_emp(name="E", contract=ContractType.FULL_TIME, hours=40, cap=40, shifts=(M, A, E),
             skills=("cashier",), **kw):
    return Employee(name, contract, hours, cap, 1.0, frozenset(skills),
                    {s: 50.0 for s in (M, A, E)}, frozenset(shifts), **kw)


def make_problem(employees, days=6, required=1, start=MON, cashier=0):
    slots = []
    for k in range(days):
        d = start + timedelta(days=k)
        if d.weekday() == 6:
            continue
        for s in (M, A, E):
            slots.append(Slot(d, s, 100, required, 10.0, 6.0, {"cashier": cashier} if cashier else {}))
    return Problem(tuple(employees), tuple(slots), Settings(), 48.0)


@pytest.fixture
def small_problem():
    emps = [make_emp("E1"), make_emp("E2", ContractType.PART_TIME, 20, 20),
            make_emp("E3", ContractType.CIVIL, 0, 24, skills=())]
    return make_problem(emps, days=3, cashier=1)
