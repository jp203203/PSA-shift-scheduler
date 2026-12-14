"""Parametry globalne modelu (założenia, które można zmieniać bez dotykania logiki)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Settings:
    # Kurs INR -> PLN. WARTOŚĆ ORIENTACYJNA - przed eksperymentami podstaw średni kurs NBP.
    inr_to_pln: float = 0.0415
    # Dni niehandlowe (0 = poniedziałek ... 6 = niedziela). Wstępnie: wszystkie niedziele.
    non_trading_weekdays: frozenset = frozenset({6})
    # Kodeks pracy (dotyczy tylko umów o pracę): art. 132 i art. 133.
    daily_rest_hours: float = 11.0
    weekly_rest_hours: float = 35.0
    # Mnożnik kosztu pracodawcy (założenie): UoP ~ +20,48% składek pracodawcy;
    # umowa zlecenie = 1.0 (np. student do 26 r.ż.). Parametr do kalibracji.
    employer_cost_factor_labor_code: float = 1.2048
    employer_cost_factor_civil: float = 1.0
    # Twarde minimum obsady stanowiska specjalnego (gdy Required_Skill_* > 0): domyślnie 1 osoba.
    # Umiejętności wpisane tutaj mają TWARDE minimum równe pełnemu zapotrzebowaniu
    # (np. frozenset({"warehouse"}) => w poniedziałki obie osoby na magazynie są obowiązkowe).
    full_hard_skills: frozenset = frozenset()
