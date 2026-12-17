# Konwersja dużych scen przez Blendera

Skrypt [blender_mesh.py](blender_mesh.py) przygotowuje statyczne trójkąty z plików glTF, GLB, FBX, OBJ i BLEND. Uruchom go w Blenderze z dostępnymi importerami i NumPy. Testy wykonano w Blenderze 4.3.2 na Linuksie. Do konwersji używaj zaufanych plików źródłowych.

## Przykład

Poniższe polecenie zakłada, że w katalogu `data` znajduje się plik glTF oraz wskazane przez niego bufory binarne. Uruchom je w katalogu głównym repozytorium.

```bash
blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python tools/blender_mesh.py -- data/Sponza.gltf cache/sponza-intel.bin --material neutral
```

Dla sceny z pliku FBX wystarczy zmienić wejście i nazwę wyjściową. Dodatkowy parametr `--scale` mnoży współrzędne po imporcie do Blendera. Domyślna wartość wynosi 1. Przed zmianą skali sprawdź wymiary wyeksportowanej sceny, ponieważ importer FBX może już przeliczyć jednostki.

## Materiały

* `--material neutral` przypisuje wszystkim trójkątom liniowe albedo RGB równe 0,65 w każdym kanale i zerową emisję. Ten wariant ułatwia porównanie kosztu obliczeń dla różnych geometrii. W zamkniętym pomieszczeniu pozbawionym dostępu do oświetlenia otoczenia otrzymasz czarny obraz path tracingu. Do weryfikacji geometrii użyj wtedy AO.
* `--material diffuse` jest domyślny. Eksportuje stałe składowe koloru bazowego i emisji prostych materiałów Principled BSDF lub Emission podłączonych do wyjścia materiału. Przy połączeniach z teksturą wykorzystuje wartości domyślne gniazd. Inne materiały mogą zostać sprowadzone do koloru podglądu. Po konwersji sprawdź rozkład albedo i emisji.
* Tekstury, maski alfa, połysk, transmisja, mapy normalnych, światła analityczne i środowisko HDR pozostają poza tym formatem. Przezroczyste fragmenty geometrii będą nieprzezroczyste. Dla tekstowego glTF skrypt tworzy tymczasową kopię opisu bez tekstur, pozostawiając oryginalne bufory geometrii. W innych formatach import Blendera może wymagać dodatkowej pamięci na obrazy.

## Geometria i kamera

Skrypt przetwarza widoczne instancje siatek aktywnej warstwy widoku w bieżącej klatce. Uwzględnia transformację każdej instancji, zapisuje jej trójkąty osobno i zmienia osie z układu Blendera na `(x, z, -y)`. Oś Y jest skierowana w górę. Krzywe, woluminy i kamery ortograficzne są pomijane. Dla każdego aparatu perspektywicznego zapisuje położenie, punkt na osi optycznej, kierunek góry i pionowy kąt widzenia w stopniach. Sprawdź kadrowanie po imporcie, zwłaszcza w FBX i przy zmianie proporcji obrazu. Przesunięcie obiektywu nie jest przenoszone.

## Pliki i powtarzalność

| Wynik | Zawartość |
| --- | --- |
| `cache/sponza-intel.bin` | Surowe rekordy bez nagłówka. Każdy zajmuje 60 bajtów, czyli 15 liczb float32 little-endian. Kolejność to pozycje XYZ wierzchołków A, B i C, albedo RGB i emisja RGB. |
| `cache/sponza-intel.bin.json` | Nazwa pliku wejściowego, wersja Blendera, klatka, liczba instancji, materiał, skala, granice sceny, kamery oraz liczby wyeksportowanych i pominiętych trójkątów. |

Limit wynosi 20 000 000 trójkątów po rozwinięciu instancji i odrzuceniu powierzchni zerowych w precyzji float32. Pamięć potrzebna na BVH i kopie urządzeń zwiększa koszt ponad rozmiar pliku. Zapis zastępuje dwa wskazane pliki wynikowe. Używaj osobnych katalogów dla odmiennych przekształceń.

Konwersję wykonaj raz i zmierz jej koszt oddzielnie. Zachowaj dokładną wersję danych wejściowych, polecenie, metadane, ustawienie kamery i skrót SHA-256 bufora. Podczas porównywania CPU i GPU albo strategii podziału pracy wykorzystaj identyczny bufor. W publikacji opisz uproszczenia materiałowe i oddziel wyniki konwersji od jakości renderingu oryginalnych scen PBR.
