# Renderowanie własnej sceny

Do pierwszej próby użyj [studio.toml](../scenes/studio.toml). Zawiera kamerę, podłoże, dwie kule i trójkąt emitujący światło. [gallery.toml](../scenes/gallery.toml) zawiera pięć plików OBJ, cztery kule oraz dwa trójkąty tworzące dodatkowe źródło światła. Po triangulacji scena ma 2314 trójkątów.

Pliki tej wielkości korzystają z prostego importera OBJ. Dla FBX, glTF i dużej geometrii przejdź do [katalogu dużych scen](katalog.md).

## Pierwszy obraz

W głównym katalogu projektu wykonaj poniższe polecenia. Na Windows możesz użyć `py` zamiast `python`.

```bash
python run.py build cpu
python run.py render scenes/studio.toml --samples 16 --out results/studio.png
python run.py render scenes/gallery.toml --algorithm ao --samples 32 --out results/ao.png
python run.py render scenes/gallery.toml --samples 32 --depth 5 --out results/path.png
```

Dla tego samego kadru możesz zmienić rozdzielczość przez `--width` i `--height`, ziarno przez `--seed`, a liczbę wątków CPU przez `--threads`. Domyślnie program wybiera path tracing, 640 × 360, 16 próbek, 4 odbicia i 4 wątki CPU. Dla AO używa jednej sondy na próbkę w promieniu 2,5 jednostki. Po zmianie geometrii wystarczy ponownie wywołać `render`.

Polecenie `render` zapisuje jeden wskazany plik i zastępuje jego poprzednią zawartość. Wypisany skrót SHA-256 dotyczy liniowych pikseli przed zapisem. Plik PNG ma 8 bitów na kanał i kodowanie sRGB. Wartości powyżej jedności są obcinane w podglądzie. Wybierz rozszerzenie `.rgb32f` dla danych HDR bez nagłówka. Kolejność to R, G, B, liczby float32 little-endian, od lewego górnego piksela, wiersz po wierszu. Do pomiaru błędu używaj danych liniowych.

## Minimalny plik TOML

Zapisz poniższy plik jako `scenes/my_scene.toml` i uruchom `python run.py render scenes/my_scene.toml --out results/my_scene.png`.

```toml
[camera]
eye = [0, 1.4, 3.2]
target = [0, 0.6, 0]
up = [0, 1, 0]
fov = 40

[environment]
horizon = [1.0, 0.95, 0.85]
zenith = [0.49, 0.70, 0.98]

[ground]
albedo = [0.8, 0.8, 0.8]

[[spheres]]
center = [0, 0.6, 0]
radius = 0.6
albedo = [0.08, 0.39, 0.46]
```

Wymagana jest kamera. `eye` podaje jej położenie, `target` punkt, na który patrzy, `up` kierunek góry, a `fov` pionowy kąt widzenia w stopniach od 1 do 179. Domyślna oś góry to Y. Usunięcie tabeli `ground` wyłącza podłoże na poziomie Y = 0. Składowe RGB wpisuj w przestrzeni liniowej. `albedo` przyjmuje wartości od 0 do 1. Opcjonalne `emission` przyjmuje dowolne nieujemne wartości ze skończonego zakresu float32 i domyślnie wynosi zero.

## Własny model OBJ

Wyeksportuj obiekt z pionową osią Y. Podziel geometrię według materiałów i zapisz każdy fragment w osobnym pliku. Dodaj do TOML kolejną sekcję dla każdego pliku. W poniższym przykładzie możesz użyć gotowego modelu z projektu.

```toml
[[meshes]]
file = "meshes/jade.obj"
scale = 0.4
translate = [0.35, 0, -0.5]
albedo = [0.85, 0.23, 0.11]
```

Ścieżka `file` jest względna wobec TOML sceny. Najpierw działa jednolita dodatnia skala, potem przesunięcie. Obrót zastosuj w programie modelującym przed eksportem. Importer czyta pozycje `v` i ściany `f`, również z ujemnymi indeksami. Dla wielokątów tworzy wachlarz trójkątów, dlatego wyeksportuj trójkąty lub płaskie wypukłe ściany. Dla powierzchni o różnych materiałach możesz zachować wspólny układ współrzędnych.

Renderer używa normalnych geometrycznych i materiałów rozpraszających światło zgodnie z prawem Lamberta. Pomija UV, normalne wierzchołków, tekstury i MTL. Nie obsługuje jeszcze luster ani szkła. Dla prostego importera TOML i OBJ limit wynosi 100 000 trójkątów po triangulacji i 100 000 kul. Położenie kamery dobierz poza bryłami. Drobne emitery mogą wymagać wielu próbek, ponieważ algorytm nie próbkuje ich bezpośrednio. [Opis algorytmu, BVH i jednostek](../native/render/README.md) podaje szczegóły.

## Urządzenia i MPI

Po wcześniejszym zbudowaniu odpowiedniego programu obliczeniowego możesz użyć `--backend amd`, `--backend cuda` lub `--backend nvidia`. Przykład na dwóch procesach CPU odtwarza parametry [obrazu z README](../examples/gallery.png). Uruchomienie wymaga MPI i `mpi4py`.

```bash
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi render scenes/gallery.toml --width 960 --height 540 --samples 768 --depth 5 --threads 4 --out results/gallery.png
```

W CLI każda ranga korzysta z tego samego typu urządzenia i tego samego lokalnego indeksu. Przy wielu GPU unikaj kierowania kilku procesów na tę samą kartę. W Pythonie możesz zadać osobne urządzenia i wagi dla każdej rangi. Poniższy przykład zakłada dwa komputery, z kartą AMD na pierwszym i NVIDIA na drugim. Na każdym przygotuj właściwy plik wykonywalny. Po zapisaniu jako `mixed_frame.py` uruchom go przez `mpiexec -n 2 --hostfile deploy/hosts --map-by ppr:1:node python mixed_frame.py` zgodnie z [instrukcją](klaster.md).

```python
from gfxhpc import Device, Plan, render
from gfxhpc.mpi import launch


def calculate(session):
    devices = (
        Device("amd", index=0, tuning=128, weight=2, rank=0),
        Device("cuda", index=0, tuning=128, weight=1, rank=1),
    )
    frame = render(
        "scenes/gallery.toml",
        samples=64,
        plan=Plan("AMD + NVIDIA", devices),
        session=session,
    )
    frame.save("results/mixed.png")


if __name__ == "__main__":
    raise SystemExit(launch(calculate))
```

Dla CPU pole `tuning` oznacza liczbę wątków, dla GPU rozmiar bloku. Zacznij od równych wag. Przykładową proporcję 2 do 1 zastąp udziałami z kalibracji. Aby użyć lokalnych CPU i GPU, przypisz wszystkim urządzeniom `rank=0` i wywołaj `render` bez sesji.

## Jak rozpocząć pomiary

1. Skopiuj [configs/gallery.toml](../configs/gallery.toml) lub [configs/mpi_gallery.toml](../configs/mpi_gallery.toml). W polu `workload.scene` podaj ścieżkę względną wobec pliku eksperymentu, np. `"../scenes/studio.toml"`. Z kolei ścieżki w argumentach CLI i w funkcji `render` odnoszą się do katalogu roboczego.
2. Uruchom `python run.py verify configs/gallery.toml --references`. Sprawdź zgodność planów dla pełnego obrazu i części wierszy. Sprawdź też błąd między dwiema referencjami. Przykładowe progi RMSE służą do demonstracji.
3. Uruchom `python run.py run configs/gallery.toml --out results/gallery-grid` lub `mpiexec -n 2 --bind-to none python -m gfxhpc.mpi run configs/mpi_gallery.toml --out results/gallery-mpi`.
4. Porównaj `report.html`, `trials.csv` i `manifest.json`. Skrót sceny obejmuje dane kamery, materiałów, światła i geometrii po imporcie. Samo przemianowanie pliku nie tworzy nowej sceny do transferu. Zachowaj źródłowy TOML i modele razem z wynikami, ponieważ manifest zapisuje ich wspólny skrót bez kopii geometrii.
