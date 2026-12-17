# GFX Research HPC

**Multi-objective optimization of distributed graphics workloads**

Projekt służy do badania kosztu doboru parametrów algorytmu i podziału pracy między CPU i GPU przy ograniczeniu błędu. Korzysta z osobno instalowanej biblioteki [HIPHPCLib](https://github.com/Terrasil/hiphpclib). Moduł `gfxhpc` zawiera renderer, sceny, pomiary, strategie wyboru konfiguracji i raporty. Przykład erozji termicznej wykorzystuje komunikację między sąsiadami przez MPI.

[Sceny referencyjne](docs/katalog.md) · [Plan badań HPC](docs/badania.md) · [Lista eksperymentów](docs/plan.md) · [Klaster i Slurm](docs/klaster.md) · [Erozja terenu](docs/teren.md) · [Metodyka](docs/metodyka.md)

## Uruchomienie

Umieść katalogi `hiphpclib` i `gfx-research-hpc` obok siebie. W aktywnym środowisku Pythona 3.11 lub nowszego przejdź do katalogu `gfx-research-hpc` zawierającego `run.py`. Do renderowania na CPU potrzebujesz kompilatora C++17. Polecenia PowerShell pokazują instalację i pierwszą scenę dołączoną do źródeł.

```powershell
py -m pip install ../hiphpclib
py run.py build cpu
py run.py render scenes/platform.toml --samples 32 --out results/platform.png
```

Na Linuksie zamień `py` na `python3`. Jeśli aplikacja ma korzystać z lokalnych zmian w bibliotece, użyj instalacji edytowalnej `python -m pip install -e ../hiphpclib`. Na każdej maszynie zainstaluj tę samą kopię pakietu. Polecenia uruchamiaj z katalogu projektu. Wczytywanie danych geometrycznych i budowanie BVH wykonuje się poza pętlą renderowania.

## Sceny do badań

| Intel New Sponza | Amazon Bistro Interior |
| --- | --- |
| ![Intel New Sponza](examples/benchmarks/sponza-intel.png) | ![Bistro Interior](examples/benchmarks/bistro-interior.png) |
| NVIDIA Emerald Square | Amazon Bistro Exterior |
| ![Emerald Square](examples/benchmarks/emerald-square.png) | ![Bistro Exterior](examples/benchmarks/bistro-exterior.png) |

Powyższe kadry pochodzą z renderera projektu. Użyto wspólnego materiału rozproszonego i testowych świateł punktowych. [Autorzy, licencje i zmiany w modelach](docs/katalog.md) dotyczą również tych podglądów.

Do pierwszej konwersji potrzebujesz Blendera z dostępnymi importerami. Skrypt pobiera geometrię i noty licencyjne ze źródeł autorów. Możesz także rozpakować przygotowaną paczkę `gfx-hpc-scenes.zip` bezpośrednio w tym katalogu i przejść do drugiego polecenia. Klasyczna Sponza ma oddzielny profil pobierania.

```powershell
py tools/prepare.py sponza-intel
py run.py render scenes/benchmarks/sponza-intel.toml --width 384 --height 216 --samples 24 --depth 3 --out results/sponza.png
```

Dostępne są również `sponza`, `emerald-square`, `bistro-interior` i `bistro-exterior`. Profil `subway` wymaga własnego licencjonowanego eksportu. Poniżej znajduje się osobna scena **Platform**, w całości dostępna w repozytorium.

![Autorski peron Platform](examples/platform.png)

## Zależności i kod

| Zadanie | Miejsce |
| --- | --- |
| Własny kadr, kamera, materiały i wybór urządzeń | [Sceny TOML i OBJ](docs/sceny.md) |
| Duże modele statyczne, import i przygotowanie pamięci | [Katalog scen](docs/katalog.md), [konwerter](tools/README.md) |
| Renderowanie CPU, HIP i CUDA | [Jądra renderera](native/render/README.md) |
| Symulacja na tablicach NumPy | [Erozja termiczna](docs/teren.md) |
| Pomiary energii | [Liczniki i ograniczenia](docs/energia.md) |

## Renderowanie jednej sceny

![Przykład path tracingu obiektów z plików OBJ](examples/gallery.png)

Po zbudowaniu programu CPU możesz od razu wyrenderować obraz bez strojenia parametrów i bez obliczania dodatkowego obrazu referencyjnego. Na Windows użyj `py`, na Linuksie `python3`.

```powershell
py run.py build cpu
py run.py render scenes/gallery.toml --samples 32 --out results/gallery.png
```

Ten sam obraz można obliczyć w Pythonie. Metoda `save` zapisuje podgląd PNG lub liniowe dane RGB32F, zależnie od rozszerzenia.

```python
from gfxhpc import render

image = render("scenes/gallery.toml", width=640, height=360, samples=32)
image.save("results/frame.png")
```

Zmień [kamerę i materiały](scenes/gallery.toml), wskaż własny model OBJ albo wybierz scenę wbudowaną `open`, `cluster` lub `corridor`. Do eksperymentu z wieloma ustawieniami użyj `py run.py run configs/gallery.toml --out results/grid-gallery`. W trybie rozproszonym ranga 0 odczytuje opis sceny i małe pliki OBJ. Duży plik binarny musi być dostępny na każdym węźle obliczeniowym. Każda ranga może obsługiwać własne urządzenia, a koordynator składa obraz i zapisuje wyniki.

## Szybki test MPI na Linuksie

Otwórz katalog z plikiem `run.py`. Przygotuj środowisko z dostępnym Open MPI i Pythonem, np. zgodnie z [instrukcją](docs/klaster.md). Poniższe polecenia wykonaj w aktywnym środowisku Pythona.

```bash
python -m pip install -r requirements-mpi.txt
python run.py build cpu
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi doctor
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi verify configs/mpi.toml
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi run configs/mpi.toml --out results/mpi
```

Otwórz `results/mpi/report.html`. Przy uruchomieniu lokalnym raport powinien pokazać dwa procesy i jeden host. Dwa procesy dają możliwość przetestowania komunikacji i składania obrazu. Do zmierzenia skalowania między serwerami potrzebujesz oddzielnych maszyn.

## Dwa komputery

Wykonaj instalację na obu maszynach, przygotuj plik `deploy/hosts` według [wzoru](deploy/hosts.example) i zapewnij zgodne wersje Open MPI. W przykładzie na obu maszynach projekt i interpreter mają te same ścieżki bezwzględne. Wykonaj w Bash na maszynie startowej.

```bash
cluster=(mpiexec -n 2 --hostfile deploy/hosts --map-by ppr:1:node --bind-to none --wdir "$PWD")
mpi_command=("${cluster[@]}" "$PWD/.venv/bin/python" -m gfxhpc.mpi)
"${mpi_command[@]}" doctor
"${mpi_command[@]}" verify configs/mpi_hosts.toml
"${mpi_command[@]}" calibrate configs/mpi_hosts.toml
"${mpi_command[@]}" run configs/mpi_hosts.toml --out results/cluster
```

Na klastrze zarządzanym przez Slurm przykładowe zgłoszenie to `sbatch deploy/slurm.sh`. Wybierz ustawienia konta, modułów i partycji odpowiednie dla ośrodka. Podczas pracy przez MPI używaj punktu wejścia `python -m gfxhpc.mpi`. Uruchomienie wielu niezależnych kopii `run.py` mogłoby prowadzić do jednoczesnego zapisu tych samych plików.

| Konfiguracja | Rangi | Zastosowanie |
| --- | ---: | --- |
| `configs/mpi.toml` | 2 | Krótki test śledzenia ścieżek, jeden lub dwa hosty |
| `configs/mpi_hosts.toml` | 2 | Ten sam eksperyment z wymuszeniem różnych nazw hostów |
| `configs/mpi_gallery.toml` | 2 | Scena z plików OBJ i 16 konfiguracji path tracingu |
| `configs/mpi3.toml` | 3 | AO, nierówny podział wierszy i wariant z koordynatorem bez pracy renderującej |
| `configs/mpi_mixed.toml` | 2 | CPU i AMD na pierwszym hoście, CPU i NVIDIA na drugim |
| `configs/demo.toml`, `configs/ao.toml`, `configs/mixed.toml` | 1 | Uruchomienia lokalne z pominięciem MPI albo punkt odniesienia z jedną rangą MPI |

## Sterowanie z Pythona

Przykład w [examples/mpi_api.py](examples/mpi_api.py) pokazuje sprawdzenie poprawności, pomiar i wybór najszybszego dopuszczalnego planu. Uruchom go przez `mpiexec -n 2 --bind-to none python -m examples.mpi_api`. Funkcja przekazana do `launch` wykonuje się tylko na randze 0. Pozostałe procesy odbierają polecenia. Wystarczy wywołać `run(config, directory, session=session)`, przekazując ścieżkę typu `pathlib.Path`.

Przeszukanie pełne, wybór losowy, obliczenia częściowe i transfer z poprzedniej sceny działają również przez MPI. Porównanie całej serii uruchomisz jednym poleceniem.

```bash
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi study configs/mpi.toml --seeds 11 22 33 --out results/series
```

## Testy i zakres weryfikacji

Sprawdzono CPU na Linuksie, w tym 2 i 3 rangi Open MPI, TCP na interfejsie lokalnym oraz oddzielne katalogi projektu. Szczegóły są w [wynikach testów](examples/README.md). CUDA została skompilowana dla sm_86. Nie przeprowadzono pomiarów między fizycznymi serwerami, testów działającego GPU, sprzętowych pomiarów energii ani testów przez Slurm i na Windows. Kompilację HIP trzeba sprawdzić w odpowiednim SDK.

Po zbudowaniu programu CPU uruchom testy. Druga komenda sprawdza uruchomienie procesów MPI, błędną liczbę procesów, brak urządzenia u innej rangi oraz składanie pełnych i częściowych obrazów. Trzecia sprawdza erozję termiczną na różnych podziałach mapy i wymaga NumPy. Zmienna MPIEXEC_FLAGS w przykładzie dotyczy Open MPI na jednej maszynie.

```bash
python run.py test
MPIEXEC_FLAGS="--bind-to none --oversubscribe" python tests/mpi_smoke.py
MPIEXEC_FLAGS="--bind-to none --oversubscribe" python tests/mpi_terrain.py
```

## Tryb lokalny bez MPI

Rozpakuj archiwum. W katalogu zawierającym `run.py` otwórz terminal. Zainstaluj HIPHPCLib zgodnie z opisem na początku strony. Polecam CMake 3.18 lub nowszy oraz Ninja. Przy braku CMake skrypt użyje `g++` z PATH lub kompilatora zgodnego z GCC ze zmiennej `CXX`.

Na Windows z MinGW uruchom poniższe polecenia w PowerShell. Jeśli masz kilka wersji Pythona, użyj np. `py -3.13` zamiast `py`. Gdy Ninja jest w PATH, a CMake domyślnie wybiera inny kompilator, przed pierwszą konfiguracją możesz ustawić `$env:CMAKE_GENERATOR = "Ninja"` i `$env:CXX = "g++"`.

```powershell
py run.py demo
py run.py test
py run.py doctor
py run.py verify configs/demo.toml --references
```

Na Linuksie użyj tych samych poleceń z `python3` zamiast `py`. W CLion otwórz główny katalog jako projekt CMake. Domyślna ścieżka używana przez koordynator to `build/bin`. Dla osobnego profilu IDE ustaw katalog budowania na `build` albo buduj przez `run.py`.

* `demo` kompiluje CPU i bada 12 konfiguracji. Na końcu wypisuje lokalizację raportu HTML. Raport działa lokalnie razem z plikami w katalogu wyników.
* `test` buduje CPU, uruchamia CTest przy aktywnym BUILD_TESTING i testy Pythona. W trybie bez CMake wykonuje testy Pythona, w tym testy integracyjne C++.
* `doctor` wyświetla skompilowane programy, dostępne urządzenia i możliwe źródła energii. Ostrzeżenie o braku NVML nie blokuje CPU.
* `verify` porównuje każdy plan z CPU na identycznych próbkach obrazu pełnego i częściowego. Opcja `--references` osobno mierzy rozbieżność niezależnych wzorców i wpływ zwiększenia głębokości. Polecenie nie zatwierdza automatycznie jakości wzorca.

## Pierwsze porównanie strategii

Po zbudowaniu CPU możesz wykonać tylko jeden eksperyment lub całą serię. Polecenia `run` i `study` wymagają nowego katalogu wyników. Zabezpiecza to dane z poprzednich uruchomień.

```powershell
py run.py run configs/demo.toml --out results/grid
py run.py run configs/demo.toml --strategy pilot --out results/pilot
py run.py compare results/grid results/pilot
py run.py run configs/ao.toml --out results/ao
```

Seria poniżej uruchamia pełne przeszukanie dla sceny źródłowej `open`, po czym w losowej kolejności wykonuje cztery strategie dla docelowej sceny `corridor`. Zapisuje porównania w `comparisons.csv` i mediany po ziarnach w `medians.csv`.

```powershell
py study.py configs/demo.toml --source open --seeds 514 1729 2903 --out results/study
```

| Strategia | Jak wybiera konfiguracje do pełnego pomiaru |
| --- | --- |
| `grid` | Sprawdza każdą kombinację liczby próbek, głębokości i planu urządzeń. |
| `random` | Losuje bez zwracania `keep` konfiguracji. |
| `pilot` | Mierzy wszystkie konfiguracje na tym samym podzbiorze wierszy i wybiera `keep` kandydatów według progu błędu i kolejnych frontów Pareto. |
| `transfer` | Stosuje ten sam wybór do pełnych wyników z innej sceny. Konfiguracje weryfikuje na nowej scenie. |

Przy pojedynczym uruchomieniu transferu podaj katalog źródłowy, np. `py run.py run configs/demo.toml --strategy transfer --prior results/open --out results/transfer`. Wcześniej zbuduj go poleceniem `py run.py run configs/demo.toml --scene open --out results/open`. Polecenie `--seed` zmienia ziarno obrazu. Strategia `transfer` wymaga zgodności ustawień i środowiska z wyjątkiem sceny i ustawień wyszukiwania. Koszt poprzednich badań jest wykazany osobno w manifeście.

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
py run.py verify configs/mixed.toml
py run.py calibrate configs/mixed.toml
py run.py run configs/mixed.toml --strategy pilot --out results/mixed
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
