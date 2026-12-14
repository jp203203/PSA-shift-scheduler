# Optymalizacja harmonogramu pracy w sklepie wielobranżowym

## Struktura
```
main.py                      punkt wejścia CLI
src/scheduler/
  config.py                  parametry (kurs INR, niedziele, odpoczynki, koszty pracodawcy)
  models.py                  ShiftType, ContractType, Employee, Slot, Problem, Schedule
  data_loader.py             wczytywanie CSV
  data_generator.py          rozszerzanie danych Kaggle (wkład własny)
  stations.py                przydział do stanowisk (kasa/magazyn/hala) na zmianie
  constraints.py             ograniczenia twarde (KP: odpoczynek dobowy 11 h, tygodniowy 35 h)
  evaluation.py              funkcja oceny
  algorithms/                base.py, greedy.py, brute_force.py   (miejsce na genetic.py, tabu.py)
  formatting.py              tekstowy grafik/raport
data/raw/  data/processed/   dane źródłowe i rozszerzone
docs/analiza_i_funkcja_oceny.md
tests/                       pytest
output/                      przykładowe raporty
```

## Użycie
```
python main.py generate-data [--employees 26] [--extra-days 0] [--seed 42]
python main.py solve --algorithm greedy --output output/greedy_full.txt          # pełne dane
python main.py solve --algorithm compare --employees 5 --start-date 2025-11-03 \
       --days 3 --demand-scale 0.3                                                # greedy vs brute-force
python main.py solve --algorithm brute-force --no-prune ...                       # czysty przegląd
python -m pytest
```
`brute-force` jest dokładny: wylicza wszystkie dopuszczalne wiersze każdego pracownika i przeszukuje ich iloczyn
(DFS). Domyślnie z odcięciami (branch & bound, wynik nadal optymalny); `--no-prune` = czysty przegląd.
Przeznaczony dla małych instancji (kilka osób × kilka dni).
