"""Tekstowa prezentacja grafiku."""
from __future__ import annotations

from datetime import date

from .evaluation import Evaluation
from .models import Problem, Schedule, ShiftType, week_key

PL_DAYS = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"]


STATION_PL = {"cashier": "Kasa", "warehouse": "Magazyn", "floor": "Hala"}


def _short(emp_id: str) -> str:
    return emp_id.replace("Employee_", "E")


def _format_layout(layout) -> str:
    """np. 'Kasa: E01 E04* | Magazyn: E02 | Hala: E05 E06 (brak 1)'; * = bez wymaganej umiejętności."""
    parts = []
    for station, ids in layout.stations.items():
        label = STATION_PL.get(station, station)
        people = " ".join(_short(i) + ("*" if i in layout.unqualified and station != "floor" else "")
                          for i in ids)
        missing = layout.unfilled.get(station, 0)
        parts.append(f"{label}: {people or '-'}" + (f" (brak {missing})" if missing else "")
                     + (" !MIN" if station in layout.below_minimum else ""))
    return " | ".join(parts)


def format_by_day(problem: Problem, schedule: Schedule, evaluation: Evaluation | None = None) -> str:
    lines = ["GRAFIK WG DNI I STANOWISK (wymagane/obsadzone; * = bez wymaganej umiejętności; !MIN = poniżej twardego minimum)",
             "=" * 80]
    for d in problem.dates:
        lines.append(f"{d:%Y-%m-%d} {PL_DAYS[d.weekday()]}")
        for slot in problem.slots_by_date[d]:
            names = schedule.employees_on(d, slot.shift)
            end = (slot.start.hour + int(slot.duration_hours)) % 24 or 24
            layout = evaluation.stations.get(slot.key) if evaluation else None
            who = _format_layout(layout) if layout else (
                ", ".join(_short(n) for n in names) or "-")
            lines.append(f"  {slot.shift.symbol} {slot.start.hour:02d}-{end:02d}  "
                         f"[{slot.required_staff:>2}/{len(names):<2}] ruch={slot.footfall:<4} {who}")
    return "\n".join(lines)


def format_matrix(problem: Problem, schedule: Schedule) -> str:
    """Macierz pracownik x dzień, osobno dla każdego tygodnia (R/P/W = rano/popołudnie/wieczór)."""
    lines = ["MACIERZ PRACOWNIK x DZIEŃ (R 6-12, P 12-18, W 18-24, . = wolne)", "=" * 60]
    for wk, dates in problem.weeks.items():
        monday = date.fromisocalendar(wk[0], wk[1], 1)
        lines.append(f"Tydzień {wk[0]}-W{wk[1]:02d} (od {monday:%d.%m})")
        header = "  {:<12}{:<10}".format("Pracownik", "Umowa") + " ".join(
            f"{PL_DAYS[i]:>2}" for i in range(7)) + "   godz."
        lines.append(header)
        for emp in problem.employees:
            row = schedule.row(emp.employee_id)
            cells, hours = [], 0.0
            for i in range(7):
                d = date.fromisocalendar(wk[0], wk[1], i + 1)
                if d not in dates:
                    cells.append(" _")
                elif d in row:
                    cells.append(f" {row[d].symbol}")
                    hours += problem.slot(d, row[d]).duration_hours if problem.slot(d, row[d]) else 0
                else:
                    cells.append(" .")
            lines.append(f"  {emp.employee_id:<12}{emp.contract.value:<10}{' '.join(cells)}   {hours:g}")
        lines.append("")
    return "\n".join(lines)


def format_evaluation(ev: Evaluation) -> str:
    lines = [
        "OCENA GRAFIKU (mniej = lepiej)", "=" * 30,
        f"F całkowita            : {ev.total:.4f}",
        f"  koszt (znorm.)       : {ev.cost_term:.4f}   płace {ev.wage_cost_pln:,.0f} PLN"
        f" + niewykorzystany etat {ev.underuse_cost_pln:,.0f} PLN",
        f"  obsada               : {ev.staffing_term:.4f}   nieobsadzone miejsca={ev.shortage},"
        f" nadmiar={ev.surplus}, osoby bez wymaganej umiejętności={ev.unqualified}",
        f"  preferencje          : {ev.preference_term:.4f}   punkty kary={ev.preference_penalty:g}",
        f"  wydajność            : {ev.efficiency_term:.4f}   kara={ev.efficiency_penalty:.2f}",
        f"  naruszenia twarde    : {len(ev.violations)}",
    ]
    lines += [f"    - {v}" for v in ev.violations[:20]]
    return "\n".join(lines)


def format_hours(problem: Problem, schedule: Schedule) -> str:
    lines = ["GODZINY PRACOWNIKÓW", "=" * 19,
             f"{'Pracownik':<13}{'Umowa':<11}{'Zmiany':>7}{'Godz.':>7}{'Śr./tydz.':>11}"]
    n_weeks = max(1, len(problem.weeks))
    for emp in problem.employees:
        row = schedule.row(emp.employee_id)
        h = sum(problem.slot(d, s).duration_hours for d, s in row.items() if problem.slot(d, s))
        lines.append(f"{emp.employee_id:<13}{emp.contract.value:<11}{len(row):>7}{h:>7g}{h / n_weeks:>11.1f}")
    return "\n".join(lines)


def format_full_report(problem: Problem, schedule: Schedule, ev: Evaluation, title: str = "") -> str:
    parts = [title] if title else []
    parts += [format_evaluation(ev), format_hours(problem, schedule),
              format_matrix(problem, schedule), format_by_day(problem, schedule, ev)]
    return "\n\n".join(parts)
