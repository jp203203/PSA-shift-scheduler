"""Funkcja oceny grafiku (minimalizowana). Szczegóły i uzasadnienie: docs/analiza_i_funkcja_oceny.md

    F = w_c * Koszt/K_ref + w_s * Obsada/ΣR + w_p * Preferencje/ΣR + w_e * Wydajność/ΣR
        + w_h * LiczbaNaruszeńTwardych

Obsada = shortage·(nieobsadzone miejsca na stanowiskach) + surplus·(nadmiar)
         + unqualified·(osoby bez wymaganej umiejętności na stanowisku), przy czym przydział do
stanowisk (kasa/magazyn/hala) jest wyznaczany optymalnie - patrz stations.py.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Mapping, NamedTuple

from .constraints import Violation, schedule_violations
from .models import Employee, Problem, Schedule, Slot, week_key
from .stations import get_assigner


@dataclass(frozen=True)
class Weights:
    cost: float = 1.0
    staffing: float = 5.0          # brak obsady ma być dużo droższy niż oszczędność na płacy
    preference: float = 0.5
    efficiency: float = 1.0
    hard_violation: float = 10000.0
    # wagi wewnątrz składnika obsady
    shortage: float = 1.0          # nieobsadzone miejsce na stanowisku
    surplus: float = 0.75          # nadmiarowa osoba
    unqualified: float = 0.5       # osoba bez umiejętności na stanowisku, które jej wymaga

    def __post_init__(self) -> None:
        # Wymóg: obsadzenie stanowiska osobą bez umiejętności jest mniej złe niż jego puste miejsce.
        if not self.unqualified < self.shortage:
            raise ValueError("Kara 'unqualified' musi być mniejsza niż 'shortage'.")


@dataclass
class Evaluation:
    total: float
    cost_term: float
    staffing_term: float
    preference_term: float
    efficiency_term: float
    hard_term: float
    wage_cost_pln: float
    underuse_cost_pln: float
    shortage: int          # nieobsadzone miejsca na stanowiskach
    surplus: int
    unqualified: int       # osoby bez wymaganej umiejętności na stanowisku
    preference_penalty: float
    efficiency_penalty: float
    violations: tuple = ()
    stations: dict = field(default_factory=dict)   # (data, zmiana) -> StationLayout

    @property
    def total_cost_pln(self) -> float:
        return self.wage_cost_pln + self.underuse_cost_pln

    @property
    def is_feasible(self) -> bool:
        return not self.violations


class RowComponents(NamedTuple):
    wage_cost: float
    underuse_cost: float
    preference: float
    efficiency: float
    slot_indices: tuple


def assignment_penalties(problem: Problem, emp: Employee, slot: Slot) -> tuple:
    """(preferencje, wydajność) dla pojedynczego przypisania."""
    pref = 0.0
    if emp.preferred_shifts and slot.shift not in emp.preferred_shifts:
        pref += 1.0
    if slot.date.weekday() in emp.preferred_days_off:
        pref += 1.0
    perf = emp.performance.get(slot.shift, 0.0)
    eff = slot.footfall / problem.max_footfall * (1.0 - perf / problem.max_interaction)
    return pref, eff


def slot_wage_cost(problem: Problem, emp: Employee, slot: Slot) -> float:
    return slot.wage_pln * slot.duration_hours * emp.rate_factor * problem.cost_factor(emp)


def row_components(problem: Problem, emp: Employee, row: Mapping) -> RowComponents:
    """Składniki oceny zależne wyłącznie od wiersza jednego pracownika."""
    wage = pref = eff = 0.0
    idx = []
    hours_by_week: dict = defaultdict(float)
    for d, shift in row.items():
        i = problem.slot_index.get((d, shift))
        if i is None:
            continue
        slot = problem.slots[i]
        wage += slot_wage_cost(problem, emp, slot)
        p, e = assignment_penalties(problem, emp, slot)
        pref += p
        eff += e
        idx.append(i)
        hours_by_week[week_key(d)] += slot.duration_hours
    underuse = 0.0
    if emp.labor_code:  # etat jest płatny także za niewykorzystane godziny
        rate = problem.base_rate[emp.employee_id] * problem.cost_factor(emp)
        for wk in problem.weeks:
            gap = problem.weekly_target_hours(emp, wk) - hours_by_week.get(wk, 0.0)
            underuse += max(0.0, gap) * rate
    return RowComponents(wage, underuse, pref, eff, tuple(idx))


def marginal_cost(problem: Problem, emp: Employee, slot: Slot, week_hours_before: float) -> float:
    """Przyrost kosztu po dodaniu zmiany (dla zachłannego). Godziny w ramach etatu
    zmniejszają „niewykorzystany etat”, więc netto nic nie kosztują."""
    cost = slot_wage_cost(problem, emp, slot)
    if emp.labor_code:
        gap = max(0.0, problem.weekly_target_hours(emp, week_key(slot.date)) - week_hours_before)
        cost -= min(slot.duration_hours, gap) * problem.base_rate[emp.employee_id] * problem.cost_factor(emp)
    return cost


def staffing_stats(problem: Problem, assigner, sig_counts: list) -> tuple:
    """(nieobsadzone miejsca, nadmiar, osoby bez umiejętności, stanowiska poniżej twardego minimum)
    po optymalnym przydziale do stanowisk na każdej zmianie.
    `sig_counts[i]` = liczności sygnatur umiejętności obsady zmiany i."""
    unfilled = surplus = unq = missing = 0
    for i in range(len(problem.slots)):
        parts = assigner.parts(i, tuple(sig_counts[i]))
        unfilled += parts.unfilled
        surplus += parts.surplus
        unq += parts.unqualified
        missing += parts.missing
    return unfilled, surplus, unq, missing


def combine(
    problem: Problem, w: Weights, wage_cost: float, underuse_cost: float, preference: float,
    efficiency: float, shortage: int, surplus: int, unqualified: int, violations: tuple = (),
    extra_hard: int = 0,
) -> Evaluation:
    cost_term = w.cost * (wage_cost + underuse_cost) / problem.reference_cost
    staffing_raw = w.shortage * shortage + w.surplus * surplus + w.unqualified * unqualified
    staffing_term = w.staffing * staffing_raw / problem.total_required
    pref_term = w.preference * preference / problem.total_required
    eff_term = w.efficiency * efficiency / problem.total_required
    hard_term = w.hard_violation * (len(violations) + extra_hard)
    return Evaluation(
        total=cost_term + staffing_term + pref_term + eff_term + hard_term,
        cost_term=cost_term, staffing_term=staffing_term, preference_term=pref_term,
        efficiency_term=eff_term, hard_term=hard_term, wage_cost_pln=wage_cost,
        underuse_cost_pln=underuse_cost, shortage=shortage, surplus=surplus,
        unqualified=unqualified, preference_penalty=preference,
        efficiency_penalty=efficiency, violations=tuple(violations),
    )


def evaluate(problem: Problem, schedule: Schedule, weights: Weights = Weights()) -> Evaluation:
    assigner = get_assigner(problem, weights)
    n_slots = len(problem.slots)
    sig_counts = [[0] * assigner.n_sig for _ in range(n_slots)]
    members = [[] for _ in range(n_slots)]
    wage = under = pref = eff = 0.0
    for emp in problem.employees:
        comp = row_components(problem, emp, schedule.row(emp.employee_id))
        wage += comp.wage_cost
        under += comp.underuse_cost
        pref += comp.preference
        eff += comp.efficiency
        for i in comp.slot_indices:
            sig_counts[i][assigner.sig_index[emp.employee_id]] += 1
            members[i].append(emp.employee_id)
    shortage, surplus, unq, _ = staffing_stats(problem, assigner, sig_counts)
    stations = {problem.slots[i].key: assigner.materialize(i, sorted(members[i]))
                for i in range(n_slots)}
    violations = list(schedule_violations(problem, schedule))
    for (d, shift), layout in stations.items():   # twarde minima obsady stanowisk
        for station in layout.below_minimum:
            violations.append(Violation("-", "station_minimum",
                                        f"{d} {shift.label}: brak wymaganej osoby na stanowisku '{station}'"))
    ev = combine(problem, weights, wage, under, pref, eff, shortage, surplus, unq, tuple(violations))
    ev.stations = stations
    return ev
