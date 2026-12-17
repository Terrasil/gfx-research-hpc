# Jak czytać dołączone dane

Pomiary wykonano pod Linuksem na jednym hoście, przy użyciu Pythona 3.12.16, mpi4py 4.1.2, Open MPI 5.0.7 i GCC 14.2. Użyto TCP na interfejsie lokalnym z pominięciem transportu pamięci współdzielonej w warstwie danych. Nie mierzono energii. W tym środowisku biblioteka hwloc nie miała dostępu do pełnej topologii procesora w sysfs. Wyłączono przypinanie procesów MPI. Czasy stanowią test techniczny i nie służą do wyciągania wniosków o skalowaniu klastra.

| Pliki | Co sprawdzono |
| --- | --- |
| [Galeria z pięciu plików OBJ](mpi_gallery/report.html) | Path tracing, 176 × 99, 16 konfiguracji na dwóch rangach z osobnymi katalogami. Druga ranga nie miała lokalnej kopii sceny. [Weryfikacja poprawności](verify_gallery.json) obejmuje wszystkie cztery plany. |
| [Obraz galerii](gallery.png) | Oddzielny render 960 × 540 przy 768 próbkach na piksel i limicie pięciu odbić. Dwie rangi po cztery wątki CPU obliczyły po 270 wierszy. [Polecenie odtwarzające obraz](../docs/sceny.md) zawiera wszystkie ustawienia. |
| [Raport dwóch rang](mpi_tcp/report.html) | Path tracing, 156 × 101, 16 konfiguracji. Każda ranga działała w osobnym katalogu. Kopia drugiego procesu nie zawierała katalogów konfiguracji ani wyników. |
| [Raport trzech rang](mpi3/report.html) | AO, 132 × 83, osiem konfiguracji, w tym obliczenia tylko na rangach 1 i 2. |
| [Weryfikacja dwóch rang](verify_mpi.json) i [trzech rang](verify_mpi3.json) | Dla wszystkich planów obrazy pełne i wybrane wiersze odpowiadały bitowo wzorcowi CPU o identycznych parametrach. |
| [Kalibracja](calibrate_mpi.json) | Niezależne czasy dwóch rang i wstępne wagi rozdziału pracy. |
| [Porównanie strategii](study/comparisons.csv) | Próbna seria dla ziarna 11 obejmująca siatkę, losowanie, pomiar częściowy oraz przeniesienie wyników z innej sceny. |

W serii `mpi_tcp` wariant z równymi wagami przydzielił rangom odpowiednio 51 i 50 wierszy. Ranga 1 przekazała 50 × 156 × 12 = 93 600 bajtów RGB na obraz. Wariant z wagami 1 i 2 przydzielił 34 i 67 wierszy. Druga ranga przekazała 125 424 bajty. Sprawdź kolumny `row_counts` oraz `remote_bytes` w [danych źródłowych](mpi_tcp/trials.csv). Dla ustalonej liczby próbek i głębokości wszystkie cztery plany wytworzyły identyczne skróty SHA-256 obrazów.

## Powtórzenie testu na jednej maszynie z Open MPI

Uruchom w Bash z głównego katalogu projektu. Poniższe parametry transportu są przeznaczone wyłącznie do lokalnego testu TCP. Praca na osobnych serwerach wymaga interfejsu osiągalnego z obu węzłów. Wtedy zastosuj [instrukcję klastra](../docs/klaster.md).

```bash
local_mpi=(mpiexec --bind-to none --oversubscribe --mca pml ob1 --mca btl self,tcp --mca btl_tcp_if_include lo)
"${local_mpi[@]}" -n 2 python -m gfxhpc.mpi verify configs/mpi_gallery.toml
"${local_mpi[@]}" -n 2 python -m gfxhpc.mpi run configs/mpi_gallery.toml --out results/mpi_gallery
"${local_mpi[@]}" -n 2 python -m gfxhpc.mpi verify configs/mpi.toml --references
"${local_mpi[@]}" -n 2 python -m gfxhpc.mpi run configs/mpi.toml --out results/mpi_tcp
"${local_mpi[@]}" -n 3 python -m gfxhpc.mpi verify configs/mpi3.toml
"${local_mpi[@]}" -n 3 python -m gfxhpc.mpi run configs/mpi3.toml --out results/mpi3
"${local_mpi[@]}" -n 2 python -m gfxhpc.mpi study configs/mpi.toml --seeds 11 --out results/study
```

Zwykły test lokalny uruchamia procesy w jednym katalogu. Dodatkowy test osobnych katalogów wykonano przez uruchomienie drugiej rangi z kopii źródeł i pliku wykonywalnego CPU. Wszystkie dane wynikowe powstały w katalogu rangi 0.

## Duże modele

Pięć kadrów powstało na CPU w rozdzielczości 384 × 216, przy 24 próbkach na piksel i limicie głębokości 3. Zastosowano wspólny materiał rozproszony. [Katalog scen](../docs/katalog.md) zawiera autorów, warunki licencyjne i opis przekształceń. [Metadane obrazów](benchmarks/catalog.json) wiążą każdy kadr z geometrią i kamerą. Sąsiednie pliki JSON podają czas etapów w milisekundach oraz skrót liniowego RGB przed zapisem PNG.

| Scena | Podgląd i zapis wykonania |
| --- | --- |
| Sponza | [PNG](benchmarks/sponza.png) i [JSON](benchmarks/sponza.json) |
| Intel New Sponza | [PNG](benchmarks/sponza-intel.png), [JSON](benchmarks/sponza-intel.json) i [kontrola dwóch rang MPI](benchmarks/verify-intel.json) |
| Emerald Square | [PNG](benchmarks/emerald-square.png) i [JSON](benchmarks/emerald-square.json) |
| Bistro Exterior | [PNG](benchmarks/bistro-exterior.png) i [JSON](benchmarks/bistro-exterior.json) |
| Bistro Interior | [PNG](benchmarks/bistro-interior.png) i [JSON](benchmarks/bistro-interior.json) |
| Autorski peron, odrębna scena z materiałami | [Platform](platform.png) |

Przykładowe odtworzenie obrazu po przygotowaniu danych i zbudowaniu CPU.

```bash
python run.py render scenes/benchmarks/sponza-intel.toml --algorithm path --width 384 --height 216 --threads 7 --samples 24 --depth 3 --seed 514 --out results/intel.png
```

## Wybór konfiguracji na przykładzie Bistro Interior

[Profil do odtworzenia](../configs/benchmarks/bistro-interior.toml) zawiera cztery plany wykonania na dwóch rangach MPI. Badane są dwie liczby próbek i dwie głębokości ścieżek. Wymiary 96 × 54 i próg RMSE 0,20 dobrano do testu technicznego. Oba cele to czas oraz RMSE. Określenie „zachowane” oznacza obecność konfiguracji z frontu pełnego przeszukania wśród wybranych do pełnej oceny. Front wyznaczono spośród konfiguracji dopuszczalnych.

| Strategia | Pełne konfiguracje | Zachowane z frontu | Czas wyszukiwania | Osobno referencja |
| --- | ---: | ---: | ---: | ---: |
| [Pełna siatka](bistro/grid/report.html) | 16 | 2 z 2 | 68,23 s | 43,18 s |
| [Ocena na 9 wierszach](bistro/pilot/report.html) | 4 | 2 z 2 | 27,62 s | 39,70 s |
| [Losowanie](bistro/random/report.html) | 4 | 0 z 2 | 21,79 s | 41,51 s |

Porównania [wyboru na części obrazu](bistro/compare_pilot.json) oraz [losowania](bistro/compare_random.json) pokazują koszt i błędy wyboru. W próbie częściowej sama referencja zajęła więcej czasu niż wyszukiwanie. W innym [teście małej sceny](study/comparisons.csv) ocena częściowa zajęła więcej czasu niż siatka. Jedno ziarno i jeden host przy zmiennym obciążeniu nie wystarczają do oceny skuteczności metody. Próby powstały w ustalonej kolejności, bez kontroli temperatur i bez pomiaru energii. W dalszych badaniach stosuj [plan niezależnej weryfikacji](../docs/badania.md).

```bash
for strategy in grid pilot random; do
    mpiexec -n 2 --bind-to none python -m gfxhpc.mpi run configs/benchmarks/bistro-interior.toml --strategy "$strategy" --out "results/bistro/$strategy"
done
python run.py compare results/bistro/grid results/bistro/pilot
python run.py compare results/bistro/grid results/bistro/random
```

## Erozja

Dla mapy 256 × 256 i 40 kroków obliczeń float64 na trzech rangach uzyskano RMSE równe 0 względem obliczeń lokalnych. Wymieniono 327 680 bajtów wysokości między pasami. Zobacz [przebieg lokalny](terrain-local.json), [przebieg rozproszony](terrain-mpi.json) i [definicje miar](../docs/teren.md).
