"""Interfejs wiersza poleceń.

  python main.py generate-data [--employees 18] [--extra-days 0] [--seed 42]
  python main.py solve --algorithm {greedy,brute-force,compare} [opcje]
"""
from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

from .algorithms import BruteForceScheduler, GreedyScheduler, SearchSpaceTooLarge
from .config import Settings
from .data_generator import generate
from .data_loader import load_problem, parse_date
from .evaluation import Weights
from .formatting import format_evaluation, format_full_report

ROOT = Path(__file__).resolve().parents[2]
RAW, PROCESSED = ROOT / "data" / "raw", ROOT / "data" / "processed"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="shift-scheduler", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate-data", help="rozszerz dane Kaggle o brakujące atrybuty")
    g.add_argument("--employees", type=int, default=26)
    g.add_argument("--extra-days", type=int, default=0, help="dodatkowe dni ruchu po ostatniej dacie")
    g.add_argument("--seed", type=int, default=42)

    s = sub.add_parser("solve", help="wyznacz grafik")
    s.add_argument("--algorithm", choices=["greedy", "brute-force", "compare"], default="greedy")
    s.add_argument("--employees", type=int, help="tylko N pierwszych pracowników")
    s.add_argument("--start-date", help="początek horyzontu (YYYY-MM-DD), domyślnie pierwszy dzień danych")
    s.add_argument("--days", type=int, help="długość horyzontu w dniach kalendarzowych")
    s.add_argument("--demand-scale", type=float, default=1.0, help="skalowanie zapotrzebowania (demo)")
    s.add_argument("--no-prune", action="store_true", help="brute-force: czysty przegląd bez odcięć")
    s.add_argument("--time-limit", type=float, help="brute-force: limit czasu [s]")
    s.add_argument("--inr-to-pln", type=float, help="kurs INR->PLN (domyślnie z config.py)")
    s.add_argument("--summary", action="store_true", help="tylko ocena, bez pełnego grafiku")
    s.add_argument("--output", type=Path, help="zapisz raport do pliku")
    return p


def _cmd_generate(a: argparse.Namespace) -> int:
    emp, foot = generate(RAW, PROCESSED, a.employees, a.extra_days, a.seed)
    print(f"Zapisano:\n  {emp}\n  {foot}")
    return 0


def _cmd_solve(a: argparse.Namespace) -> int:
    settings = Settings()
    if a.inr_to_pln:
        settings.inr_to_pln = a.inr_to_pln
    emp_csv, foot_csv = PROCESSED / "employees.csv", PROCESSED / "footfall.csv"
    if not emp_csv.exists():
        print("Brak data/processed - generuję dane (python main.py generate-data)...")
        generate(RAW, PROCESSED)
    problem = load_problem(emp_csv, foot_csv, settings)
    if a.employees or a.start_date or a.days or a.demand_scale != 1.0:
        start = parse_date(a.start_date) if a.start_date else problem.dates[0]
        end = start + timedelta(days=a.days - 1) if a.days else problem.dates[-1]
        ids = [e.employee_id for e in problem.employees[: a.employees]] if a.employees else None
        problem = problem.subset(ids, [d for d in problem.dates if start <= d <= end], a.demand_scale)

    header = (f"Instancja: {len(problem.employees)} pracowników, {len(problem.dates)} dni handlowych, "
              f"{len(problem.slots)} zmian, ΣR={problem.total_required} osobozmian\n"
              + "\n".join(problem.notes))
    print(header + "\n")

    algos = {"greedy": [GreedyScheduler()],
             "brute-force": [BruteForceScheduler(prune=not a.no_prune, time_limit_s=a.time_limit)],
             "compare": [GreedyScheduler(),
                         BruteForceScheduler(prune=not a.no_prune, time_limit_s=a.time_limit)]}[a.algorithm]
    weights, reports, results = Weights(), [], []
    for algo in algos:
        try:
            res = algo.solve(problem, weights)
        except SearchSpaceTooLarge as exc:
            print(f"[{algo.name}] pominięto: {exc}")
            continue
        results.append(res)
        title = (f"##### {res.algorithm.upper()} | czas {res.runtime_s:.3f}s | "
                 f"optymalny={res.optimal} | {res.stats}")
        reports.append(title + "\n\n" + format_evaluation(res.evaluation) if a.summary
                       else format_full_report(problem, res.schedule, res.evaluation, title))
    text = "\n\n".join(reports)
    if len(results) == 2:
        g, b = results
        text += (f"\n\nPORÓWNANIE: F(greedy)={g.evaluation.total:.4f}, F(brute-force)={b.evaluation.total:.4f}, "
                 f"luka zachłannego = {g.evaluation.total - b.evaluation.total:.4f}")
    print(text)
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(header + "\n\n" + text, encoding="utf-8")
        print(f"\nZapisano raport: {a.output}")
    return 0


def main(argv: list | None = None) -> int:
    args = build_parser().parse_args(argv)
    return {"generate-data": _cmd_generate, "solve": _cmd_solve}[args.command](args)
