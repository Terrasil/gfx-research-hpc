# Subway R46 z peronu i z wnętrza wagonu

Oba widoki wykorzystują [FREE // Subway Station & R46 Subway](https://sketchfab.com/3d-models/free-subway-station-r46-subway-ae5aadde1c6f48a19b32b309417a669b) autorstwa Alexa Muriasa (Xlay3D), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [Opis przekształceń i licencji](katalog.md) obejmuje też podglądy.

| Platform | Train |
| --- | --- |
| ![Peron](../examples/benchmarks/subway-platform.png) | ![Przejście między siedzeniami](../examples/benchmarks/subway-train.png) |

W pliku `source/Metro.fbx` znajduje się 1969 instancji siatek. Blender 4.3.2 zapisał 1 113 196 trójkątów po pominięciu dwóch zdegenerowanych. Plik nie zawierał kamer ani lamp punktowych. [Kalibracja ujęć](../scenes/benchmarks/subway-r46.json) definiuje dwie kamery, osiem świateł punktowych oraz wspólne tło. Zmienia się wyłącznie położenie i orientacja kamery oraz pole widzenia. Materiał rozproszony upraszcza także szyby i dlatego mogą wyglądać jak pełne ściany.

[Praca współautorstwa Cema Yuksela](https://onlinelibrary.wiley.com/doi/10.1111/cgf.70059) opisuje w sekcji 4 ruchomy pociąg i 535 map cieni w wariancie referencyjnym. To inny eksperyment. Tożsamość modelu R46 z tamtą geometrią nie została potwierdzona. Do publikacji użyj nazwy Subway R46 i podaj źródło.

## Gotowy komplet i ponowna konwersja

Po rozpakowaniu danych wystarczy `py tools/prepare.py subway`. Do odtworzenia konwersji z oryginalnego archiwum w świeżym katalogu projektu użyj Blendera i poniższych poleceń.

```powershell
py tools/prepare.py subway --input "D:/models/free-subway-station-r46-subway.zip"
py tools/prepare.py subway
```

Importer czyta z archiwum tylko `source/Metro.fbx` i weryfikuje jego rozmiar i SHA-256. Można wskazać też bezpośrednio `Metro.fbx`. Dla znanego skrótu i skali 1 program automatycznie wybiera kalibrację R46. Zmiana skali wymaga własnego pliku `--views`. Do świadomego zastąpienia istniejącej kopii dodaj `--force`.

| Element | SHA-256 |
| --- | --- |
| Metro.fbx | `228a7dc533bd1ba0037f6d3a6c38a8346018b0ae7e1972d08b745f1f1837e100` |
| subway.bin | `692d081202998c24120e02149dfc61faa2a0e0373b8bdfac2319aac6ec7fed11` |

## Kalibracja własnego eksportu poza serią R46

1. Wybierz jedną klatkę z wagonem przy peronie. Zapisz statyczną geometrię stacji i pociągu razem, wraz z wnętrzem, siedzeniami i drzwiami. Przed eksportem z Unreal Engine utrwal położenia części pociągu sterowanych przez Blueprint.
2. W Blenderze sprawdź jednostki, osie, widoczność obiektów w renderze i proporcje obrazu. Ustaw dwie kamery perspektywiczne. Nazwij obiekt pierwszej kamery `Platform` i umieść ją na peronie, z widokiem wzdłuż pociągu. Nazwij drugi obiekt `Train` i umieść go wewnątrz wagonu, z widokiem wzdłuż przejścia. Wyzeruj przesunięcie obiektywu. Zapisz aktywną klatkę i warstwę widoku.
3. Przygotuj wspólne oświetlenie. Program obsługuje maksymalnie osiem izotropowych źródeł punktowych. Po przekroczeniu limitu import wymaga jawnego wyboru uproszczonego oświetlenia. Lampy kierunkowe i powierzchniowe, profile fotometryczne, węzły materiałów świateł oraz tekstury nie są odwzorowane. W wariancie `neutral` zamknięte wnętrze bez punktowych źródeł światła może być czarne.
4. Po instalacji biblioteki i zbudowaniu renderera CPU wykonaj poniższe polecenia w głównym katalogu projektu. Wskaż własny plik. W razie potrzeby podaj ścieżkę do Blendera opcją `--blender`.

```powershell
py tools/prepare.py subway --input "D:/models/Subway.blend"
py tools/prepare.py subway
```

Pierwsze polecenie tworzy `assets/cache/subway.bin`, jego metadane `subway.bin.json` oraz widoki w `assets/views/`. Drugie sprawdza istniejące pliki bez Blendera. Kontrola obejmuje skróty SHA-256, liczbę trójkątów, parametry kamer, różne położenia oczu w precyzji float32 oraz zgodność oświetlenia i geometrii. Skróty wykrywają zmianę względem własnego importu. Potwierdzenie pochodzenia modelu i poprawnego kadrowania wymaga oceny badacza.

## Eksport pozbawiony kamer lub świateł

Do FBX, GLB, glTF, OBJ lub BLEND można dołączyć kalibrację w JSON. Aby zmienić tylko oświetlenie, pomiń oba pola kamer. Jeżeli w eksporcie brakuje kamer, podaj obie. Poniższe klucze są polami jednego obiektu JSON.

| Pole | Zawartość |
| --- | --- |
| `Platform`, `Train` | Każdy obiekt zawiera położenie `eye`, punkt celowania `target`, opcjonalny kierunek góry `up` i pionowy kąt `fov` w stopniach od 1 do 179. Wektory są tablicami trzech liczb. |
| `lights` | Wspólna lista maksymalnie ośmiu obiektów. Każdy zawiera położenie `position` i nieujemne natężenie `intensity` w liniowym RGB. Lista zastępuje lampy z pliku. |
| `environment` | Wspólne liniowe RGB horyzontu `horizon` oraz zenitu `zenith`. Przy pominięciu pola pozostają ustawienia tła renderera. |

W JSON wpisz współrzędne **po konwersji** do układu Y w górę. Dla punktu `(x, y, z)` w Blenderze i skali `s` z opcji `--scale` wynik ma postać `(s·x, s·z, −s·y)`. Dla kierunku góry jedynie przestaw osie i zmień znak. Program przybliża natężenie lampy punktowej z Blendera przez iloczyn jej barwy i mocy pomnożony przez `s²/(4π)`. Kompensuje to zmianę odległości po przeskalowaniu modelu. Ręczne wartości w JSON są już końcowe.

```powershell
py tools/prepare.py subway --input "D:/models/Subway.fbx" --views "D:/models/views.json"
```

Przy powtórnym imporcie z jawnym zastąpieniem istniejących plików dodaj `--force`. Zachowaj osobno źródło kalibracji, oryginał sceny oraz skróty użyte w opublikowanych wynikach.

## Sprawdzenie obu ujęć

```powershell
py run.py render assets/views/subway-platform.toml --width 384 --height 216 --samples 24 --depth 3 --out results/subway-platform.png
py run.py render assets/views/subway-train.toml --width 384 --height 216 --samples 24 --depth 3 --out results/subway-train.png
```

Sprawdź widoczność peronu i wnętrza. Jeżeli obraz jest czarny, powtórz próbę z `--algorithm ao --depth 1`, aby oddzielić problem geometrii od braku światła. Szyby w modelu rozproszonym bywają nieprzezroczyste. Udokumentuj każdą modyfikację modelu i użyj identycznej adaptacji dla obu kamer. W badaniu MPI skopiuj te same pliki bufora, metadanych i widoków na wszystkie węzły. Zweryfikuj każdą kopię poleceniem `py tools/prepare.py subway`. Na Linuksie zamień `py` na `python3`.

Jest to statyczny eksperyment z uproszczonym materiałem i oświetleniem. Nie reprodukuje ruchu pociągu, pełnego zestawu świateł ani oryginalnych kamer z publikacji. [Opis konwersji](../tools/README.md) podaje dalsze szczegóły formatu geometrii.
