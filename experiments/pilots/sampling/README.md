# Pilotaż próbkowania w path tracingu na CPU

Badanie obejmuje dobór liczby próbek i głębokości ścieżek, porównanie 4 i 8 wątków CPU, zmianę przydziału próbek po obrocie kamery o 8° oraz dodatkowe kontrole na peronie i w Sponzie. Nie obejmuje pomiaru energii. Parametry i reguły interpretacji zawiera [protokół](protocol.txt).

## Powtórzenie pomiarów

Uruchom z katalogu głównego GFX w środowisku z Pythonem 3.11+, NumPy, dostępną biblioteką HIPHPCLib i skompilowanym programem `gfxhpc_cpu`. Zmienna `GFXHPC_BUILD_DIR` wskazuje katalog nadrzędny `bin`. Ustaw `GFXHPC_ASSETS` na pełny zestaw sześciu ujęć z `gfx-hpc-scenes.zip`. Zestaw ograniczony do Subway i Bistro Interior nie wystarcza do tego pilotażu. Potrzebny jest też kompilator C++17 do utworzenia programu `map_worker` w katalogu tymczasowym. Domyślnie używany jest `CXX` lub `g++`.

```powershell
python -B -m experiments.pilots.sampling.launch --out ../WYNIKI/sampling-01
```

Wybierz nowy katalog poza repozytorium i pozostaw włączone asercje Pythona. Skrypt przed pomiarami sprawdza zgodność sześciu ujęć z historią. Stałe dane wejściowe `history.json` i `maps.npz` pochodzą z wcześniejszych pomiarów dla ziaren 514, 515 i 516. Pliki `history.py` i `spatial.py` zawierają procedury ich wyznaczania.

## Ponowna analiza bez renderowania

Wskaż katalog zawierający `data`, `rotation` i `check` z powtórzenia pomiarów lub z oryginalnego archiwum `Pilotaz-HPC-dane.zip`. Wybierz osobny katalog na przeliczone tabele. Potrzebne są tylko Python i NumPy.

```powershell
python -B -m experiments.pilots.sampling.recheck --source ../WYNIKI/sampling-01 --out ../WYNIKI/sampling-01-audyt
```

Moduł ponownie oblicza metryki, sprawdza skróty obrazów i porównuje harmonogramy. Czasy decyzji mierzonych w Pythonie mogą się zmienić przy ponownej analizie. Źródła i warunki wykorzystania danych opisano w [SCENES.md](SCENES.md) i w katalogu `licenses`.
