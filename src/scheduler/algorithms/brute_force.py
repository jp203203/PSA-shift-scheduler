"""Przegląd zupełny (dokładny) dla małych instancji.

Zasada: ograniczenia twarde dotyczą pojedynczych pracowników, więc najpierw wyliczamy
WSZYSTKIE dopuszczalne wiersze (ciągi: wolne/R/P/W na kolejne dni) dla każdego pracownika,
a następnie przeszukujemy ich iloczyn kartezjański (DFS). Przydział do stanowisk na każdej
zmianie jest rozwiązywany dokładnie (stations.py), więc wynik jest optymalny również względem
stanowisk. Przy prune=True stosujemy odcięcia (branch & bound) z poprawnym dolnym
ograniczeniem - wynik pozostaje optymalny. Przy prune=False wykonywany jest czysty przegląd
wszystkich kombinacji.
"""
from __future__ import annotations

import time
from math import prod

from ..constraints import is_row_feasible
from ..evaluation import Weights, combine, evaluate, row_components, staffing_stats
from ..models import Employee, Problem, Schedule
from ..stations import get_assigner
from .base import Scheduler, SolveResult
from .greedy import GreedyScheduler


class SearchSpaceTooLarge(RuntimeError):
    pass


class _TimeUp(Exception):
    pass


def enumerate_feasible_rows(problem: Problem, emp: Employee, max_rows: int) -> list:
    """Lista (przypisania, składniki) wszystkich dopuszczalnych wierszy pracownika."""
    options = []
    for d in problem.dates:
        opts = [None]
        if d.weekday() not in emp.unavailable_weekdays:
            opts += [s.shift for s in problem.slots_by_date[d] if emp.can_work(s.shift)]
        options.append((d, opts))
    rows: list = []
    cur: dict = {}

    def rec(i: int) -> None:
        if i == len(options):
            rows.append((tuple(cur.items()), row_components(problem, emp, cur)))
            if len(rows) > max_rows:
                raise SearchSpaceTooLarge(
                    f"{emp.employee_id}: > {max_rows} dopuszczalnych wierszy - skróć horyzont.")
            return
        d, opts = options[i]
        for opt in opts:
            if opt is None:
                rec(i + 1)
            else:
                cur[d] = opt
                if is_row_feasible(problem, emp, cur):
                    rec(i + 1)
                del cur[d]

    rec(0)
    return rows


class BruteForceScheduler(Scheduler):
    name = "brute-force"

    def __init__(self, prune: bool = True, max_combinations: int = 5_000_000,
                 max_rows_per_employee: int = 50_000, time_limit_s: float | None = None,
                 warm_start: bool = True):
        self.prune, self.max_combinations = prune, max_combinations
        self.max_rows, self.time_limit_s, self.warm_start = max_rows_per_employee, time_limit_s, warm_start

    def solve(self, problem: Problem, weights: Weights = Weights()) -> SolveResult:
        t0 = time.perf_counter()
        emps = problem.employees
        rows = [enumerate_feasible_rows(problem, e, self.max_rows) for e in emps]
        space = prod(len(r) for r in rows)
        if not self.prune and space > self.max_combinations:
            raise SearchSpaceTooLarge(
                f"Przestrzeń przeszukiwania: {space:,} kombinacji > limit {self.max_combinations:,}. "
                "Zmniejsz instancję albo włącz prune=True.")
        S = len(problem.slots)
        assigner = get_assigner(problem, weights)
        sig_of = [assigner.sig_index[e.employee_id] for e in emps]

        # pot[i][s]: ilu pracowników o indeksie >= i może jeszcze obsadzić slot s
        pot = [[0] * S for _ in range(len(emps) + 1)]
        for i in range(len(emps) - 1, -1, -1):
            can = set()
            for assign, comp in rows[i]:
                can.update(comp.slot_indices)
            pot[i] = [pot[i + 1][s] + (1 if s in can else 0) for s in range(S)]
        # potS[k][i][s]: j.w. dla umiejętności k (ilu może jeszcze obsadzić slot s z umiejętnością k)
        potS = {k: [[0] * S for _ in range(len(emps) + 1)] for k in problem.skills}
        for k in problem.skills:
            for i in range(len(emps) - 1, -1, -1):
                can = set()
                if k in emps[i].additional_skills:
                    for assign, comp in rows[i]:
                        can.update(comp.slot_indices)
                potS[k][i] = [potS[k][i + 1][s] + (1 if s in can else 0) for s in range(S)]
        slot_needs = [list(sl.required_skills.items()) for sl in problem.slots]

        # min_sep[i]: minimalny ważony koszt cząstkowy (płace+niewykorzystany etat+preferencje+
        # wydajność) pracowników i..N-1 - każdy musi wybrać jakiś wiersz, więc to dolne ograniczenie.
        def sep(c) -> float:
            return (weights.cost * (c.wage_cost + c.underuse_cost) / problem.reference_cost
                    + (weights.preference * c.preference + weights.efficiency * c.efficiency)
                    / problem.total_required)

        min_sep = [0.0] * (len(emps) + 1)
        for i in range(len(emps) - 1, -1, -1):
            min_sep[i] = min_sep[i + 1] + min(sep(c) for _, c in rows[i])

        best_total, best_choice, warm = float("inf"), None, None
        if self.prune and self.warm_start:
            warm = GreedyScheduler().solve(problem, weights)
            best_total = warm.evaluation.total + 1e-9

        counts = [0] * S
        sig_counts = [[0] * assigner.n_sig for _ in range(S)]
        skill_counts = {k: [0] * S for k in problem.skills}
        req = [s.required_staff for s in problem.slots]
        gap_w = min(weights.unqualified, weights.shortage)
        slot_min_total = [sum(m.values()) for m in assigner.slot_mins]  # twarde minima obsady
        stats = {"search_space": space, "nodes": 0, "leaves": 0, "pruned": 0,
                 "rows_per_employee": [len(r) for r in rows]}
        deadline = None if self.time_limit_s is None else t0 + self.time_limit_s
        choice: list = [None] * len(emps)

        def apply(i: int, comp, sign: int) -> None:
            for s in comp.slot_indices:
                counts[s] += sign
                sig_counts[s][sig_of[i]] += sign
                for k in emps[i].additional_skills:
                    if k in skill_counts:
                        skill_counts[k][s] += sign

        def hard_lower_bound(i: int) -> int:
            """Min. liczba stanowisk poniżej twardego minimum: łączny twardy minimalny stan
            zmiany nie może przekroczyć liczby osób (obecnych + jeszcze możliwych)."""
            return sum(max(0, slot_min_total[s] - counts[s] - pot[i][s]) for s in range(S))

        def staffing_lower_bound(i: int) -> float:
            """Dolne ograniczenie kosztu obsady (surowe, przed wagą w_s): na każdej zmianie
            max( shortage·min. braki obsady , min(unqualified, shortage)·miejsca, których nie
            da się już obsadzić osobą z umiejętnością ) - oba składniki ograniczają ten sam koszt."""
            raw = 0.0
            for s in range(S):
                short = max(0, req[s] - counts[s] - pot[i][s])
                gap = sum(max(0, v - skill_counts[k][s] - potS[k][i][s]) for k, v in slot_needs[s])
                raw += max(weights.shortage * short, gap_w * gap)
            return raw

        def dfs(i: int, wage: float, under: float, pref: float, eff: float) -> None:
            nonlocal best_total, best_choice
            stats["nodes"] += 1
            if deadline is not None and stats["nodes"] % 2048 == 0 and time.perf_counter() > deadline:
                raise _TimeUp
            if i == len(emps):
                stats["leaves"] += 1
                sh, su, uq, miss = staffing_stats(problem, assigner, sig_counts)
                total = combine(problem, weights, wage, under, pref, eff, sh, su, uq,
                                extra_hard=miss).total
                if total < best_total:
                    best_total, best_choice = total, list(choice)
                return
            if self.prune:
                lb = (combine(problem, weights, wage, under, pref, eff, 0, 0, 0).total
                      + weights.staffing * staffing_lower_bound(i) / problem.total_required
                      + weights.hard_violation * hard_lower_bound(i)
                      + min_sep[i])
                if lb >= best_total:
                    stats["pruned"] += 1
                    return
            for ridx, (assign, comp) in enumerate(rows[i]):
                apply(i, comp, +1)
                choice[i] = ridx
                dfs(i + 1, wage + comp.wage_cost, under + comp.underuse_cost,
                    pref + comp.preference, eff + comp.efficiency)
                apply(i, comp, -1)

        finished = True
        try:
            dfs(0, 0.0, 0.0, 0.0, 0.0)
        except _TimeUp:
            finished = False

        if best_choice is None:
            if warm is None:  # brak jakiegokolwiek rozwiązania w limicie czasu
                raise SearchSpaceTooLarge("Nie znaleziono rozwiązania w limicie czasu.")
            schedule = warm.schedule  # zachłanny okazał się optymalny (lub najlepszy znaleziony)
        else:
            schedule = Schedule()
            for emp, idx, r in zip(emps, best_choice, rows):
                for d, shift in r[idx][0]:
                    schedule.assign(emp.employee_id, d, shift)
        for e in emps:
            schedule.row(e.employee_id)
        stats["warm_start_total"] = None if warm is None else warm.evaluation.total
        return SolveResult(self.name, schedule, evaluate(problem, schedule, weights),
                           time.perf_counter() - t0, optimal=finished, stats=stats)
