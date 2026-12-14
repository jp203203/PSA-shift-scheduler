"""Przydział pracowników do stanowisk na pojedynczej zmianie.

Stanowiska na zmianie: każda umiejętność z `Slot.required_skills` tworzy stanowisko
(np. kasa, magazyn) z minimalną obsadą, a reszta `required_staff` to stanowisko `floor`
(hala sprzedaży) - bez wymaganych umiejętności, dostępne dla każdego.
Każdy obsadzony pracownik stoi dokładnie na JEDNYM stanowisku, więc osoba z dwiema
umiejętnościami nie zaspokaja dwóch wymagań naraz.

Ograniczenie TWARDE: na każdym stanowisku z wymaganiem (Required_Skill_* > 0) musi stać co
najmniej jedna osoba (kwalifikowana lub nie - brak kwalifikacji jest karany osobno).
Dla umiejętności z `Settings.full_hard_skills` twardy jest cały wymagany stan.

Kary (wagi w `Weights`):
  * nieobsadzone miejsce na stanowisku ........ shortage        (1.0)
  * osoba bez umiejętności na stanowisku z wymaganiem ... unqualified (0.5 < shortage)
  * nadmiarowa osoba ............................. surplus         (0.5)

Przydział jest dla zadanego składu zmiany rozwiązywany DOKŁADNIE (przegląd liczby osób na
stanowiskach + maksymalne skojarzenie kwalifikacji), więc algorytmy decydują tylko o tym,
kto pracuje na której zmianie, a stanowiska wynikają z optymalnego przydziału.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product

FLOOR = "floor"


@dataclass(frozen=True)
class SlotParts:
    unfilled: int      # nieobsadzone miejsca (wszystkie stanowiska)
    surplus: int       # osoby ponad zapotrzebowanie
    unqualified: int   # osoby bez umiejętności na stanowisku, które jej wymaga
    missing: int = 0   # stanowiska poniżej twardego minimum (naruszenia twarde)


@dataclass
class StationLayout:
    """Jawny przydział na jednej zmianie."""
    stations: dict       # stanowisko -> lista id pracowników
    unqualified: frozenset  # id pracowników bez wymaganej umiejętności
    unfilled: dict       # stanowisko -> liczba nieobsadzonych miejsc
    parts: SlotParts
    below_minimum: tuple = ()   # stanowiska poniżej twardego minimum


def station_needs(slot) -> tuple:
    """(potrzeby na stanowiskach z umiejętnościami, potrzeba na hali)."""
    skill_needs = {k: v for k, v in slot.required_skills.items() if v > 0}
    floor = slot.required_staff - sum(skill_needs.values())
    if floor < 0:
        raise ValueError(f"{slot.date} {slot.shift.label}: wymagania na stanowiskach "
                         f"({sum(skill_needs.values())}) przekraczają obsadę ({slot.required_staff})")
    return skill_needs, floor


def station_minimums(slot, skill_needs: dict, settings) -> dict:
    """Twarde minima obsady stanowisk: 1 osoba (lub całe zapotrzebowanie dla full_hard_skills)."""
    return {k: (v if k in settings.full_hard_skills else min(1, v)) for k, v in skill_needs.items()}


def _max_matching(seats: list, people: list) -> tuple:
    """Maksymalne skojarzenie miejsc (umiejętność) z osobami posiadającymi tę umiejętność."""
    match_of_person = [-1] * len(people)

    def try_seat(si: int, seen: set) -> bool:
        for pi, skills in enumerate(people):
            if seats[si] in skills and pi not in seen:
                seen.add(pi)
                if match_of_person[pi] == -1 or try_seat(match_of_person[pi], seen):
                    match_of_person[pi] = si
                    return True
        return False

    size = sum(1 for si in range(len(seats)) if try_seat(si, set()))
    return size, match_of_person


def solve_slot(skill_needs: dict, mins: dict, floor_need: int, people: list, w) -> tuple:
    """Optymalny przydział. `people` = lista zbiorów umiejętności (istotnych dla zmiany).

    Dla każdego wektora k (ile osób na stanowisku s, k_s <= potrzeba_s) liczymy: maks. liczbę
    osób z kwalifikacjami na tych miejscach (skojarzenie), nieobsadzone miejsca i nadmiar.
    Więcej osób niż potrzeba na stanowisku z umiejętnością nigdy się nie opłaca - nadmiar
    ląduje na hali bez kary za brak umiejętności.
    Stanowiska poniżej twardego minimum `mins` są liczone jako naruszenia (koszt w.hard_violation),
    więc dopuszczalny przydział (jeśli istnieje) zawsze wygrywa.
    Zwraca (koszt, SlotParts, k, miejsca, skojarzenie).
    """
    a = len(people)
    skills = list(skill_needs)
    best = None
    for ks in product(*[range(min(skill_needs[s], a) + 1) for s in skills]):
        if sum(ks) > a:
            continue
        seats = [s for s, k in zip(skills, ks) for _ in range(k)]
        size, match = _max_matching(seats, people)
        unq = len(seats) - size
        k_floor = a - sum(ks)
        unfilled = sum(skill_needs[s] - k for s, k in zip(skills, ks)) + max(0, floor_need - k_floor)
        surplus = max(0, k_floor - floor_need)
        missing = sum(1 for s, k in zip(skills, ks) if k < mins[s])
        cost = (w.shortage * unfilled + w.surplus * surplus + w.unqualified * unq
                + w.hard_violation * missing)
        if best is None or cost < best[0] - 1e-12:
            best = (cost, SlotParts(unfilled, surplus, unq, missing), ks, seats, match)
    return best


class StationAssigner:
    """Przydział stanowisk z pamięcią podręczną (klucz: typ zmiany + liczności „sygnatur
    umiejętności” obsady). Dzięki temu przegląd zupełny nie liczy tego samego wielokrotnie."""

    def __init__(self, problem, weights):
        self.problem, self.w = problem, weights
        names = set(problem.skills)
        sigs = sorted({tuple(sorted(e.additional_skills & names)) for e in problem.employees})
        self.signatures = [frozenset(s) for s in sigs]
        self.n_sig = len(sigs)
        index = {s: i for i, s in enumerate(sigs)}
        self.sig_index = {e.employee_id: index[tuple(sorted(e.additional_skills & names))]
                          for e in problem.employees}
        self._needs = [station_needs(s) for s in problem.slots]
        self._mins = [station_minimums(s, n[0], problem.settings)
                      for s, n in zip(problem.slots, self._needs)]
        self.slot_mins = self._mins
        self._needs_key = [(tuple(sorted(n[0].items())), n[1], tuple(sorted(m.items())))
                           for n, m in zip(self._needs, self._mins)]
        self._cache: dict = {}

    def parts(self, slot_idx: int, sig_counts: tuple) -> SlotParts:
        key = (self._needs_key[slot_idx], sig_counts)
        hit = self._cache.get(key)
        if hit is None:
            skill_needs, floor = self._needs[slot_idx]
            people = [sig for sig, c in zip(self.signatures, sig_counts) for _ in range(c)]
            hit = solve_slot(skill_needs, self._mins[slot_idx], floor, people, self.w)[1]
            self._cache[key] = hit
        return hit

    def materialize(self, slot_idx: int, employee_ids: list) -> StationLayout:
        """Jawny przydział nazwanych pracowników do stanowisk."""
        names = set(self.problem.skills)
        people = [self.problem.employee_by_id[i].additional_skills & names for i in employee_ids]
        skill_needs, floor = self._needs[slot_idx]
        mins = self._mins[slot_idx]
        _, parts, _, seats, match = solve_slot(skill_needs, mins, floor, people, self.w)
        stations = {s: [] for s in skill_needs}
        stations[FLOOR] = []
        used, unq = set(), set()
        for pi, si in enumerate(match):
            if si != -1:
                stations[seats[si]].append(employee_ids[pi])
                used.add(pi)
        matched_seats = {si for si in match if si != -1}
        leftover = [pi for pi in range(len(employee_ids)) if pi not in used]
        for si, pi in zip([si for si in range(len(seats)) if si not in matched_seats], leftover):
            stations[seats[si]].append(employee_ids[pi])   # osoba bez umiejętności na stanowisku
            unq.add(employee_ids[pi])
            used.add(pi)
        for pi in leftover:
            if pi not in used:
                stations[FLOOR].append(employee_ids[pi])
        needs = {**skill_needs, FLOOR: floor}
        unfilled = {s: needs[s] - len(stations[s]) for s in needs if needs[s] > len(stations[s])}
        below = tuple(s for s in skill_needs if len(stations[s]) < mins[s])
        return StationLayout(stations, frozenset(unq), unfilled, parts, below)


def get_assigner(problem, weights) -> StationAssigner:
    cache = problem.__dict__.setdefault("_assigners", {})
    if weights not in cache:
        cache[weights] = StationAssigner(problem, weights)
    return cache[weights]
