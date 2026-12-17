# GFX Research HPC

**Multi-objective optimization of parallel rendering on heterogeneous HPC systems**

Jak dobrać liczbę próbek, głębokość ścieżek i podział pracy między CPU i GPU, żeby koszt strojenia nie przekreślił oszczędności? Projekt pozwala porównać czas i energię potrzebne do uzyskania obrazu przy ustalonym progu błędu. Decyzję można sprawdzić na pełnej klatce z niezależnym ziarnem losowym.

Python odpowiada za doświadczenia, pomiary i MPI. C++17, HIP i CUDA realizują path tracing oraz ambient occlusion (AO). Osobna biblioteka [HIPHPCLib](https://github.com/Terrasil/hiphpclib) udostępnia wspólne mechanizmy wykonania i pomiarów. Sceny, algorytmy i hipotezy należą do tego projektu.

[Uruchomienie](#uruchomienie) · [Pomiary](examples/README.md) · [Protokół badań](docs/plan.md) · [Temat rozprawy](docs/rozprawa.md) · [Hipotezy i metodyka](docs/badania.md) · [Klaster i Slurm](docs/klaster.md)

## Sceny do badań

| Intel New Sponza | Amazon Bistro Interior |
| --- | --- |
| ![Intel New Sponza](examples/benchmarks/sponza-intel.png) | ![Amazon Bistro Interior](examples/benchmarks/bistro-interior.png) |
| **NVIDIA Emerald Square** | **Amazon Bistro Exterior** |
| ![NVIDIA Emerald Square](examples/benchmarks/emerald-square.png) | ![Amazon Bistro Exterior](examples/benchmarks/bistro-exterior.png) |
| **Subway R46 Platform · peron** | **Subway R46 Train · wnętrze wagonu** |
| ![Peron przy wagonie R46](examples/benchmarks/subway-platform.png) | ![Wnętrze wagonu R46](examples/benchmarks/subway-train.png) |

Wszystkie podglądy powstały w tym rendererze na CPU przy 384 × 216 pikselach, 24 próbkach na piksel i limicie głębokości 3. Zastosowano wspólny materiał rozproszony bez tekstur. W obu ujęciach [metra R46](docs/subway.md) zmienia się tylko kamera. Sześć kadrów obejmuje cztery rodziny scen i pięć buforów geometrii. [Źródła, autorzy, licencje i zmiany w modelach](docs/katalog.md) dotyczą również tych podglądów.

## Uruchomienie

Umieść katalogi `hiphpclib` i `gfx-research-hpc` obok siebie. Rozpakuj `gfx-hpc-scenes.zip` **w katalogu z plikiem `run.py`**. Jeśli masz już poprzedni komplet czterech widoków, wystarczy dołożyć `subway-r46.zip` w tym samym miejscu. Zasoby pozostają poza Git. [Katalog scen](docs/katalog.md) opisuje również konwersję ze źródeł.

W aktywnym środowisku Python 3.11 lub nowszym, z kompilatorem C++17, wykonaj poniższe polecenia w katalogu projektu. W systemie Linux zamień `py` na `python3`.

```powershell
py -m pip install ../hiphpclib
py run.py build cpu
py -m experiments.catalog
py run.py render assets/views/subway-platform.toml --width 384 --height 216 --samples 24 --depth 3 --seed 514 --out results/platform.png
py run.py render assets/views/subway-train.toml --width 384 --height 216 --samples 24 --depth 3 --seed 514 --out results/train.png
```

`experiments.catalog` sprawdza sześć widoków i zwraca błąd przy braku zasobu. Domyślna lista nie zawiera modeli zastępczych. Do własnego ujęcia użyj [opisu scen i API](docs/sceny.md).

## Pierwsze doświadczenie na CPU

```powershell
py run.py test
py -m experiments.measure --seeds 514 515 --out results/smoke
py -m experiments.replay results/smoke --budget-ms 2000 --max-rmse 0.20 --fixed c004 --draws 10 --out results/decisions
py -m experiments.live --view bistro-interior --policy pilot --max-rmse 0.20 --out results/live
```

Do krótkiego sprawdzenia dodaj `--views subway-platform subway-train --algorithms path` do polecenia `measure`. Każdy przebieg wymaga nowego katalogu wyjściowego. [Profil kontrolny](configs/research/smoke.toml) celowo używa tylko 48 × 27 pikseli. Odtworzenie samych decyzji z dołączonych wyników jest możliwe bez modeli i bez ponownego renderowania.

```powershell
py -m experiments.replay examples/pilot --budget-ms 2000 --max-rmse 0.20 --fixed c004 --draws 10 --out results/replay
```

| Moduł | Co sprawdza |
| --- | --- |
| [measure](experiments/measure.py) | Klatka i wybrane wiersze, osobne referencje do strojenia i audytu, czas oraz opcjonalne odczyty energii |
| [replay](experiments/replay.py) | Wybór przy limicie sekund lub dżuli, porażki, transfer, fronty Pareto i liczba użyć planu potrzebna do odzyskania kosztu prób |
| [live](experiments/live.py) | Pojedyncze wykonanie od otwarcia okna pomiarowego po wybór i zapis obrazu, opcjonalne oczekiwanie do terminu |
| [validation](experiments/validation.py) | Porównanie różnych podziałów pracy z CPU przy identycznych próbkach, dla pełnego obrazu i części wierszy |
| [scaling](experiments/scaling.py) | Skalowanie silne i słabe względem liczby próbek, czas zbierania danych i nierównowaga pracy |
| [audit](tools/audit.py) | Błąd całej klatki i najgorszego kafla, szum referencji i zmiana wyniku po zwiększeniu głębokości |

## Praca rozproszona

Przygotuj zgodne środowiska MPI, Pythona, bibliotekę, binaria urządzeń i bufory na wszystkich węzłach. Poniżej test dwóch procesów na jednym komputerze z Open MPI.

```bash
python3 -m pip install -r requirements-mpi.txt
mpiexec -n 2 --bind-to none python3 -m experiments.validation --out results/validation
mpiexec -n 2 --bind-to none python3 -m experiments.measure --mpi --profile configs/research/mpi-check.toml --views subway-train --algorithms path --out results/mpi
```

Przykłady na odrębne węzły zawierają [profil CPU](configs/research/cluster-cpu.toml) i [profil AMD oraz NVIDIA](configs/research/cluster-gpu.toml). Wymuszają różne hosty. Sprawdź [uruchomienie na klastrze](docs/klaster.md), [skalowanie](docs/skalowanie.md) oraz [pomiar energii](docs/energia.md). Oddzielny [przykład erozji termicznej](docs/teren.md) służy do badania wymiany brzegów.

## Co obejmują wyniki

W [przykładach](examples/README.md) są surowe pomiary na CPU, walidacja MPI na jednym hoście i odtworzenie decyzji przy zadanym budżecie. Brak licznika daje `null`. Polecenia `measure` i `live` z opcją `--require-energy` odrzucają profil bez źródeł energii. Przed badaniem na GPU i na wielu fizycznych węzłach trzeba zweryfikować konfigurację sprzętu i liczników.

## AMD, NVIDIA i obie karty jednocześnie

Główny zestaw przykładowy to CPU, HIP dla AMD i natywna CUDA dla NVIDIA. Każdy backend działa w osobnym procesie. Kod geometrii, kamery, materiałów i całki jest wspólny. Kompilacja wersji CPU nie wymaga żadnego SDK GPU.

| Cel | Polecenie | Narzędzia |
| --- | --- | --- |
| CPU | `py run.py build cpu` | C++17, np. MinGW-w64 GCC |
| AMD | `py run.py build amd` | HIP SDK lub ROCm z `hipcc` i obsługiwaną kartą |
| NVIDIA | `py run.py build cuda` | CUDA Toolkit z `nvcc` i obsługiwanym przez niego kompilatorem hosta |
| NVIDIA przez HIP | `python3 run.py build nvidia` | Środowisko z nagłówkami HIP dla platformy NVIDIA, HIPCC i CUDA |

Na Windows dla `nvcc` wybierz konsolę deweloperską z odpowiednim kompilatorem MSVC. Możesz wykonać polecenia budowania CPU i GPU w osobnych terminalach z różnym PATH. Każdy zapisuje osobny plik w `build/bin`. Podanie `--arch` jest opcjonalne, np. `--arch sm_86` dla pasującego modelu NVIDIA. Dla HIP AMD podaje się właściwy identyfikator `gfx...`. Po zmianie sterowników lub SDK ponownie zbuduj odpowiedni backend.

```powershell
py run.py doctor
py run.py verify configs/research/workstation.toml
py run.py calibrate configs/research/workstation.toml
py run.py run configs/research/workstation.toml --strategy pilot --out results/mixed
```

1. Sprawdź model, numer urządzenia i adres PCI. Każda platforma numeruje swoje urządzenia niezależnie. Jeżeli wybierzesz HIP dla NVIDIA, w swoim TOML zamień wszystkie wystąpienia `backend = "cuda"` na `backend = "nvidia"`.
2. Najpierw uruchom `verify`. Dla CPU domyślny limit RMSE wynosi zero. Przy różnych architekturach możesz podać jawnie uzasadnioną wartość przez `--cpu-tolerance`. Pola `bitwise_match` i `sparse_bitwise_match` zawsze wskazują zgodność bajtów. Początkowa tolerancja GPU wynosi 0,001 RMSE i jest parametrem testu inżynierskiego. Własny próg podasz przez `--tolerance`. Wyjaśnij rozbieżności przed pomiarami.
3. `calibrate` mierzy urządzenia osobno, wybiera najszybsze z podanych ustawień danego urządzenia i proponuje całkowite wagi proporcjonalne do odwrotności median czasu. Zapisz te wagi w nowym planie. Zachowaj też pomiary pojedynczych urządzeń i podział równy. Wagi z pliku są przykładami.
4. Próba mieszana startuje wyłącznie wtedy, gdy wszystkie wskazane procesy są dostępne. Warianty jedno- i dwukartowe można badać, wybierając potrzebne sekcje `[[plans]]` oraz odpowiednio zmniejszając `keep`. CPU pozostaje potrzebny do referencji.

[Dokumentacja HIP dotycząca osobnych platform](https://rocm.docs.amd.com/projects/HIP/en/docs-7.0.0/how-to/hip_porting_guide.html) i [zakres HIP SDK dla Windows](https://rocm.docs.amd.com/projects/install-on-windows/en/develop/conceptual/component-support.html) pomagają dobrać narzędzia. Projekt wywołuje HIPCC bezpośrednio.

## Konfiguracja i pomiary eksperymentów graficznych

* `[workload]` definiuje scenę, algorytm, rozmiar, próbki, odbicia i niezależną referencję. Pole `scene` przyjmuje nazwę wbudowaną albo ścieżkę do TOML względem pliku eksperymentu. Dla `ao` ustaw głębokość równą 1.
* `[measurement]` definiuje rozgrzewkę przed każdą próbą, liczbę powtórzeń, rozmiar partii, źródła energii i opcjonalny zapis liniowego RGB. Pole `profile` to opis bieżących ustawień sprzętu wpisany przez badacza. Program nie steruje zegarami ani limitami mocy.
* `[search]` ustala próg `max_rmse`, cele minimalizacji i koszt oceny wstępnej. Czas przy zadanej jakości badaj z `objectives = ["time_ms"]`. Dla kompromisu czas i energia ustaw `["time_ms", "energy_j"]`. Dodaj `"rmse"`, jeśli zależy Ci również na rozróżnianiu jakości poniżej progu.
* Wartość `sources = []` wyłącza pomiar energii. Użycie celu `energy_j` bez liczników jest błędem. Szczegóły konfiguracji RAPL, NVML, AMD SMI, hwmon i miernika zewnętrznego zawiera [instrukcja pomiarów](docs/energia.md).
* Każdy `[[plans]]` zawiera nazwę oraz listę urządzeń. `threads` oznacza liczbę wątków CPU, `block` liczbę wątków na blok GPU, a `weight` względną część wierszy przydzielonych urządzeniu.

## Mapa kodu

| Plik | Odpowiedzialność |
| --- | --- |
| `tools/prepare.py`, `tools/blender_mesh.py` | Pobranie modelu, konwersja oraz kontrola powtarzalności |
| `gfxhpc/scenes.py`, `gfxhpc/rendering.py` | Wczytywanie geometrii i renderowanie jednej klatki |
| `native/render/` | [Algorytmy i sceny](native/render/README.md), generator próbek, testy matematyczne |
| `native/cpu.cpp`, `native/gpu.cu` | Pula wątków i wspólne jądro GPU, synchronizacja, transfer wyników |
| `gfxhpc/mpi.py`, `gfxhpc/cluster.py` | Wejście MPI, sterowanie eksperymentem przez rangę 0 i obsługa pozostałych rang |
| `gfxhpc/rank.py`, `gfxhpc/layout.py` | Wykonanie na węźle, przydział wierszy, zebranie i odtworzenie obrazu |
| `native/protocol.hpp`, `gfxhpc/workers.py` | Polecenia sterujące i podział wierszy |
| `gfxhpc/config.py`, `gfxhpc/build.py` | Konfiguracja TOML i budowanie |
| `gfxhpc/experiment.py`, `gfxhpc/records.py` | Pomiary oraz pełny zapis eksperymentu |
| `gfxhpc/search.py`, `gfxhpc/compare.py`, `study.py` | Selekcja, ocena względem siatki, serie wielu ziaren |
| `hiphpclib.energy`, `gfxhpc/calibrate.py`, `gfxhpc/verify.py` | Liczniki, kalibracja, kontrole zgodności |
| `gfxhpc/images.py`, `gfxhpc/report.py`, `gfxhpc/report_template.html` | RMSE, podglądy sRGB i interaktywny raport |

Przed użyciem wyników przeczytaj [definicje miar i ograniczenia](docs/metodyka.md). Porównanie z załączonymi repozytoriami i plan przeniesienia eksperymentu zawiera [opis CUDAMPILIB](docs/cudampilib.md). GFX Research HPC wykonuje obliczenia przez własny kod i wymaga MPI wyłącznie w trybie rozproszonym. Nie wymaga źródeł CUDAMPILIB.
