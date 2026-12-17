# Protokół doświadczeń

Pytanie główne dotyczy kosztu uzyskania poprawnego obrazu. Czy krótkie próby i doświadczenie z poprzednich zadań pozwalają oszczędzić czas i energię po doliczeniu kosztu decyzji? Punkt wyjścia stanowią [hipotezy H1, H2 i H3](rozprawa.md) oraz [plan wnioskowania](badania.md). Wszystkie progi w dołączonych konfiguracjach mają charakter pilotażowy.

## Kolejność prac

| Etap | Czynność | Warunek przejścia dalej |
| --- | --- | --- |
| 1. Dane | Sprawdzić `python -m experiments.catalog`, podglądy, licencje i zgodność skrótów z [metryką](../examples/benchmarks/catalog.json). | Sześć różnych widoków. Obie kamery R46 widzą ten sam model przy tych samych światłach. |
| 2. Poprawność | Uruchomić testy CPU, weryfikację MPI, później oba GPU i plany mieszane. Na każdej maszynie sprawdzić urządzenia przez `run.py doctor`. | Zgodność z CPU przy identycznej pracy. Raportować błędy również dla fragmentów obrazu. |
| 3. Wzorzec | Zwiększać liczbę próbek i głębokość niezależnie. Obliczyć dwa wzorce z różnymi ziarnami i trzeci o większej głębokości. | Błąd wzorca wyraźnie poniżej ustalonej tolerancji jakości, globalnie i w najtrudniejszych obszarach. |
| 4. Kalibracja | Osobno zmierzyć CPU, AMD, NVIDIA i koszty uruchomienia. Sprawdzić RAPL, liczniki GPU lub miernik całego hosta przy spoczynku i obciążeniu. | Odczyty obejmują identyczne domeny we wszystkich planach, a próby są dłuższe od rozdzielczości licznika. |
| 5. H3 | Przy stałych próbkach i głębokości porównać urządzenia osobno, udziały równe, proporcje po kalibracji oraz podział uwzględniający komunikację. | Oddzielna seria na jednej maszynie i na odrębnych węzłach. Zachować czas najwolniejszego urządzenia, koszty zebrania i energię alokacji. |
| 6. H1 i H2 | Zmieniać próbki, głębokość i plany. Porównać strategie przy równym limicie czasu, następnie przy równym limicie energii. | Osobne dane do selekcji i audytu. Rejestrować również brak wyboru, przekroczenie czasu i naruszenia jakości. |
| 7. Opłacalność | Zmierzyć rzeczywistą realizację decyzji dla jednego obrazu i dla serii. Porównać minimalny koszt i koszty uwzględniające historię. | Wyniki z wielu niezależnych alokacji i odłożonych rodzin. Przed badaniem końcowym zamrozić kod i progi. |

## Kontrola poprawności

```bash
python run.py test
mpiexec -n 2 python -m experiments.validation --out results/verify
mpiexec -n 2 python -m experiments.validation --profile configs/research/cluster-cpu.toml --out results/verify-cluster
```

Drugie polecenie sprawdza po cztery plany w [profilach widoków](../configs/benchmarks/subway-train.toml). Trzecie wymaga dwóch różnych hostów. Na klastrze użyj [właściwego uruchamiania](klaster.md). Dla lokalnej stacji AMD i NVIDIA rozpocznij od `python run.py verify configs/research/workstation.toml`. Pozostaw niezależne tolerancje dla zgodności implementacji przy tym samym ziarnie i jakości estymatora względem wzorca.

## Pomiar i niezależny audyt

```bash
python -m experiments.measure --profile configs/research/smoke.toml --seeds 514 515 --out results/pilot
python -m experiments.replay results/pilot --max-rmse 0.20 --budget-ms 2000 --fixed c004 --draws 10 --out results/time
python -m experiments.overview results/time --out results/time/overview.csv
```

W `measure` dodaj `--views` i listę identyfikatorów lub `--algorithms path` dla wybranego podzbioru. W MPI użyj `mpiexec -n 2 python -m experiments.measure --mpi --profile configs/research/mpi-check.toml --out results/distributed`. Skala profilu stacji roboczej jest dużo większa. Najpierw sprawdź pamięć i czas jednego kadru.

1. Każdy blok ma oddzielne ziarna strojenia, wzorca do wyboru, renderu testowego i dwóch wzorców audytowych. Dla wzorca o większej głębokości używa się ziarna pierwszego wzorca audytowego. To porównanie kontrolne. Dobór parametrów nie ma dostępu do wyników testowych.
2. Po rozgrzewce mierzone są fragmenty, pełna siatka i weryfikacja. W tych fazach losowana jest kolejność kandydatów w powtórzeniu. Kolejność faz pozostaje stała, więc w pomiarze końcowym trzeba dodatkowo przeplatać niezależne wykonania metod. `pilot` losuje wiersz w każdym z rozłącznych pasów i wykorzystuje osobny wzorzec obejmujący te wiersze.
3. `trials.csv` przechowuje surowe czasy, ziarna, przydziały i skróty. `measurements.json` rozróżnia medianę na obraz i sumę kosztów partii. `settings.json` przechowuje konfigurację, środowisko i sumy kontrolne. `audit.json` zawiera [błędy liniowego RGB](audyt.md). Przy `save_linear = true` zachowywane są także pełne obrazy testowe. Wzorce są zapisywane zawsze.
4. Najlepszy wariant wśród przebadanych dopuszczalnych konfiguracji z testu jest punktem odniesienia wyłącznie po wyborze. Jeżeli nie ma poprawnego planu, pozostaw wynik pusty. Raportuj błąd globalny, najgorszy kafel, szum referencji i różnicę po zwiększeniu głębokości. Porównuj oddzielnie AO i path tracing.

## Strategie w odtwarzaniu pomiarów

| Nazwa | Reguła |
| --- | --- |
| `fixed` | Ustalony z góry identyfikator. Bez kosztu strojenia nowego zadania. |
| `random-full` | Pełny wzorzec i pełne próby w losowej kolejności do wyczerpania budżetu. |
| `pilot` | Częściowy wzorzec i próby w tej samej kolejności, ograniczone do wybranych wierszy. |
| `transfer` | Bez dodatkowych prób używa najlepszego dopuszczalnego planu ze źródła. Nie wybiera niczego, gdy brak takiego planu. |
| `checked-transfer` | Sprawdza plan ze źródła na części celu i porównuje z dwoma innymi. Kończy wcześniej, jeśli po trzech obserwacjach plan ze źródła jest najlepszy wśród dopuszczalnych. W pozostałych przypadkach kontynuuje do limitu lub końca listy. Zwraca najlepszy dopuszczalny z poznanych planów. |
| `grid-unbounded` | Cała siatka strojenia bez limitu, osobna baza porównawcza. |

Wybór minimalizuje czas albo energię przy zadanym progu RMSE. W razie remisu decyduje identyfikator. `replay` porównuje zmierzone **partie**, w tym koszt wzorca do selekcji. Próba wykraczająca poza budżet wyczerpuje go bez ujawnienia wyniku. Drugiej jednostki kosztu nie można wtedy odtworzyć. Rozgrzewka, start procesu, budowa BVH, przygotowanie i samo działanie selektora nie wchodzą do tego limitu. Brak planu (`no_selection`) i przekroczenie progu (`quality_failure`) są oddzielnymi wynikami. Liczba losowań kolejności nie zwiększa liczby niezależnych pomiarów.

`decisions.csv` podaje też koszt pozyskania pełnej historii, stratę względną na teście i próg opłacalności względem planu stałego. Próg jest najmniejszą dodatnią liczbą wykonań, dla której oszczędność przewyższa koszt prób, przy gotowej historii i dwóch dopuszczalnych planach. Wariant z budową historii wymaga dodania `history_ms` lub `history_j`. `overview` grupuje wyniki osobno według ziarna, algorytmu, celu, rodzaju transferu i strategii. Mediana kosztu obejmuje tylko próby zakończone sukcesem i znika przy niepełnych kosztach. Oceniaj ją wraz z liczebnościami porażek.

`fronts.json` zawiera front czasu i błędu, a po podłączeniu liczników również czasu i energii przy zadanej jakości, czasu i przybliżonej średniej mocy oraz czasu, energii i błędu. Warunki pomiaru dla porównywanych źródeł i celów muszą być zgodne. Cztery pary wewnątrz rodzin i 26 par między rodzinami analizuj osobno. Przy walidacji na odłożonej rodzinie usuń wszystkie jej widoki z historii i strojenia parametrów metody.

## Rzeczywisty koszt decyzji i energia

```bash
python -m experiments.live --view bistro-interior --policy fixed --fixed c008 --max-rmse 0.20 --out results/fixed
python -m experiments.live --view bistro-interior --policy pilot --max-rmse 0.20 --out results/pilot-live
python -m experiments.live --view bistro-interior --policy grid --max-rmse 0.20 --out results/grid
python -m tools.audit results/pilot-live/output.rgb32f results/pilot/514/path/bistro-interior/audit_a.rgb32f results/pilot/514/path/bistro-interior/audit_b.rgb32f --deep results/pilot/514/path/bistro-interior/deep.rgb32f --width 48 --height 27 --tile 9 --out results/pilot-live/audit.json
```

`live` obejmuje utworzenie procesów roboczych, zainicjowanie urządzeń, wybór i zapis obrazu. Interpreter, uruchomienie MPI i wczytanie opisu sceny następują przed otwarciem okna. `completion_s` mierzy czas do zapisu wyniku, a `windows` obejmuje także sprzątanie i opcjonalne oczekiwanie. Rozpoczęcie i zakończenie odczytów na węzłach wiąże się z opóźnieniem komunikacji. `rendered` potwierdza uzyskanie obrazu, jakość ocenia osobny audyt. Identyczność kadru, profilu i ziaren trzeba sprawdzić przed porównaniem plików RGB32F. Wykonanie transferu z pełnym pomiarem okna oraz adaptacyjne sterowanie zegarami pozostają do implementacji.

Po skonfigurowaniu [liczników](energia.md) dla wszystkich urządzeń lub całych hostów użyj poniższego schematu. Skopiuj profil obok oryginału, uzupełnij `sources`, zachowaj poprawne względne ścieżki i ustaw `batch = 1` dla `live`. Poniższe 100 J, 0,06 i 30 s to przykłady składni. Próg i identyfikator planu ustal przed serią.

```bash
python -m experiments.measure --profile configs/research/metered.toml --require-energy --out results/energy
python -m experiments.replay results/energy --budget-j 100 --max-rmse 0.06 --objective time_ms --fixed c004 --out results/energy-limit
python -m experiments.replay results/energy --budget-ms 30000 --max-rmse 0.06 --objective energy_j --fixed c004 --out results/time-limit
python -m experiments.live --profile configs/research/metered.toml --view subway-train --policy pilot --objective energy_j --max-rmse 0.06 --deadline-s 30 --require-energy --out results/deadline
```

Opcja `--deadline-s` wydłuża obserwację do wspólnego terminu, jeśli zadanie zakończyło się wcześniej. Przekroczenie terminu jest rejestrowane, program nie przerywa obliczeń. Aby porównać race-to-idle i pace-to-idle, zachowaj tę samą pracę i próg jakości, zmień pojedyncze ustawienie sprzętu przed startem i zanotuj faktyczne zegary, limit mocy oraz temperatury. Zmierz energię całej alokacji razem z bezczynnością. Przy zbyt krótkich oknach użyj dłuższych zadań lub zewnętrznego pomiaru serii. Nie ekstrapoluj poboru energii z TDP.

## Co dalej po pilotażu

1. Zwiększ rozdzielczość i liczbę próbek referencji. Dla każdego z sześciu kadrów sprawdź, czy podwojenie liczby próbek i limitu odbić zmienia klasyfikację rozwiązań. Wyznacz osobne progi dla AO i path tracingu.
2. Porównaj losowanie wierszy z próbkowaniem kafli przy tym samym koszcie. Rejestruj niepewność decyzji blisko progu. Szczególnej uwagi wymagają jasne obszary Intel New Sponza i lokalne błędy na peronie.
3. Na stacji pomierz pojedyncze karty, obie karty i udział CPU. Na klastrze wykonaj [skalowanie](skalowanie.md) oraz porównaj rzeczywiste czasy komunikacji z prognozą. Do oceny H3 trzeba opracować i zweryfikować regułę aktualizacji wag korzystającą z tych kosztów.
4. Dopiero po tych kontrolach dobierz liczebność prób, zamroź metody i odłóż nowe przypadki do walidacji. Osobno wykazuj przypadki, w których strojenie się nie opłaca.
