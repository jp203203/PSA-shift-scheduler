"""Rozszerzanie zbiorów Kaggle o brakujące dane (wkład własny). Deterministyczne (seed).

Wejście : data/raw/employee_list.csv (format długi), data/raw/Retail_footfall_data.csv
Wyjście : data/processed/employees.csv (format szeroki, rozszerzony),
          data/processed/footfall.csv  (daty ISO + zapotrzebowanie na umiejętności)
"""
from __future__ import annotations

import csv
import math
import random
import statistics
from datetime import timedelta
from pathlib import Path

from .data_loader import WEEKDAYS, SKILL_PREFIX, parse_date
from .models import ShiftType

EMPLOYEE_COLUMNS = [
    "Employee", "Contract", "Contract_Hours_Week", "Max_Hours_Week", "Rate_Factor", "Additional_Skills",
    "Available_Shifts", "Preferred_Shifts", "Unavailable_Weekdays", "Preferred_Days_Off",
    "Interactions_Morning", "Interactions_Afternoon", "Interactions_Evening",
]
STAFF_PER_FOOTFALL = 60  # w danych: Required_Staff = ceil(Footfall / 60) (100% wierszy)


def _read(path: Path) -> list:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _wide_interactions(raw_employees: Path) -> dict:
    wide: dict = {}
    for r in _read(raw_employees):
        wide.setdefault(r["Employee Name"], {})[ShiftType.from_name(r["Shift"])] = float(
            r["Average Interactions"])
    return wide


def build_employees(raw_employees: Path, total: int = 26, seed: int = 42) -> list:
    """9 oryginalnych pracowników + syntetyczni do `total`; uzupełnia atrybuty."""
    rng = random.Random(seed)
    wide = _wide_interactions(raw_employees)
    # statystyki do generowania syntetycznych interakcji
    by_shift = {s: [v[s] for v in wide.values() if s in v] for s in ShiftType}
    stats = {s: (statistics.mean(x), statistics.pstdev(x)) for s, x in by_shift.items()}

    orig = sorted(wide)
    n_synth = max(0, total - len(orig))
    # docelowy miks: ~45% pełny etat, ~22% pół etatu, ~33% zlecenie
    orig_contracts = ["full_time", "full_time", "full_time", "part_time", "full_time",
                      "civil", "part_time", "civil", "civil"]
    contracts = orig_contracts[: len(orig)]
    synth_pool = ["full_time"] * round(n_synth * 0.45) + ["part_time"] * round(n_synth * 0.22)
    synth_pool += ["civil"] * (n_synth - len(synth_pool))
    contracts += synth_pool[:n_synth]

    # Brak obserwacji interakcji != brak kompetencji: nowym pracownikom losujemy, na których
    # zmianach MIELIŚMY obserwacje (reszta zostaje pusta i jest imputowana przy wczytywaniu).
    observed_prob = {ShiftType.MORNING: 0.7, ShiftType.AFTERNOON: 0.9, ShiftType.EVENING: 0.8}
    rows = []
    for i in range(total):
        name = orig[i] if i < len(orig) else f"Employee_{i + 1:02d}"
        perf = dict(wide.get(name, {}))
        if not perf:
            for s in ShiftType:
                if rng.random() < observed_prob[s]:
                    mu, sd = stats[s]
                    perf[s] = round(min(95.0, max(5.0, rng.gauss(mu, sd))), 1)
            if not perf:
                s = rng.choice(list(ShiftType))
                perf[s] = round(stats[s][0], 1)
        contract = contracts[i]
        if contract == "full_time":
            hours, cap, rate = 40, 40, round(rng.uniform(0.95, 1.2), 2)
        elif contract == "part_time":
            hours, cap, rate = 20, 20, round(rng.uniform(0.95, 1.15), 2)
        else:
            hours, cap, rate = "", rng.choice([12, 18, 24, 30]), round(rng.uniform(0.9, 1.1), 2)
        skills = set()
        if rng.random() < 0.55:
            skills.add("cashier")
        if rng.random() < 0.25:
            skills.add("warehouse")
        # dostępność (twarda) jest niezależna od obserwacji: ~80% pracowników dostępnych na
        # wszystkich zmianach, reszta na dwóch z trzech
        all_shifts = list(ShiftType)
        available = all_shifts if rng.random() < 0.8 else rng.sample(all_shifts, 2)
        available = [s for s in all_shifts if s in available]
        preferred = rng.sample(available, rng.randint(1, min(2, len(available)))) \
            if rng.random() < 0.7 else []
        n_unavail = rng.choice([0, 1, 2]) if contract == "civil" else (1 if rng.random() < 0.1 else 0)
        unavailable = rng.sample(range(6), n_unavail)
        days_off = rng.sample([d for d in range(6) if d not in unavailable], rng.choice([0, 1]))
        rows.append({
            "Employee": name, "Contract": contract, "Contract_Hours_Week": hours,
            "Max_Hours_Week": cap, "Rate_Factor": rate, "Additional_Skills": ";".join(sorted(skills)),
            "Available_Shifts": ";".join(s.label for s in available),
            "Preferred_Shifts": ";".join(s.label for s in preferred),
            "Unavailable_Weekdays": ";".join(WEEKDAYS[d] for d in sorted(unavailable)),
            "Preferred_Days_Off": ";".join(WEEKDAYS[d] for d in sorted(days_off)),
            **{f"Interactions_{s.label.capitalize()}": perf.get(s, "") for s in ShiftType},
        })
    # gwarancja minimalnej liczby kasjerów/magazynierów (inaczej wymagania nierealne)
    for skill, minimum in (("cashier", 7), ("warehouse", 6)):
        have = [r for r in rows if skill in r["Additional_Skills"].split(";")]
        for r in rng.sample([r for r in rows if r not in have], max(0, minimum - len(have))):
            r["Additional_Skills"] = ";".join(sorted(set(filter(None, r["Additional_Skills"].split(";"))) | {skill}))
    return rows


def _station_requirements(d, shift: ShiftType, base_required: int) -> tuple:
    """(Required_Staff, wymagania na stanowiskach) dla zmiany.

    * kasa: ok. 25% bazowej obsady, minimum 1 (każda zmiana musi mieć kasjera - twarde min. 1);
    * magazyn: 1 osoba na zmianie porannej i wieczornej, w poniedziałki 2 osoby; popołudnie 0;
    * obsada ogólna nie może być mniejsza niż suma stanowisk specjalnych, więc
      Required_Staff = max(ceil(Footfall/60), kasa + magazyn); oryginał zostaje w Required_Staff_Base.
    """
    cashier = max(1, round(0.25 * base_required))
    warehouse = 0
    if shift in (ShiftType.MORNING, ShiftType.EVENING):
        warehouse = 2 if d.weekday() == 0 else 1
    required = max(base_required, cashier + warehouse)
    return required, {"cashier": cashier, "warehouse": warehouse}


def build_footfall(raw_footfall: Path, extra_days: int = 0, seed: int = 42) -> list:
    rows = _read(raw_footfall)
    rng = random.Random(seed)
    out = []
    for r in rows:
        d = parse_date(r["Date"])
        shift = ShiftType.from_start_label(r["Shift"])
        base = int(r["Required_Staff"])
        required, needs = _station_requirements(d, shift, base)
        out.append({**r, "Date": d.isoformat(), "Required_Staff": required, "Required_Staff_Base": base,
                    **{SKILL_PREFIX + k: v for k, v in needs.items()}})
    if extra_days:
        # nowe dni: średnia i odchylenie z (dzień tygodnia, zmiana) w danych oryginalnych
        groups: dict = {}
        for r in rows:
            key = (parse_date(r["Date"]).weekday(), r["Shift"])
            groups.setdefault(key, []).append(int(r["Footfall"]))
        wages = [int(r["Wage_per_Hour_Rs"]) for r in rows]
        last = max(parse_date(r["Date"]) for r in rows)
        for k in range(1, extra_days + 1):
            d = last + timedelta(days=k)
            for label in ("6:00", "12:00", "18:00"):
                sample = groups.get((d.weekday(), label)) or [100]
                mu = statistics.mean(sample)
                sd = statistics.pstdev(sample) if len(sample) > 1 else 0.15 * mu
                foot = max(20, round(rng.gauss(mu, sd)))
                req = math.ceil(foot / STAFF_PER_FOOTFALL)
                shift = ShiftType.from_start_label(label)
                required, needs = _station_requirements(d, shift, req)
                out.append({
                    "Date": d.isoformat(), "Shift": label, "Footfall": foot,
                    "Required_Staff": required, "Required_Staff_Base": req,
                    "Available_Employees": req + rng.randint(0, 3),
                    "Wage_per_Hour_Rs": rng.choice(wages), "Shift_Duration_Hours": 6,
                    "Max_Hours_Per_Week_Per_Employee": 48, "Assigned_Staff": req,
                    **{SKILL_PREFIX + s: v for s, v in needs.items()},
                })
    return out


def _write(path: Path, rows: list, columns: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def generate(raw_dir: Path, out_dir: Path, employees: int = 26, extra_days: int = 0,
             seed: int = 42) -> tuple:
    emp_rows = build_employees(raw_dir / "employee_list.csv", employees, seed)
    foot_rows = build_footfall(raw_dir / "Retail_footfall_data.csv", extra_days, seed)
    foot_cols = list(foot_rows[0].keys())
    _write(out_dir / "employees.csv", emp_rows, EMPLOYEE_COLUMNS)
    _write(out_dir / "footfall.csv", foot_rows, foot_cols)
    return out_dir / "employees.csv", out_dir / "footfall.csv"
