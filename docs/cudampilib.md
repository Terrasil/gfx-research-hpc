# Jak porównać renderowanie z CUDAMPILIB

Na początek proponuję porównać obie implementacje na jednej karcie NVIDIA, przy stałej liczbie próbek i bez zmiany limitów mocy. Doświadczenie z CPU, AMD i NVIDIA na jednym komputerze odpowie na osobne pytanie o opłacalność podziału pracy. Poniżej opisano analizę kodu z obu archiwów i plan integracji. Pakiet nie zawiera portu CUDAMPILIB ani wyników z klastra.

## Co wynika z załączonych źródeł

Numery wierszy odnoszą się do dostarczonych kopii. Dla wersji `main` ścieżki liczone są od katalogu `cudampilib-main`. Dla `dev` od podkatalogu `cudampilib` w archiwum `parallel-processing-cpu-and-gpu-env-and-lib-with-powercap-dev`.

| Wersja | Obserwacja | Gdzie sprawdzić |
| --- | --- | --- |
| `main` | Zarządzanie GPU lokalnym i zdalnym przez CUDA i MPI, kolejki strumieni, wybór urządzeń przy limicie mocy. Pobranie porcji zwraca indeks typu `int`. | `cudampilib.h`, w. 21 do 63. `cudampilib.c`, w. 114 do 152 oraz 778 do 803. |
| `dev` | Wspólny interfejs CPU i CUDA, początek i długość porcji, możliwość zmniejszenia porcji CPU po pomiarze wydajności. | `include/cudampilib.h`, w. 36 do 68. `cudampilib.c`, w. 191 do 210 oraz 1393 do 1418. |
| `dev` | Proces rangi 0 rezerwuje dla obliczeń zero wątków CPU. Opcja `--cpu-enabled=1` przy `B 1` nie zapewnia lokalnego renderowania na CPU. Dodatkowe procesy zgłaszają wolne wątki. | `cudampilib.c`, w. 536 do 569. `cudampislave.c`, w. 525 do 552. `run_scripts/run-app`, w. 82 do 106. |
| `dev` | Proces główny wymaga MPI z `MPI_THREAD_MULTIPLE`, NVML i CUDA. Skrypt budowania wymaga także źródeł `c-cmaes`, których w archiwum brak, choć README określa je jako opcjonalne. | `cudampilib.c`, w. 434 do 440 oraz 494 do 527. `compile`, w. 36 do 59. |

Wersja `dev` rozdziela planowanie doświadczeń w Pythonie od wykonywania obliczeń w C i CUDA. Generator w `../python_scripts/experiments.py` (w. 24 do 37, 75 do 85) nadpisuje `powercap.conf` i ma własną listę strategii bez `DISABLED`. Dla próby kontrolnej można użyć bezpośrednio `run_scripts/run-app` z własnym plikiem konfiguracyjnym.

## Pierwszy eksperyment porównawczy

1. **Ustalić zadanie.** Wybrać AO na scenie `cluster`. Zachować tę samą kamerę, rozdzielczość, ziarno, liczbę próbek i funkcję `gfxhpc::render_pixel` z `native/render/render.hpp`. W porcie CUDA sprawdzić, czy funkcje wspólne mają kwalifikatory urządzenia również pod NVCC. Wyrównać ustawienia arytmetyki zmiennoprzecinkowej.
2. **Dodać aplikację w osobnej kopii dev.** Wzorcem organizacyjnym jest `apps/montecarlo`. Funkcje `launchcpukernel`, `launchkernelinstream` oraz `launchkernel` powinny wywoływać tę samą implementację piksela. Zachować interfejs C przy łączeniu z C++. Dodać cele `app-streams-ao` i `cudampislave-ao` analogicznie do `compile`, w. 69, 79, 89 i 100.
3. **Przesyłać zakres i parametry.** Jednostką pracy jest piksel. Dla indeksu lokalnego `i` globalny indeks to `p = start + i`, pozycja to `(p % width, p / width)`. Do deskryptora każdej porcji wpisać `start`, `n_elements` i ustawienia obrazu. Każdy strumień potrzebuje własnych buforów. Kopiować do obrazu tylko `n_elements` liniowych trójek RGB. Pominąć sztuczne zapętlanie indeksów z `apps/montecarlo/app-streams-montecarlo.c`, w. 111 do 132.
4. **Sprawdzić niepełną porcję.** W `cudampilib.c`, w. 368 do 373 ostatnia porcja może być krótsza, a w. 1411 do 1418 przekazują aktualny rozmiar standardowej porcji. Rozmiar siatki CUDA zaokrąglić w górę i pominąć indeksy `i >= n_elements`. Przetestować obraz 257 × 131 z porcją 4096 pikseli, sprawdzając, czy każdy piksel zapisano dokładnie raz.
5. **Porównać wyniki.** Zacząć od jednego strumienia. Po rozgrzewce mierzyć od wydania pracy do dostępności pełnego obrazu w RAM, łącznie z transferami i synchronizacją. Oddzielić zapis na dysk i ocenę jakości. Porównać obrazy między implementacjami dla tego samego ziarna, a jakość obu względem wspólnej niezależnej referencji. Raportować czas, energię tych samych domen i błąd osobno. Dopiero potem zmieniać liczbę strumieni, podział pracy i politykę mocy.

## Co sprawdzić przed testem klastra

* **Limit mocy.** Załączony `powercap.conf` wybiera `BINARY_GREEDY` bez dodatniego `global_powercap`. Wtedy selekcja kończy się przed wyborem urządzeń (`powercap.c`, w. 784 do 789). W `EQUAL_SPLIT` wartość 0,5 wskazuje środek zakresu danego urządzenia (`powercap.c`, w. 55 do 58 oraz 1320 do 1327).
* **Przywracanie ustawień.** Dla próby kontrolnej ustawić `strategy=DISABLED` w kopii konfiguracji. Przed uruchomieniem dodatkowych rang sprawdzić obsługę zakończenia. W `cudampislave.c`, w. 1223 do 1228 proces roboczy próbuje przywracać limity CPU i GPU bez sprawdzenia strategii. W `cudampicommon.c`, w. 102 do 103 jako wartość domyślną CPU zapisano maksimum zakresu. Przy porównaniu bez zmian limitów wyłączyć te zapisy także w procesie roboczym.
* **Komunikacja z GPU.** W `cudampilib.c`, w. 1235 do 1243 przesunięcie pola `id` pomija rozmiar `unsigned long` uwzględniony po stronie odbioru w `cudampislave.c`, w. 891 do 901. Na typowej platformie 64-bitowej pola `stream` i `id` nakładają się. Ujednolicić układ komunikatu i przetestować przesyłanie dwóch różnych strumieni przed porównaniem wielowęzłowym.
* **Energia i iloczyn energii oraz czasu (EDP).** W `powercap.c`, w. 1491 do 1502 komunikat `Calculated EDP` wypisuje moc pomnożoną przez czas, czyli oszacowanie energii w J. Wewnętrzny cel optymalizatora to iloczyn mocy i kwadratu czasu podzielony przez kwadrat szacowanej liczby pełnych porcji. Dla całego obrazu obliczać EDP osobno jako `E_J × T_s`, z pomiarów obejmujących ten sam przedział.
