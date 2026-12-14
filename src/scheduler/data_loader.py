"""Wczytywanie danych z CSV (dane przetworzone: data/processed)."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from .config import Settings
from .models import ContractType, Employee, Problem, ShiftType, Slot

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SKILL_PREFIX = "Required_Skill_"


def parse_date(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Nieznany format daty: {text!r}")


def _read_csv(path: Path) -> list:
    with open(path, newline="", encoding="utf-8-sig") as f:  # utf-8-sig: plik ma BOM
        return list(csv.DictReader(f))


def _split(text: str) -> list:
    return [x.strip() for x in (text or "").split(";") if x.strip()]


def _observed_interactions(r: dict) -> dict:
    out = {}
    for shift in ShiftType:
        val = (r.get(f"Interactions_{shift.label.capitalize()}") or "").strip()
        if val:
            out[shift] = float(val)
    return out


def load_employees(path: Path) -> list:
    """Puste `Interactions_*` = brak obserwacji (nie brak kompetencji). Braki są imputowane:
    średnia obserwowanych zmian pracownika, a gdy nie ma żadnej - średnia globalna dla zmiany.
    Dostępność na zmianach pochodzi z `Available_Shifts` (puste = wszystkie zmiany)."""
    rows = _read_csv(Path(path))
    observed = [_observed_interactions(r) for r in rows]
    global_mean = {}
    for shift in ShiftType:
        vals = [o[shift] for o in observed if shift in o]
        global_mean[shift] = sum(vals) / len(vals) if vals else 0.0
    employees = []
    for r, obs in zip(rows, observed):
        own_mean = sum(obs.values()) / len(obs) if obs else None
        performance = {s: obs.get(s, own_mean if own_mean is not None else global_mean[s])
                       for s in ShiftType}
        available = frozenset(ShiftType.from_name(x) for x in _split(r.get("Available_Shifts", ""))) \
            or frozenset(ShiftType)
        contract = ContractType(r["Contract"])
        contract_hours = float(r["Contract_Hours_Week"] or 0)
        employees.append(Employee(
            employee_id=r["Employee"],
            contract=contract,
            contract_weekly_hours=contract_hours,
            max_weekly_hours=float(r["Max_Hours_Week"]),
            rate_factor=float(r["Rate_Factor"]),
            additional_skills=frozenset(_split(r["Additional_Skills"])),
            performance=performance,
            available_shifts=available,
            preferred_shifts=frozenset(ShiftType.from_name(x) for x in _split(r["Preferred_Shifts"])),
            unavailable_weekdays=frozenset(WEEKDAYS.index(x) for x in _split(r["Unavailable_Weekdays"])),
            preferred_days_off=frozenset(WEEKDAYS.index(x) for x in _split(r["Preferred_Days_Off"])),
        ))
    return employees


def load_slots(path: Path, settings: Settings) -> tuple:
    """Zwraca (sloty, notatki, globalny limit godzin/tydzień). Dni niehandlowe są pomijane."""
    rows = _read_csv(Path(path))
    slots, dropped = [], 0
    cap = min(float(r["Max_Hours_Per_Week_Per_Employee"]) for r in rows)
    skill_cols = [c for c in rows[0] if c.startswith(SKILL_PREFIX)]
    for r in rows:
        d = parse_date(r["Date"])
        if d.weekday() in settings.non_trading_weekdays:
            dropped += 1
            continue
        needs = {c[len(SKILL_PREFIX):]: int(r[c]) for c in skill_cols if int(r[c])}
        if sum(needs.values()) > int(r["Required_Staff"]):
            raise ValueError(f"{r['Date']} {r['Shift']}: wymagania na stanowiskach > Required_Staff")
        slots.append(Slot(
            date=d,
            shift=ShiftType.from_start_label(r["Shift"]),
            footfall=int(r["Footfall"]),
            required_staff=int(r["Required_Staff"]),
            wage_pln=float(r["Wage_per_Hour_Rs"]) * settings.inr_to_pln,
            duration_hours=float(r["Shift_Duration_Hours"]),
            required_skills=needs,
        ))
    notes = [f"Pominięto {dropped} zmian w dni niehandlowe (dni tygodnia: "
             f"{sorted(settings.non_trading_weekdays)})."]
    return slots, notes, cap


def load_problem(employees_csv: Path, footfall_csv: Path, settings: Settings | None = None) -> Problem:
    settings = settings or Settings()
    slots, notes, cap = load_slots(footfall_csv, settings)
    return Problem(tuple(load_employees(employees_csv)), tuple(slots), settings, cap, notes)
