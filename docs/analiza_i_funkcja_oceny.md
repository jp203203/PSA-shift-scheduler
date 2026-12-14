# Analiza danych, rozszerzenie zbiorów i funkcja oceny

## 1. Co jest w danych Kaggle

**Retail_footfall_data.csv** (180 wierszy = 60 dni × 3 zmiany, 1.11–30.12.2025): ruch klientów, `Required_Staff`,
stawka (INR/h), czas zmiany (6 h), limit 48 h/tydz., `Assigned_Staff`.
Ustalone w analizie:
- `Required_Staff = ceil(Footfall / 60)` – w 100% wierszy; `Assigned_Staff == Required_Staff` (kolumna nie niesie informacji).
- Zmiany 6:00 / 12:00 / 18:00 po 6 h → rano 6–12, popołudnie 12–18, wieczór 18–24.
- Daty w formacie `dd/mm/yy`, plik z BOM; wiersze nieposortowane w obrębie dnia.
- Zawiera niedziele (9 dni = 27 wierszy) – odfiltrowywane (założenie: niedziele niehandlowe).
- `Wage_per_Hour_Rs` zmienia się per wiersz (zmiana), nie per pracownik → traktowane jako stawka bazowa slotu (po przeliczeniu na PLN).

**employee_list.csv** (9 pracowników, format długi): `Average Interactions` na zmianę.
Interakcje traktujemy jako miękki wskaźnik wydajności; braki są imputowane
(średnia obserwowanych zmian pracownika, a gdy brak obserwacji – średnia globalna zmiany).

## 2. Czego brakuje

| Brakujące dane | Dlaczego potrzebne | Jak uzupełniono (`data_generator.py`) |
|---|---|---|
| Forma zatrudnienia (etat / ½ etatu / zlecenie) | koszt, odpoczynki z KP tylko dla UoP | miks ok. 45% / 22% / 33%, deterministycznie (seed) |
| Wymiar etatu, limit godzin pracownika | limit tygodniowy, „niewykorzystany etat” | 40 h / 20 h; zlecenie: 12/18/24/30 h |
| Stawka pracownika | koszt per osoba | `Rate_Factor` 0.9–1.2 × stawka slotu z danych |
| Dostępność na zmianach (`Available_Shifts`) | twarde ograniczenie niezależne od historii interakcji | oryginalni pracownicy: wszystkie zmiany; nowi: ~80% wszystkie, reszta 2 z 3 |
| Stanowiska / umiejętności dodatkowe | niektóre stanowiska wymagają dodatkowych umiejętności | `Additional_Skills`: `cashier`, `warehouse` (pusto = pracownik hali) + wymagania per zmiana (`Required_Skill_*`: kasa ~25% obsady, min. 1; magazyn: 1 osoba rano i wieczorem, w poniedziałki 2, po południu 0). `Required_Staff` = max(ceil(Footfall/60), suma stanowisk specjalnych); oryginał w `Required_Staff_Base` |
| Preferencje (zmiany, dni wolne) | kryterium „Preferencje” | `Preferred_Shifts`, `Preferred_Days_Off` (miękkie) |
| Niedostępność | studenci/zlecenie | `Unavailable_Weekdays` (twarde) |
| Za mało pracowników (9) | ~70 osobozmian/tydz., sobota ~21 osób | rozszerzenie do **26** (9 oryginalnych + 17 syntetycznych; interakcje z rozkładu normalnego dopasowanego do danych; na 18 i 22 osobach zostają braki obsady) |
| Więcej dni ruchu | skalowanie eksperymentów | `--extra-days N` (średnia/odch. z pary dzień tygodnia × zmiana) |
| Kurs INR→PLN | lepsze zrozumienie kosztów | parametr `Settings.inr_to_pln` (**wartość orientacyjna 0.0415 – podstaw kurs NBP**) |
| Święta, urlopy, historia sprzed horyzontu | realizm | **niezaimplementowane** (rozszerzenie) |

## 3. Ograniczenia twarde (`constraints.py`)
1. Jedna zmiana dziennie na pracownika, zmiana jednolita (bloki 6 h bez okienek) – wynika z reprezentacji.
2. **Twardy minimum obsady stanowisk specjalnych:** gdy `Required_Skill_k > 0`, na stanowisku k musi stać co najmniej
   1 osoba (kwalifikowana lub nie – brak kwalifikacji jest karany osobno, `unqualified`). Każda zmiana ma więc kasjera, a zmiany
   poranne i wieczorne magazyniera. Drugi magazynier w poniedziałki jest miękki (`shortage`); `Settings.full_hard_skills`
   (np. `frozenset({"warehouse"})`) czyni twardym cały wymagany stan danej umiejętności. Naruszenie = `station_minimum`.
3. Dostępność na zmianie (`Available_Shifts`) i w dzień tygodnia (`Unavailable_Weekdays`). Umiejętności (`Additional_Skills`) wchodzą tylko w przydział do stanowisk (miękko).
4. Dni niehandlowe (niedziele) – brak slotów.
5. Limit godzin tygodniowo: min(limit pracownika, 48 h z danych); UoP ≤ wymiar etatu.
6. **Tylko UoP:** odpoczynek dobowy ≥ 11 h (praktycznie zakazuje W→R dnia następnego; W→P daje 12 h)
   oraz tygodniowy ≥ 35 h nieprzerwanie w każdym tygodniu pn–nd. Luka musi mieścić się w jednym tygodniu
   (interpretacja ostrzejsza od prawnej – jest po bezpiecznej stronie). W praktyce: tydzień pn–sob wymaga
   soboty rano lub dnia wolnego.

## 4. Funkcja oceny (minimalizowana)

```
F = w_c · (Płace + Niewykorzystany_etat) / K_ref
  + w_s · (a·NieobsadzoneMiejsca + b·Nadmiar + c·OsobyBezUmiejętności) / ΣR
  + w_p · Punkty_preferencji / ΣR
  + w_e · Σ_{przypisania} (ruch_slotu/ruch_max) · (1 − interakcje/interakcje_max) / ΣR
  + w_h · LiczbaNaruszeńTwardych
```
- `Płace` = Σ stawka_slotu(PLN) · godziny · `Rate_Factor` · mnożnik kosztu pracodawcy (UoP 1.2048, zlecenie 1.0 – założenie).
- `Niewykorzystany_etat` – dla UoP: godziny poniżej nominalnego wymiaru tygodniowego (w pełnych zmianach, np. 36 h dla etatu) × stawka; etat jest płatny niezależnie od grafiku, więc zachęca do wykorzystania etatów przed zlecenia.
- **Stanowiska:** zmiana ma stanowiska z umiejętnością (kasa, magazyn; minima z `Required_Skill_*`) oraz `floor` (hala) =
  `Required_Staff` − suma minimów. Każdy obsadzony stoi na jednym stanowisku (brak podwójnego liczenia). Przydział dla zadanego
  składu zmiany jest wyznaczany dokładnie (`stations.py`).
- `NieobsadzoneMiejsca` – puste miejsca na stanowiskach (`a = 1.0`); `Nadmiar` – osoby ponad zapotrzebowanie (`b = 0.5`);
  `OsobyBezUmiejętności` – osoby na stanowisku z wymaganiem, którego nie spełniają (`c = 0.5`). Wymóg `c < a` jest sprawdzany w `Weights`.
  Skutek: osoba bez umiejętności obsadzi stanowisko tylko wtedy, gdy nie ma kogo wstawić zamiast pustego miejsca bez straty
  gdzie indziej; przy niedoborze osób stanowisko z umiejętnością zostaje raczej puste, a osoby stoją na hali.
- `Wydajność` – kara za słabszych pracowników w godzinach szczytu (waga ∝ ruch).
- `K_ref` = Σ wymagana_obsada · godziny · stawka; `ΣR` = Σ wymagana_obsada – normalizacje czynią składniki porównywalnymi.
- Wagi domyślne: `w_c=1, w_s=5, w_p=0.5, w_e=1, w_h=10000, a=1, b=0.5, c=0.5` (`Weights` w `evaluation.py`).
  Obsada ma wagę 5, bo brakująca osoba nie może się „opłacać” oszczędnością na płacy.
- Algorytmy zachowują ograniczenia twarde konstrukcyjnie; `w_h` zabezpiecza oceny grafików z zewnątrz (np. przyszłe krzyżowanie/mutacja w GA).

Uproszczenia: brak norm miesięcznych/okresu rozliczeniowego; święta poza niedzielami nie są uwzględnione.
