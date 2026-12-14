"""Ograniczenia twarde: kompetencje, dostępność, limity godzin, odpoczynki z Kodeksu pracy.

Wszystkie ograniczenia są MONOTONICZNE: dodanie kolejnej zmiany do wiersza pracownika
nigdy nie naprawia naruszenia. Dzięki temu algorytmy mogą sprawdzać wiersz częściowy
(przycinanie w przeglądzie zupełnym, kontrola przyrostowa w zachłannym).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Mapping

from .models import Employee, Problem, Schedule, ShiftType


@dataclass(frozen=True)
class Violation:
    employee_id: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.kind}] {self.employee_id}: {self.detail}"


def _hours(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 3600.0


def employee_violations(
    problem: Problem, emp: Employee, row: Mapping[date, ShiftType], first_only: bool = False
) -> list:
    """Zwraca listę naruszeń twardych dla jednego pracownika (pusta = wiersz dopuszczalny)."""
    out: list = []

    def add(kind: str, detail: str) -> bool:
        out.append(Violation(emp.employee_id, kind, detail))
        return first_only

    intervals = []  # (start, end)
    hours_by_week: dict = defaultdict(float)
    for d, shift in sorted(row.items()):
        slot = problem.slot(d, shift)
        if slot is None:
            if add("no_slot", f"{d} {shift.label}: brak takiej zmiany (dzień niehandlowy/poza horyzontem)"):
                return out
            continue
        if not emp.can_work(shift):
            if add("availability", f"{d}: pracownik niedostępny na zmianie {shift.label}"):
                return out
        if d.weekday() in emp.unavailable_weekdays:
            if add("unavailable", f"{d}: pracownik niedostępny w ten dzień tygodnia"):
                return out
        intervals.append((slot.start, slot.end))
        iso = d.isocalendar()
        hours_by_week[(iso.year, iso.week)] += slot.duration_hours

    cap = problem.weekly_hour_cap(emp)
    for wk, h in hours_by_week.items():
        if h > cap + 1e-9:
            if add("weekly_hours", f"tydzień {wk[0]}-W{wk[1]:02d}: {h:g} h > limit {cap:g} h"):
                return out

    if not emp.labor_code:
        return out  # umowa zlecenie: odpoczynki Kodeksu pracy nie obowiązują

    # Odpoczynek dobowy (art. 132 KP): >= 11 h między kolejnymi zmianami.
    min_daily = problem.settings.daily_rest_hours
    for (s1, e1), (s2, e2) in zip(intervals, intervals[1:]):
        gap = _hours(e1, s2)
        if gap < min_daily - 1e-9:
            if add("daily_rest", f"odpoczynek {gap:g} h < {min_daily:g} h (koniec {e1:%d.%m %H:%M}, start {s2:%d.%m %H:%M})"):
                return out

    # Odpoczynek tygodniowy (art. 133 KP): w każdym tygodniu (pn-nd) co najmniej
    # 35 h nieprzerwanego odpoczynku. Luka musi mieścić się W TYM tygodniu (ostrzejsza
    # interpretacja: luka przechodząca przez granicę tygodnia nie jest łączona).
    min_weekly = problem.settings.weekly_rest_hours
    for wk in hours_by_week:
        monday = date.fromisocalendar(wk[0], wk[1], 1)
        w_start = datetime.combine(monday, time())
        w_end = w_start + timedelta(days=7)
        clipped = sorted(
            (max(s, w_start), min(e, w_end)) for s, e in intervals if s < w_end and e > w_start
        )
        cursor, best_gap = w_start, 0.0
        for s, e in clipped:
            best_gap = max(best_gap, _hours(cursor, s))
            cursor = max(cursor, e)
        best_gap = max(best_gap, _hours(cursor, w_end))
        if best_gap < min_weekly - 1e-9:
            if add("weekly_rest", f"tydzień {wk[0]}-W{wk[1]:02d}: najdłuższy odpoczynek {best_gap:g} h < {min_weekly:g} h"):
                return out
    return out


def is_row_feasible(problem: Problem, emp: Employee, row: Mapping[date, ShiftType]) -> bool:
    return not employee_violations(problem, emp, row, first_only=True)


def schedule_violations(problem: Problem, schedule: Schedule) -> list:
    out: list = []
    for emp in problem.employees:
        out.extend(employee_violations(problem, emp, schedule.row(emp.employee_id)))
    known = set(problem.employee_by_id)
    for emp_id in {e for e, _, _ in schedule.items()} - known:
        out.append(Violation(emp_id, "unknown_employee", "pracownik spoza listy"))
    return out
