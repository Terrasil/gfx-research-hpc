# Jak mierzyć energię zadania

Najpierw wybierz zakres pomiaru. Jeśli pytanie dotyczy opłacalności dołączenia wolniejszej karty, najlepiej mierzyć cały komputer z gniazdka. Można też porównać sumę energii pakietu CPU i obu kart. Wtedy **te same trzy domeny** muszą być mierzone również podczas pracy samego CPU i każdej karty osobno. Taki wynik pomija część podzespołów i straty w zasilaczu.

## Pomiary w klastrze

Dla kilku rang każda domena wymaga prefiksu `rN/`. Podaj co najmniej jedno źródło dla każdej rangi albo pozostaw pustą listę. Wykonuj pomiary z jedną rangą na host. Poniżej pokazano przykład dla dwóch hostów, każdy z pakietem CPU i kartą GPU. Adresy PCI i nazwy plików ustal przez `mpiexec -n 2 python -m gfxhpc.mpi doctor` oraz narzędzia systemowe. Wprowadź zmiany w istniejących sekcjach TOML.

```toml
[measurement]
sources = [
    "r0/rapl:/sys/class/powercap/intel-rapl:0/energy_uj",
    "r0/amdsmi:0000:03:00.0",
    "r1/rapl:/sys/class/powercap/intel-rapl:0/energy_uj",
    "r1/nvml:0000:01:00.0",
]

[search]
objectives = ["time_ms", "energy_j"]
```

Gdy jeden licznik mierzy całą szafę serwerową, nie wpisuj go pod kilkoma rangami. Obecna wersja sumuje rozłączne liczniki poszczególnych hostów. Wspólny miernik szafy wymaga odrębnego pomiaru. Szczegóły zawiera [instrukcja klastra](klaster.md).

## Konfiguracja na jednym komputerze

W katalogu projektu uruchom `python run.py doctor`. Lista `sources` zawiera kandydatów, dla których powiódł się odczyt. Ręcznie sprawdź ich powiązanie ze sprzętem. W pliku TOML zmień istniejące pola sekcji `[measurement]`. Poniższe adresy są przykładowe.

```toml
[measurement]
sources = [
    "rapl:/sys/class/powercap/intel-rapl:0/energy_uj",
    "amdsmi:0000:03:00.0",
    "nvml:0000:01:00.0",
]
batch = 16
```

Dla pomiaru zewnętrznego użyj wyłącznie jednego licznika.

```toml
[measurement]
sources = ["wall:C:/meters/energy_j.txt"]
batch = 64
```

Plik musi zawierać jedną narastającą wartość energii w dżulach, np. `82734.125`. Osobny program odczytuje miernik i aktualizuje plik przez atomową podmianę. Jeśli sprzęt zwraca kWh, ten program mnoży pomiar przez 3 600 000. Sprawdź jego opóźnienie i rozdzielczość. Podanie ścieżki do statycznego pliku spowoduje błąd podczas pomiaru.

Przy `sources = []` energia pozostaje nieznana. Błąd skonfigurowanego licznika przerywa pomiar. Środowisko nie nadaje uprawnień, nie zapisuje do urządzeń i nie zmienia limitów mocy ani zegarów.

| Źródło | Wymagania i zakres |
| --- | --- |
| `rapl:/.../energy_uj` | Linux z interfejsem powercap dla danego CPU, w tym obsługiwanych CPU Intel i AMD. Wymaga prawa do odczytu `energy_uj`, `name` i `max_energy_range_uj`. Wybierz po jednej domenie `package-N` dla każdego pakietu. |
| `nvml:0000:01:00.0` lub `nvml:GPU-…` | NVIDIA na Windows lub Linuksie. Wymaga biblioteki NVML ze sterownika oraz obsługi `nvmlDeviceGetTotalEnergyConsumption`. Przelicznik wynosi 0,001 J na jednostkę. Użyj pełnego UUID lub adresu PCI. |
| `amdsmi:0000:03:00.0` | AMD na Linuksie little-endian. Wymaga dostępnej `libamd_smi.so` z ABI AMD SMI i obsługiwanej karty. Różnica wskazań `amdsmi_get_energy_count` jest mnożona przez rozdzielczość odczytaną z urządzenia w µJ. |
| `hwmon:/sys/class/hwmon/hwmon5/energy1_input` | Linux z licznikiem energii w µJ. Sprawdź nazwę sterownika, etykietę kanału oraz cel dowiązania `device`. Numer hwmon może zmienić się po restarcie. Kanał `power1_average` podaje moc i nie spełnia wymogów tego odczytu. |
| `wall:/.../energy_j.txt` | Windows lub Linux z niezależnym dostawcą narastającego licznika energii. Wpisz ścieżkę bezwzględną. |

Dostęp do HIP nie gwarantuje obecności licznika. Gdy na Windows dostępny jest wyłącznie NVML, wynik dotyczy wskazanej karty NVIDIA. Do oceny komputera z obiema kartami wybierz miernik zewnętrzny lub system, na którym masz dostęp do wszystkich potrzebnych domen.

## Kontrola przed właściwą serią

1. Sprawdź adresy PCI i UUID. Porównaj je z danymi systemowymi, np. wynikiem `nvidia-smi --query-gpu=uuid,pci.bus_id,name --format=csv` lub `amd-smi list`. Indeks HIP nie musi odpowiadać numeracji narzędzi producentów.
2. Wyklucz nakładanie się obszarów. Program odrzuca m.in. dwie nazwy tej samej karty NVIDIA albo licznik całego komputera połączony z licznikiem podzespołu. Nie rozpoznaje wszystkich możliwych zależności między czujnikami, zwłaszcza w APU i hwmon.
3. Zmierz okres odświeżania. Zwiększaj `batch`, aż nawet najszybsza konfiguracja obejmie wiele aktualizacji najwolniejszego czujnika. Porównaj energię w przeliczeniu na jedno zadanie przy dwóch kolejnych wielkościach partii. Brak przyrostu powoduje błąd. Sam dodatni przyrost nie przesądza jeszcze o wystarczającej precyzji.
4. Sprawdź możliwość przepełnienia. Dla RAPL program uwzględnia jedno przejście przez zero przy spadku odczytu. Energia zużyta między odczytami musi być mniejsza niż `max_energy_range_uj × 10⁻⁶` J. Przy konserwatywnym górnym oszacowaniu mocy pakietu w watach podziel zakres w J przez tę moc, aby wyznaczyć graniczną długość partii w sekundach. Zostaw zapas. Reset licznika w trakcie pracy unieważnia serię, ponieważ może wyglądać jak przepełnienie.
5. Ogranicz aktywność tła i utrzymuj porównywalną temperaturę początkową. Odczyty kolejnych domen następują sekwencyjnie, a wskazania zawierają także zużycie przez inne procesy. Zapisz model miernika, wersje sterowników, częstotliwość aktualizacji i warunki pracy.
6. Przy porównaniu strategii race-to-idle i pace-to-idle wykonaj dodatkowy pomiar do **wspólnego terminu końcowego**, wliczając bezczynność po wcześniejszym ukończeniu pracy. Standardowa para odczytów ograniczona do wykonania partii odpowiada na pytanie o energię samej partii.

## Dokumentacja interfejsów

* [Linux powercap](https://docs.kernel.org/power/powercap/powercap.html)
* [Linux hwmon, jednostki i formaty](https://docs.kernel.org/hwmon/sysfs-interface.html#energy)
* [NVIDIA NVML, Device Queries](https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html)
* [AMD SMI, Power Queries](https://rocm.docs.amd.com/projects/amdsmi/en/docs-7.2.1/doxygen/docBin/html/group__tagPowerQuery.html)
* [AMD SMI, definicje ABI](https://rocm.docs.amd.com/projects/amdsmi/en/docs-7.2.1/doxygen/docBin/html/amdsmi_8h_source.html)
