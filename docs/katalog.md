# Sześć widoków, pięć buforów geometrii, cztery rodziny

Liczby dotyczą konwersji z rozwiniętymi instancjami, po triangulacji i pominięciu powierzchni zdegenerowanych. W [metryce podglądów](../examples/benchmarks/catalog.json) są skróty SHA-256 buforów, widoków i obrazów PNG.

| Identyfikator i widok | Trójkąty w buforze | Co badać |
| --- | ---: | --- |
| [sponza-intel](../scenes/benchmarks/sponza-intel.toml) | 3 746 972 | Atrium, kontrast oświetlenia i rzadkie jasne piksele. |
| [bistro-interior](../scenes/benchmarks/bistro-interior.toml) | 1 043 075 | Gęste wnętrze, odbicia i promienie cienia. |
| [emerald-square](../scenes/benchmarks/emerald-square.toml) | 9 996 059 | Miasto i roślinność, rozmiar BVH, obciążenie pamięci i koszt pierwszej klatki. |
| [bistro-exterior](../scenes/benchmarks/bistro-exterior.toml) | 2 829 208 | Otoczenie uliczne, transfer z innej geometrii tej samej rodziny. |
| [subway-platform](../configs/benchmarks/subway-platform.toml) | 1 113 196 | Peron, przód wagonu, tory i długa oś obserwacji. |
| [subway-train](../configs/benchmarks/subway-train.toml) | 1 113 196 | Zmiana kamery na wnętrze tego samego wagonu, liczne przesłonięcia i odbicia. |

## Jak uzyskać sceny

Rozpakuj `gfx-hpc-scenes.zip` obok `run.py`. Powstaną `assets/cache`, `assets/views` i `assets/licenses`. Jeśli masz już poprzednie cztery bufory, możesz dołożyć tylko `subway-r46.zip`. Zachowaj osobno ewentualne lokalne modyfikacje. Gotowe dane nie wymagają Blendera.

Alternatywnie zbuduj komplet ze źródeł. Sprawdzono Blender 4.3.2 na Linuksie. Polecenie `all` pobiera cztery profile sieciowe wskazane w [katalogu plików](../tools/fetch.py). R46 importuje się osobno z [archiwum autora](subway.md). Przy niestandardowej instalacji podaj `--blender` i ścieżkę programu. Przy zmianie serwera lub pliku wejściowego sprawdź pochodzenie i skróty przed włączeniem danych do wyników.

```bash
python tools/prepare.py all
python tools/prepare.py subway --input /data/free-subway-station-r46-subway.zip
python -m experiments.catalog
```

Każdy trójkąt zajmuje 60 bajtów. W Emerald Square to 599 763 540 bajtów przed doliczeniem BVH i kopii na urządzeniach. Zachowaj wszystkie pliki i metadane na każdym [węźle klastra](klaster.md). Polecenie `python -m experiments.catalog` wymaga sześciu widoków. Opcja `--public-only` ogranicza sprawdzenie do czterech pobieranych automatycznie. Kontrola Subway potwierdza zgodność z metadanymi konkretnego importu. Przy odtwarzaniu pomiarów porównaj także skróty z metryką podglądów.

## Jak odtwarzać pomiar

Profil `neutral` daje wszystkim trójkątom albedo RGB równe 0,65 i zerową emisję. Światło nieba i do ośmiu jawnych źródeł punktowych definiują pliki TOML. Zastosowano test widoczności i tłumienie odwrotnie proporcjonalne do kwadratu odległości. Wariant `diffuse` pobiera podstawowe parametry materiału. Oba warianty pomijają tekstury, wycinanie przezroczystością, mapy normalnych i efekty PBR. Liście zapisane jako prostokąty mogą silniej zasłaniać geometrię. Nie używaj tych wyników jako równoważnika oryginalnych scen z publikacji o ReSTIR.

Przy każdej zmianie pliku zapisz skrót bufora, pozycję i orientację kamery, pole widzenia, właściwości materiałów, światła i wersje narzędzi. Konwerter sortuje całe rekordy według bajtów, zachowując kolejność wierzchołków wewnątrz trójkątów. Przy wczytywaniu na każdym aktywnym urządzeniu sprawdzany jest skrót bufora rangi 0. Konwersję ze źródeł mierz osobno. [Dokumentacja konwertera](../tools/README.md) i [szczegóły BVH](../native/render/README.md) opisują reprezentację.

## Źródła, autorzy i warunki

* [Intel Sample Library, Sponza Base Scene](https://www.intel.com/content/www/us/en/developer/topic-technology/graphics-research/samples.html), Frank Meinl i Anton Kaplanyan, 2022. Zastosowano scenę bazową bez dodatków. Zachowaj `credits_license.txt`, w tym informację o zastosowaniu edukacyjnym, wskazanie cytowania i [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* [ORCA Amazon Lumberyard Bistro](https://developer.nvidia.com/orca/amazon-lumberyard-bistro), Amazon Lumberyard, 2017, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Wykorzystano FBX wnętrza i zewnętrza bez wariantu Wine.
* [ORCA NVIDIA Emerald Square](https://developer.nvidia.com/orca/nvidia-emerald-square), © NVIDIA Corporation, Nicholas Hull, Kate Anderson i Nir Benty, 2017. Wariant Day, [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/). Bufor po adaptacji i jego podgląd pozostają na tej licencji. Nie włączaj ich do zastosowań komercyjnych.
* [FREE // Subway Station & R46 Subway](https://sketchfab.com/3d-models/free-subway-station-r46-subway-ae5aadde1c6f48a19b32b309417a669b), [Alex Murias (Xlay3D)](https://sketchfab.com/Xlay3D), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Wspólny bufor obu ujęć. Dodano dwie kamery, osiem świateł punktowych i tło.

Przekształcenia modeli dołączonych do badań obejmują eksport siatek statycznych, rozwinięcie instancji, przeliczenie współrzędnych, triangulację, uproszczenie materiałów i zmianę oświetlenia. Powyższe informacje odnoszą się też do podglądów w README i w katalogu przykładów.
