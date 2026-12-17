# Erozja termiczna terenu na CPU

[Przykład symulacji](../examples/terrain.py) reprezentuje zadania, w których kolejny krok zależy od danych sąsiadów. W renderowaniu niezależnych pikseli można dzielić obraz bez wymiany promieni między procesami. Tutaj każda granica podziału wymaga przesłania dwóch wierszy w każdym kroku. Porównanie obu zastosowań pozwala sprawdzić, czy strategia dobrana do renderingu działa również przy częstej komunikacji.

## Pierwsze uruchomienie

Program korzysta z NumPy. Do obliczeń rozproszonych potrzebne są też MPI i mpi4py. Wszystkie polecenia wykonaj z głównego katalogu projektu. Wariant z MPI używa bezpośrednio komunikatora `MPI.COMM_WORLD`, więc każda ranga wykonuje całą pętlę w tej samej kolejności.

```bash
python -m pip install numpy
python -m examples.terrain --width 512 --height 512 --steps 50 --save results/terrain.npy
python -m pip install -r requirements-mpi.txt
mpiexec -n 2 --bind-to none python -m examples.terrain --mpi --width 512 --height 512 --steps 50 --reference results/terrain.npy
```

Pierwszy przebieg zapisuje mapę wysokości w pliku NPY. Wybierz nową ścieżkę dla każdego zapisu. Drugi porównuje wynik rozproszony z mapą lokalną. Opcja `--bind-to none` służy do próby technicznej z Open MPI na jednym hoście. Przy pomiarach wydajności jawnie przydziel procesom rdzenie. Dostęp do różnych hostów opisuje [konfiguracja klastra](klaster.md).

Domyślna mapa jest proceduralna. Każdy proces zna swój globalny zakres wierszy i pozycję początku bloku w generatorze PCG64. Na różnych platformach biblioteki matematyczne mogą nieco inaczej obliczać składowe sinusoidalne. Do porównania różnych architektur użyj tego samego pliku wejściowego i sprawdź jego sumę kontrolną.

Własną mapę podaj przez `--input`. Plik musi zawierać dwuwymiarową tablicę wartości rzeczywistych, bez braków i nieskończoności. Usuń wcześniej znaczniki brakujących danych w modelu wysokościowym. Wymiary pochodzą z pliku. Tylko ranga 0 odczytuje dane i rozdziela je operacją `Scatterv`.

```bash
python -m examples.terrain --input dem.npy --dtype float64 --steps 100 --save results/dem64.npy
mpiexec -n 3 python -m examples.terrain --mpi --input dem.npy --dtype float32 --steps 100 --reference results/dem64.npy
```

## Model obliczeniowy

W każdej parze poziomych lub pionowych sąsiadów definiujemy różnicę wysokości `d = h₁ − h₂`. Transfer z pierwszej komórki do drugiej wynosi `rate × (d − clip(d, −threshold, threshold))`. Ujemny wynik oznacza przepływ w przeciwnym kierunku. Wszystkie transfery w kroku powstają ze starej mapy. Każdy transfer pomniejsza jedną wysokość i powiększa drugą o tę samą wartość.

* Domyślny próg `--threshold 0.05` wyraża różnicę wysokości. Przy kwadratowej siatce o kroku przestrzennym Δx można zadać próg Δx · tan(θ), jeśli θ jest założonym kątem spoczynku, a wysokość i odległość używają tych samych jednostek.
* Współczynnik `--rate 0.2` musi należeć do przedziału (0, 0,25]. Każda komórka ma najwyżej czterech sąsiadów. Nawet przy zerowym progu ich łączna waga nie przekracza jedności.
* Brzegi są zamknięte. Na zewnętrznej krawędzi siatki transfer wynosi zero. Każda ranga posiada przynajmniej jeden wiersz oraz dwa pomocnicze wiersze brzegowe. Operacje `Sendrecv` aktualizują te wiersze przed każdym krokiem. Dla wysokości niepodzielnej przez liczbę procesów pierwsze rangi otrzymują po jednym dodatkowym wierszu.
* Jest to uproszczona relaksacja wysokości do generowania terenu. Parametry i długość kroku wymagają niezależnej kalibracji przed interpretacją fizyczną. Zgodność z przebiegiem lokalnym sprawdza poprawność podziału i precyzję obliczeń.

## Co zwraca ranga 0

| Pole JSON | Znaczenie |
| --- | --- |
| `loop_max_s` | Maksimum lokalnego czasu pętli po barierze startowej, z wymianą brzegów. Redukcja MPI.MAX następuje po zatrzymaniu zegarów. |
| `ranks` | Host, liczba wierszy, czas obliczeń razem z komunikacją, czas obsługi brzegów i sumy wysokości dla każdego pasa. |
| `halo_max_s` | Największy spośród procesów łączny czas obsługi brzegów. Obejmuje kopiowanie brzegów zewnętrznych, narzut Pythona i oczekiwanie na sąsiadów. |
| `halo_payload_bytes` | Łączna liczba bajtów wysokości wysłanych podczas mierzonej pętli. Dla P rang, szerokości W i K kroków wynosi 2 · (P − 1) · W · K · rozmiar liczby. Nie zawiera narzutu protokołu, dystrybucji wejścia ani zbierania wyniku. |
| `updates_per_s` | Szerokość razy wysokość razy liczba kroków, podzielone przez `loop_max_s`. |
| `sum_drift` | Globalna różnica sum wysokości po i przed symulacją. Dla stałego pola komórki i zamkniętych brzegów powinna być bliska zeru w granicach błędów zaokrągleń. W pojedynczym pasie transfer do sąsiadów zmienia tę sumę. |
| `rmse`, `max_abs_error` | Błąd wysokości względem podanego pliku `--reference`. Program nie sprawdza zgodności parametrów symulacji z pochodzeniem tej mapy. |
| `root_total_s` | Czas na koordynatorze od przygotowania wejścia przez rozgrzewkę i symulację po zebranie statystyk oraz opcjonalne porównanie i zapis. Pomija uruchomienie interpretera, inicjalizację MPI i drukowanie JSON. |

`--warmup` domyślnie wykonuje jeden krok i odtwarza mapę początkową przed pomiarem. Pełny wynik wraca do rangi 0 przez `Gatherv` tylko przy `--save` lub `--reference`. Utrzymuj taką samą politykę zapisu podczas porównywania czasów całkowitych. Maksima czasów pętli i komunikacji mogą pochodzić z różnych rang. Udział wymiany brzegów oblicz dla każdego procesu z jego własnych `halo_s` i `loop_s`.

## Eksperyment na klastrze

1. **Poprawność.** Porównaj obliczenia bez MPI oraz z 1, 2 i 3 rangami MPI przy tej samej precyzji. Sprawdź podział nierówny i przypadek jednego wiersza na proces. Wykonaj `python -m unittest discover -s tests -p test_terrain.py` oraz `python tests/mpi_terrain.py`. Przy lokalnej próbie Open MPI można dodać przed drugim poleceniem `MPIEXEC_FLAGS="--bind-to none --oversubscribe"`.
2. **Skalowanie silne.** Utrzymuj stałą mapę np. 4096 × 4096 i 100 kroków. Zmieniaj liczbę rang od 1 przez 2 i 4 do 8 w miarę dostępności zasobów. Bazą jest uruchomienie z jedną rangą MPI. Dla median czasu T raportuj przyspieszenie T₁/Tₚ i wydajność równoległą T₁/(P · Tₚ) na jednakowych rdzeniach. Oddziel porównania wewnątrz jednego hosta od prób między węzłami.
3. **Skalowanie słabe.** Utrzymuj np. 2048 kolumn, 512 wierszy na rangę i tę samą liczbę kroków. Ustaw globalną wysokość na 512 · P. Zestawiaj T₁/Tₚ i przepustowość. Zapisz liczbę sąsiadów każdej rangi. Dla P = 1 nie występuje ruch brzegowy. Dla P ≥ 3 wewnętrzne pasy wymieniają dane w dwóch kierunkach.
4. **Jakość i koszt.** Przy stałej liczbie kroków i rozdzielczości porównaj float32 z referencją float64. Ograniczaj błąd wysokości i dryf sumy. Przy ocenie wyglądu terenu sprawdź również różnice normalnych. Zmiana liczby kroków modyfikuje stopień relaksacji. Zdefiniuj oczekiwany stan docelowy przed potraktowaniem liczby kroków jako zmiennej strojenia.
5. **Powtarzalność.** Powtarzaj pomiary w losowej kolejności, zapisuj medianę i rozrzut, mapowanie procesów na rdzenie, rozmieszczenie NUMA, wersje NumPy i MPI, ziarno oraz obciążenie węzłów. Porównaj więcej niż jedną mapę. Przy badaniu transferu odłóż część niezależnych obszarów terenu do oceny końcowej.
6. **Energia.** Przykład mierzy czas i zgodność wyników. Do badań energii potrzebujesz niezależnego pomiaru dla każdego fizycznego węzła w uzgodnionym oknie. Licznik wspólny dla kilku rang odczytaj raz. Osobno raportuj energię pętli i całego zadania, w tym koszt doboru parametrów. Przy stałej jakości porównuj dżule na gotową mapę. Szczegóły zakresu pomiaru podaje [opis liczników](energia.md).

Porównanie blokującej wymiany brzegów z nieblokującą wymianą nakładającą obliczenia wnętrza na komunikację stanowi kolejny eksperyment. Zachowaj identyczny schemat numeryczny i sprawdzaj błąd na styku pasów. Wariant bazowy używa blokujących wywołań MPI i obliczeń NumPy na CPU.
