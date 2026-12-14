"""Algorytm zachłanny: najtrudniejsze zmiany pierwsze, najtańszy dopuszczalny pracownik."""
from __future__ import annotations

import time

from ..constraints import is_row_feasible
from ..evaluation import Weights, assignment_penalties, evaluate, marginal_cost
from ..models import Problem, Schedule, Slot, week_key
from .base import Scheduler, SolveResult


class GreedyScheduler(Scheduler):
    name = "greedy"

    def solve(self, problem: Problem, weights: Weights = Weights()) -> SolveResult:
        t0 = time.perf_counter()
        schedule = Schedule()
        for emp in problem.employees:
            schedule.row(emp.employee_id)

        def eligible_count(slot: Slot) -> int:
            return sum(1 for e in problem.employees
                       if e.can_work(slot.shift) and slot.date.weekday() not in e.unavailable_weekdays)

        # Kolejność: zmiany o największym stosunku zapotrzebowania do liczby chętnych
        # kandydatów (najtrudniejsze) idą pierwsze; remis: większa obsada, potem chronologia.
        elig = {s.key: eligible_count(s) for s in problem.slots}
        order = sorted(problem.slots, key=lambda s: (
            -s.required_staff / max(1, elig[s.key]), -s.required_staff, s.date, s.shift.start_hour))
        unfilled = 0
        for slot in order:
            unfilled += self._fill_slot(problem, weights, schedule, slot)
        ev = evaluate(problem, schedule, weights)
        return SolveResult(self.name, schedule, ev, time.perf_counter() - t0,
                           optimal=None, stats={"unfilled_positions": unfilled})

    # ------------------------------------------------------------------
    def _fill_slot(self, problem: Problem, w: Weights, schedule: Schedule, slot: Slot) -> int:
        chosen: list = []

        def week_hours(emp) -> float:
            wk = week_key(slot.date)
            row = schedule.row(emp.employee_id)
            return sum(problem.slot(d, s).duration_hours for d, s in row.items()
                       if week_key(d) == wk and problem.slot(d, s))

        def score(emp) -> float:
            pref, eff = assignment_penalties(problem, emp, slot)
            dcost = marginal_cost(problem, emp, slot, week_hours(emp))
            return (w.cost * dcost / problem.reference_cost
                    + (w.preference * pref + w.efficiency * eff) / problem.total_required)

        def pick(skill: str | None) -> bool:
            cands = [e for e in problem.employees
                     if e not in chosen and slot.date not in schedule.row(e.employee_id)
                     and e.can_work(slot.shift) and slot.date.weekday() not in e.unavailable_weekdays
                     and (skill is None or skill in e.additional_skills)]
            for _, _, emp in sorted((score(e), e.employee_id, e) for e in cands):
                schedule.assign(emp.employee_id, slot.date, slot.shift)
                if is_row_feasible(problem, emp, schedule.row(emp.employee_id)):
                    chosen.append(emp)
                    return True
                schedule.unassign(emp.employee_id, slot.date)
            return False

        # Najpierw stanowiska z umiejętnościami (kasa, magazyn): dla każdego miejsca wybieramy
        # osobę z tą umiejętnością (każda osoba obsadza jedno miejsce - bez podwójnego liczenia).
        # Gdy brak kwalifikowanych kandydatów, miejsce zostaje do uzupełnienia na końcu;
        # ostateczny przydział do stanowisk robi evaluate() (stations.py).
        for skill, need in sorted(slot.required_skills.items(), key=lambda kv: -kv[1]):
            for _ in range(need):
                if len(chosen) >= slot.required_staff or not pick(skill):
                    break
        while len(chosen) < slot.required_staff:
            if not pick(None):
                break
        return slot.required_staff - len(chosen)
