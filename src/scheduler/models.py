"""Reprezentacja danych: pracownicy, zmiany (sloty), problem i grafik."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
from math import floor
from typing import Iterator, Mapping

from .config import Settings

WeekKey = tuple  # (rok ISO, numer tygodnia ISO)


class ShiftType(Enum):
    """Trzy zmiany dzienne, każda jednolity blok bez okienek."""

    MORNING = ("morning", 6, "R")
    AFTERNOON = ("afternoon", 12, "P")
    EVENING = ("evening", 18, "W")

    def __init__(self, label: str, start_hour: int, symbol: str):
        self.label = label
        self.start_hour = start_hour
        self.symbol = symbol

    @classmethod
    def from_name(cls, name: str) -> "ShiftType":
        for s in cls:
            if s.label == name.strip().lower():
                return s
        raise ValueError(f"Nieznana zmiana: {name!r}")

    @classmethod
    def from_start_label(cls, label: str) -> "ShiftType":
        """Zmiana po godzinie startu z pliku footfall, np. '6:00'."""
        hour = int(label.split(":")[0])
        for s in cls:
            if s.start_hour == hour:
                return s
        raise ValueError(f"Nieznana godzina startu zmiany: {label!r}")


class ContractType(Enum):
    FULL_TIME = "full_time"   # umowa o pracę, pełny etat
    PART_TIME = "part_time"   # umowa o pracę, część etatu
    CIVIL = "civil"           # umowa zlecenie

    @property
    def labor_code(self) -> bool:
        """Czy obowiązują normy odpoczynku z Kodeksu pracy."""
        return self is not ContractType.CIVIL


@dataclass(frozen=True, eq=False)
class Employee:
    employee_id: str
    contract: ContractType
    contract_weekly_hours: float          # wymiar etatu (0 dla zlecenia)
    max_weekly_hours: float               # twardy limit godzin tygodniowo
    rate_factor: float                    # mnożnik stawki (staż/doświadczenie)
    additional_skills: frozenset          # umiejętności DODATKOWE (np. {"cashier", "warehouse"});
                                          # pusty zbiór = pracownik hali sprzedaży
    performance: Mapping                  # ShiftType -> śr. liczba interakcji (obserwowana lub imputowana);
                                          # wskaźnik MIĘKKI, używany tylko w funkcji oceny
    available_shifts: frozenset           # zmiany, na których pracownik MOŻE pracować (twarde)
    preferred_shifts: frozenset = frozenset()
    unavailable_weekdays: frozenset = frozenset()   # twarde
    preferred_days_off: frozenset = frozenset()     # miękkie

    @property
    def labor_code(self) -> bool:
        return self.contract.labor_code

    def can_work(self, shift: ShiftType) -> bool:
        """Dostępność na zmianie (nie kompetencje - te opisuje `additional_skills`)."""
        return shift in self.available_shifts


@dataclass(frozen=True, eq=False)
class Slot:
    """Jedna zmiana w konkretnym dniu wraz z zapotrzebowaniem."""

    date: date
    shift: ShiftType
    footfall: int
    required_staff: int
    wage_pln: float
    duration_hours: float
    required_skills: Mapping  # umiejętność -> minimalna liczba osób

    @property
    def key(self) -> tuple:
        return (self.date, self.shift)

    @property
    def start(self) -> datetime:
        return datetime.combine(self.date, time(self.shift.start_hour))

    @property
    def end(self) -> datetime:
        return self.start + timedelta(hours=self.duration_hours)


def week_key(d: date) -> WeekKey:
    iso = d.isocalendar()
    return (iso.year, iso.week)


@dataclass(eq=False)
class Problem:
    """Pełna instancja problemu + wartości pochodne używane przez funkcję oceny."""

    employees: tuple
    slots: tuple
    settings: Settings = field(default_factory=Settings)
    global_max_weekly_hours: float = float("inf")
    notes: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.slots = tuple(sorted(self.slots, key=lambda s: (s.date, s.shift.start_hour)))
        self.employees = tuple(self.employees)
        self.slot_index = {s.key: i for i, s in enumerate(self.slots)}
        self.employee_by_id = {e.employee_id: e for e in self.employees}
        self.dates = sorted({s.date for s in self.slots})
        self.slots_by_date: dict = {}
        for s in self.slots:
            self.slots_by_date.setdefault(s.date, []).append(s)
        self.weeks: dict = {}
        for d in self.dates:
            self.weeks.setdefault(week_key(d), []).append(d)
        self.skills = sorted({k for s in self.slots for k in s.required_skills})
        self.max_trading_days_per_week = 7 - len(self.settings.non_trading_weekdays)
        self.nominal_shift_hours = self.slots[0].duration_hours if self.slots else 0.0
        self.total_required = sum(s.required_staff for s in self.slots) or 1
        self.max_footfall = max((s.footfall for s in self.slots), default=1) or 1
        self.max_interaction = max(
            (v for e in self.employees for v in e.performance.values()), default=1.0
        ) or 1.0
        self.reference_cost = sum(
            s.required_staff * s.duration_hours * s.wage_pln for s in self.slots
        ) or 1.0
        mean_wage = (
            sum(s.wage_pln for s in self.slots) / len(self.slots) if self.slots else 0.0
        )
        self.base_rate = {e.employee_id: mean_wage * e.rate_factor for e in self.employees}

    # --- parametry pochodne -------------------------------------------------
    def cost_factor(self, emp: Employee) -> float:
        s = self.settings
        return s.employer_cost_factor_labor_code if emp.labor_code else s.employer_cost_factor_civil

    def weekly_hour_cap(self, emp: Employee) -> float:
        return min(emp.max_weekly_hours, self.global_max_weekly_hours)

    def weekly_target_hours(self, emp: Employee, wk: WeekKey) -> float:
        """Nominalny wymiar tygodniowy etatu w pełnych zmianach, proporcjonalnie do
        liczby dni handlowych tygodnia w horyzoncie. Tylko umowy o pracę."""
        if not emp.labor_code or not self.nominal_shift_hours:
            return 0.0
        h = self.nominal_shift_hours
        nominal = floor(min(emp.contract_weekly_hours, self.weekly_hour_cap(emp)) / h) * h
        return nominal * len(self.weeks.get(wk, ())) / self.max_trading_days_per_week

    def slot(self, d: date, shift: ShiftType) -> Slot | None:
        i = self.slot_index.get((d, shift))
        return None if i is None else self.slots[i]

    # --- podproblemy (do przeglądu zupełnego i testów) ------------------------
    def subset(self, employee_ids=None, dates=None, demand_scale: float = 1.0) -> "Problem":
        emps = [e for e in self.employees if employee_ids is None or e.employee_id in employee_ids]
        date_set = set(self.dates if dates is None else dates)
        slots = []
        for s in self.slots:
            if s.date not in date_set:
                continue
            if demand_scale != 1.0:
                req = max(1, round(s.required_staff * demand_scale))
                skills = {k: v for k, v in s.required_skills.items() if v}
                while sum(skills.values()) > req:  # wymagania na stanowiskach <= obsada
                    k = max(skills, key=lambda x: (skills[x], x))
                    if skills[k] > 1:
                        skills[k] -= 1
                    else:
                        del skills[k]
                s = Slot(s.date, s.shift, s.footfall, req, s.wage_pln, s.duration_hours, skills)
            slots.append(s)
        return Problem(tuple(emps), tuple(slots), self.settings, self.global_max_weekly_hours,
                       list(self.notes))


class Schedule:
    """Grafik: pracownik -> {data -> zmiana}. Jedna zmiana dziennie wynika ze struktury."""

    def __init__(self, rows: Mapping | None = None):
        self._rows: dict = {k: dict(v) for k, v in (rows or {}).items()}

    def row(self, employee_id: str) -> dict:
        return self._rows.setdefault(employee_id, {})

    def assign(self, employee_id: str, d: date, shift: ShiftType) -> None:
        self.row(employee_id)[d] = shift

    def unassign(self, employee_id: str, d: date) -> None:
        self.row(employee_id).pop(d, None)

    def items(self) -> Iterator:
        for emp_id, row in self._rows.items():
            for d, shift in row.items():
                yield emp_id, d, shift

    def employees_on(self, d: date, shift: ShiftType) -> list:
        return sorted(e for e, dd, s in self.items() if dd == d and s == shift)

    def copy(self) -> "Schedule":
        return Schedule(self._rows)
