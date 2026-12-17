# Skalowanie renderowania przez MPI

[Program pomiarowy](../experiments/scaling.py) służy do sprawdzenia, jak liczba jednakowych zasobów zmienia czas renderowania ustalonego kadru. Na każdym węźle działa jedna ranga MPI z jednym urządzeniem. Wszystkie rangi używają tego samego modelu, widoku, ziarna, algorytmu, głębokości i ustawień urządzenia. Ranga 0 także oblicza swoją część obrazu. Przygotuj binaria i [bufory scen](katalog.md) na każdym węźle.

| Tryb | Zmiana przy p rangach | Wskaźniki |
| --- | --- | --- |
| Silne, `strong` | Obraz i liczba próbek pozostają stałe. Porównanie wymaga zgodności SHA-256 liniowego obrazu z przebiegiem jednej rangi. | Przyspieszenie T₁ / Tₚ i sprawność T₁ / (p · Tₚ) |
| Słabe względem próbek, `weak` | Dla W × H pikseli i S próbek na piksel w wariancie bazowym obliczamy p · S próbek na piksel. Przy H podzielnym przez p każda ranga ma W · H · S próbek pierwotnych. | Sprawność T₁ / Tₚ i przepustowość W · H · p · S / Tₚ, gdy Tₚ podano w sekundach |

W drugim teście utrzymujemy ten sam kadr i proporcje obrazu. Jakość oraz skrót wyniku mogą się zmienić. Przy większym p każda ranga odsyła mniej wierszy. Taki eksperyment bada skalowanie względem liczby próbek przy ustalonym rozmiarze bufora wynikowego. Skalowanie względem rozdzielczości wymaga innej serii. Jedna próbka pierwotna może wygenerować różną liczbę promieni wtórnych, więc równy przydział próbek nie gwarantuje identycznego czasu pracy.

## Szybka kontrola na jednym komputerze

W Bash z Open MPI, po zbudowaniu CPU i przygotowaniu Bistro Interior, uruchom poniższe polecenia. Opcja `--allow-local` pozwala na kilka rang CPU na jednym hoście. Pomiń ją w pomiarach klastrowych. Program zapisuje nowy plik i odmawia nadpisania już istniejącego.

```bash
for mode in strong weak; do
    for p in 1 2; do
        mpiexec -n "$p" --bind-to none python -m experiments.scaling run \
            --view bistro-interior --mode "$mode" --allow-local \
            --width 48 --height 24 --samples 2 --depth 2 --threads 2 \
            --repeats 3 --out "results/$mode-$p.json"
    done
    python -m experiments.scaling summary "results/$mode-1.json" "results/$mode-2.json"
done
```

## Właściwy pomiar między węzłami

Przykład dotyczy alokacji co najmniej czterech jednakowych węzłów i Open MPI. Dopasuj wiązanie rdzeni do topologii NUMA. Ustal i zapisz wersje sterowników, częstotliwości, limity mocy, obciążenie sieci i warunki termiczne. Zapisz te warunki osobno, a w `--profile` podaj ich identyfikator. Pole jest etykietą i nie zmienia ustawień sprzętu.

```bash
for p in 1 2 4; do
    mpiexec -n "$p" --map-by ppr:1:node:PE=8 --bind-to core \
        python -m experiments.scaling run --mode strong --view sponza-intel \
        --width 1280 --height 720 --samples 16 --depth 4 --threads 8 \
        --warmup 2 --repeats 9 --profile cpu8-stock \
        --out "results/cluster/strong-$p.json"
done
python -m experiments.scaling summary results/cluster/strong-*.json
```

- Dla skalowania słabego wybierz `--mode weak` i zmień nazwy plików. W obu trybach punktem odniesienia jest przebieg z jedną rangą w tym samym trybie MPI.
- Dla AO użyj `--algorithm ao --depth 1`. Zbierz osobne serie dla każdego widoku i algorytmu. Dla HIP AMD, CUDA lub HIP NVIDIA zastąp `--threads 8` odpowiednio przez `--backend amd --block 256`, `--backend cuda --block 256` albo `--backend nvidia --block 256`. Wybierz lokalny indeks GPU przez `--index`. Upewnij się, że każda ranga ma przydzielone urządzenie wyłącznie dla siebie.
- Zachowaj identyczne ustawienia i pliki wykonywalne w obrębie serii. Program rejestruje tożsamość sprzętu, binariów, kodu i widoku. Rozpoznanie odrębnych hostów opiera się na nazwach z MPI. Sprawdź również alokację fizycznych maszyn. Dla różnych klas sprzętu porównuj plany heterogeniczne oddzielnie.
- Podane liczby powtórzeń i rozmiary to parametry startowe. Powtarzaj niezależne alokacje, zmieniaj kolejność liczby rang w kolejnych blokach i zbieraj oddzielne zestawienia. Porównuj te same ziarna parami. Dla testu słabego sprawdź wynik także na jednej randze z dokładnie p · S próbkami.

## Interpretacja pomiarów

Tₚ to mediana `time_ms` z mierzonych powtórzeń. Każde powtórzenie obejmuje pojedynczy obraz od bariery startowej do zakończenia bariery końcowej, wraz z komunikacją, odczytem wyniku urządzenia, zebraniem RGB i składaniem obrazu na randze 0. Obliczenie skrótu wyniku następuje po zatrzymaniu zegara. Zobacz [definicje miar](metodyka.md).

| Pole | Interpretacja |
| --- | --- |
| `mad_ms` | Mediana odchyleń bezwzględnych od mediany czasu obrazu w pojedynczej alokacji. |
| `prepare_ms` | Odrębny czas przygotowania wierszy i geometrii po otwarciu wykonawców. Obejmuje pierwszą budowę BVH. Nie obejmuje startu programu ani wcześniejszej walidacji modelu. |
| `collect_ms` | Mediana czasu zajętego przez zbieranie i odtwarzanie obrazu na randze 0. Może zawierać oczekiwanie. |
| `remote_bytes` | Liczba bajtów RGB odebranych przez rangę 0 od innych rang na obraz, bez narzutu MPI i komunikatów sterujących. W teście lokalnym transfer może przebiegać przez pamięć współdzieloną. |
| `imbalance` | Mediana z wartości max(tᵢ) / średnia(tᵢ) − 1 obliczonych dla kolejnych obrazów. tᵢ to czas pojedynczego wykonawcy. Zero oznacza równe czasy pracy. |

Nie dodawaj czasu zbierania do czasu obrazu po raz drugi. Ten pomiar opisuje serię w rozgrzanym środowisku. Dla zadania jednorazowego zmierz także start, wczytanie i zapis. Skrypt nie odczytuje liczników energii. Wykorzystaj [osobny pomiar zużycia energii](energia.md) dla takiej samej pracy, np. sumę przyrostów liczników zasilania wszystkich węzłów w uzgodnionym oknie. Nie wnioskuj o zużyciu energii z samego przyspieszenia.
