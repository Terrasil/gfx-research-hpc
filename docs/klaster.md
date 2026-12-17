# GFX Research HPC na dwóch komputerach

Poniższy przykład zakłada Linux i Open MPI. Jeden proces Pythona na każdym węźle przyjmuje zadania dla lokalnego CPU lub GPU. Numer procesu w komunikatorze MPI to jego **ranga**. Ranga 0 prowadzi eksperyment, oblicza wzorzec na CPU, może uczestniczyć w renderowaniu i zapisuje wyniki. Na drugim komputerze program potrzebuje kodu i plików wykonywalnych, a fragmenty obrazu przekazuje przez MPI.

## Przygotowanie obu węzłów

Użyj zgodnej instalacji Open MPI na wszystkich węzłach oraz tej samej wersji Pythona od 3.11 wzwyż. Potrzebny będzie też kompilator C++17. Na klastrze uczelnianym wybierz moduły Pythona i MPI zgodnie z instrukcją administratora. W instalacji bez współdzielonego dysku rozpakuj tę samą wersję projektu pod taką samą ścieżką bezwzględną na obu komputerach. Poniższe polecenia wykonaj osobno w każdym katalogu projektu.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ../hiphpclib
python -m pip install -r requirements-mpi.txt
mpiexec --version
python -c 'from mpi4py import MPI; print(MPI.Get_library_version())'
python run.py build cpu
python run.py doctor
```

Porównaj wersje MPI zgłoszone przez program uruchamiający i Python. Przy wspólnym katalogu i zgodnych procesorach zbuduj program CPU raz. Unikaj jednoczesnego budowania w tym samym katalogu. Środowisko wirtualne współdziel tylko wtedy, gdy instalacje Pythona i bibliotek systemowych są zgodne.

## Rozmieszczenie danych

Dla scen z [katalogu](katalog.md) rozmieść cały katalog `assets` wraz z widokami, metadanymi i buforami na każdym węźle w katalogu projektu. Możesz użyć dysku współdzielonego lub skopiować gotowe dane przed startem obliczeń. Położenie cache jest względne wobec projektu. Każdy aktywny proces natywny weryfikuje bajty względem skrótu rangi 0 podczas wczytywania. Każde urządzenie potrzebuje pełnej geometrii i własnego BVH. Niezależnie od tego, jaki fragment obrazu oblicza, nie zmniejsza to zapotrzebowania na pamięć geometrii.

## Próba na jednym komputerze

Pierwszy test sprawdza komunikację, podział obrazu i złożenie wyniku. Oba procesy korzystają z jednego komputera. Pozostaw w profilu demonstracyjnym `distinct_hosts = false`.

```bash
mpiexec -n 2 --bind-to none .venv/bin/python -m gfxhpc.mpi doctor
mpiexec -n 2 --bind-to none .venv/bin/python -m gfxhpc.mpi verify configs/research/mpi-check.toml
mpiexec -n 2 --bind-to none .venv/bin/python -m gfxhpc.mpi run configs/research/mpi-check.toml --out results/local-2
```

Do sprawdzenia trzech procesów użyj `-n 3` i `configs/mpi3.toml`. Na małej maszynie Open MPI może wymagać `--oversubscribe`. Używaj tej opcji wyłącznie do testów poprawności. Przy porównywaniu wydajności zapewnij wystarczającą liczbę rdzeni do obsługi wszystkich wątków obliczeniowych i komunikacji.

## Dwa węzły uruchamiane przez SSH

1. Skopiuj `deploy/hosts.example` do `deploy/hosts` i zastąp nazwy `node01` i `node02` nazwami swoich maszyn. Wartość `slots=1` oznacza jedno miejsce na proces MPI. Liczbę wątków CPU ustala parametr `threads` w planie.
2. Sprawdź, czy między węzłami działa logowanie SSH bez interakcji oraz czy w sesji zdalnej dostępne są narzędzia i biblioteki Open MPI. W razie potrzeby użyj konfiguracji SSH i agenta kluczy udostępnionych przez administratora.
3. Użyj gotowego profilu `configs/research/cluster-cpu.toml`. Ustawienie `distinct_hosts = true` wymaga różnych nazw hostów. Tylko ranga 0 czyta konfigurację TOML i zapisuje wyniki.
4. Uruchom serię z jednego komputera. Poniższa tablica poleceń wymaga Bash.

```bash
launcher=(mpiexec -n 2 --hostfile deploy/hosts --map-by ppr:1:node --bind-to none --wdir "$PWD")
"${launcher[@]}" hostname
mpi_command=("${launcher[@]}" "$PWD/.venv/bin/python" -m gfxhpc.mpi)
"${mpi_command[@]}" doctor
"${mpi_command[@]}" verify configs/research/cluster-cpu.toml
"${mpi_command[@]}" calibrate configs/research/cluster-cpu.toml
"${mpi_command[@]}" run configs/research/cluster-cpu.toml --out results/two-hosts
"${mpi_command[@]}" study configs/research/cluster-cpu.toml --source scenes/benchmarks/bistro-exterior.toml --seeds 11 22 --out results/study
```

Sprawdź, czy `hostname` zwrócił dwie różne nazwy oraz czy `doctor` wskazuje oczekiwane urządzenia przy właściwych rangach. Potwierdź przypisanie do fizycznych maszyn w wykazie sprzętu albo alokacji klastra. Dwie nazwy hostów mogą należeć do kontenerów na tym samym serwerze. W `trials.csv` sprawdź liczbę wierszy przydzielonych obu rangom w planie wspólnym oraz ich sumę. Przy pełnym obrazie powinna odpowiadać jego wysokości. Katalog wyników znajduje się na maszynie rangi 0. Każde kolejne uruchomienie wymaga nowej ścieżki wyjściowej.

## Slurm

Przykładowy [skrypt zadania](../deploy/slurm.sh) zakłada wspólną ścieżkę projektu i gotowe środowisko `.venv`. Rezerwuje dwa węzły, po jednym procesie i cztery CPU na proces. W razie potrzeby dopisz do nagłówka dyrektywy dla konta i partycji oraz załaduj moduły środowiska przed wywołaniem MPI. Wyślij zadanie z katalogu projektu.

```bash
sbatch deploy/slurm.sh
```

Open MPI odczytuje przydział węzłów ze Slurma. Skrypt używa profilu z kontrolą odrębnych hostów, wykonuje diagnostykę, weryfikację i pomiar. Wyniki trafiają do `results/slurm-<numer zadania>`, a log do `gfxhpc-<numer zadania>.log`. Na węzłach współdzielonych sprawdź, czy polityka przydziału rdzeni w ośrodku wymaga zmiany `--bind-to none`. Przy badaniu energii całego węzła preferuj rezerwację wyłączną.

## GPU i energia

W `configs/research/cluster-gpu.toml` ranga 0 korzysta z CPU i karty AMD, a ranga 1 z CPU i karty NVIDIA. Po przygotowaniu CPU zbuduj na pierwszym węźle `python run.py build amd` z dostępnym HIPCC, a na drugim `python run.py build cuda` z dostępnym NVCC. Dobierz mapowanie według `doctor`. Każdy indeks urządzenia jest lokalny dla swojego procesu. Uruchom ponownie `verify` i `calibrate` dla tego profilu. Sprawdź proponowane wagi na wspólnym planie. W Slurmie odpowiednio zmień także rezerwację GPU i przyporządkowanie typów urządzeń do rang.

Przy `sources = []` raport obejmuje czas i jakość. Źródła energii poprzedzaj numerem rangi. Przykład dwóch osobnych mierników, po jednym na każdy komputer, zakłada lokalne pliki z rosnącą wartością w dżulach.

```toml
[measurement]
sources = ["r0/wall:/var/local/meter/joules.txt", "r1/wall:/var/local/meter/joules.txt"]
```

Zmień pole w istniejącej sekcji. Podaj źródła dla wszystkich rang albo wyłącz pomiar. Upewnij się, że pliki wskazują różne mierniki. Przy współdzielonym liczniku sumowanie obu odczytów zawyża wynik. Jeżeli nazwy hostów się powtarzają, program odrzuca wielorangowy pomiar energii, aby uniknąć podwójnego zliczania. Zachowaj te same domeny również wtedy, gdy jeden z węzłów nie dostaje wierszy. Szczegóły zawiera [instrukcja pomiarów](energia.md).

## Typowe problemy

| Objaw | Co sprawdzić |
| --- | --- |
| Błąd importu `mpi4py` lub ładowania `libmpi` | Uruchom test wersji MPI na każdym węźle z tej samej ścieżki interpretera. Sprawdź moduły, PATH i ścieżki bibliotek w sesji zdalnej. |
| Kilka procesów na jednym węźle | Sprawdź hostfile, liczbę rang w profilu, mapowanie `ppr:1:node` i faktyczny przydział Slurma. |
| Wiele wątków działa jak jeden | Do polecenia Open MPI dodaj `--report-bindings` i porównaj przypisanie rdzeni z parametrem `threads`. |
| Start działa lokalnie, a zdalnie zatrzymuje się | Najpierw uruchom samo `hostname` przez MPI. Potem sprawdź dostępność katalogu roboczego, środowiska i programu CPU na każdym węźle. |
| Zgodność CPU lub GPU nie przechodzi testu | Sprawdź wersje źródeł, flagi kompilatora, architekturę i typ GPU. Porównaj osobno każdy proces z obrazem referencyjnym. |

Dokumentacja producentów opisuje [instalację mpi4py](https://mpi4py.readthedocs.io/en/stable/install.html), [uruchamianie Open MPI przez SSH](https://docs.open-mpi.org/en/v5.0.7/launching-apps/ssh.html) i [integrację ze Slurmem](https://docs.open-mpi.org/en/v5.0.7/launching-apps/slurm.html).
