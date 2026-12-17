# Katalog dużych scen

Sceny wybieramy ze względu na odmienne obciążenia obliczeniowe i pamięciowe. Liczby w tabeli dotyczą wyniku konkretnej konwersji, z rozwiniętymi instancjami, po triangulacji i odrzuceniu powierzchni zdegenerowanych. Nie zastępują danych podanych przez autorów. Różnice względem ORCA mogą powstawać również wcześniej w łańcuchu importu. Nie przypisujemy całej różnicy odrzuceniu trójkątów zerowych.

| Identyfikator i widok | Trójkąty w buforze | Co badać |
| --- | ---: | --- |
| [sponza](../scenes/benchmarks/sponza.toml) | 262 266 | Mniejsza scena kontrolna, pionowe przesłonięcia i korytarze. |
| [sponza-intel](../scenes/benchmarks/sponza-intel.toml) | 3 746 972 | Nowa geometria tego samego atrium. Wpływ rozbudowy modelu i transfer między pokrewnymi scenami. |
| [emerald-square](../scenes/benchmarks/emerald-square.toml) | 9 996 059 | Miasto i roślinność, rozmiar BVH, obciążenie pamięci i koszt pierwszej klatki. |
| [bistro-exterior](../scenes/benchmarks/bistro-exterior.toml) | 2 829 208 | Otoczenie uliczne, różnice między fasadą i otwartą przestrzenią. |
| [bistro-interior](../scenes/benchmarks/bistro-interior.toml) | 1 043 075 | Gęste wnętrze, dodatkowe odbicia i obciążenie promieniami cienia. |
| [subway](../scenes/benchmarks/subway.toml) | Zależnie od własnego eksportu | Profil dla licencjonowanego modelu, kamera i oświetlenie do kalibracji. |
| [platform](../scenes/platform.toml) | 10 732 | Autorski peron, 16 materiałów i powierzchnie emisyjne. Działa bez zewnętrznych modeli. |

## Jak uzyskać sceny

Po instalacji HIPHPCLib i zbudowaniu CPU wybierz jedną metodę. Duże pliki pozostają poza repozytorium. Zawsze zachowaj ich metadane oraz odpowiednie informacje o licencjach.

1. **Gotowe bufory.** Rozpakuj `gfx-hpc-scenes.zip` w katalogu z `run.py`. Zawiera Intel New Sponza, Emerald Square i oba warianty Bistro. Do ich renderowania nie trzeba Blendera. Po instalacji można zweryfikować np. `python tools/prepare.py sponza-intel`.
2. **Konwersja ze źródeł.** Zainstaluj Blendera. Sprawdzono wersję 4.3.2 na Linuksie. Wywołaj `python tools/prepare.py sponza` dla klasycznej Sponzy lub `python tools/prepare.py all` dla pięciu dostępnych profili. Skrypt weryfikuje rozmiary i SHA-256 źródeł z [katalogu plików](../tools/fetch.py). Archiwa pobiera zakresami HTTP. Jeśli serwer nie obsługuje zakresów lub zmienił plik, użyj ręcznie pozyskanego modelu z opcją `--input` i opisz zmianę źródła. Nie wyłączaj kontroli spójności.

W PowerShell możesz wskazać program opcją `--blender "C:\Program Files\Blender Foundation\Blender 4.3\blender.exe"`. Do pobrania samych danych użyj `python tools/fetch.py bistro-exterior`. Polecenie `prepare` z opcją `--force` zastępuje utworzone bufory. Każdy profil zapisuje `assets/cache/<nazwa>.bin` oraz `.bin.json`. Każdy trójkąt zajmuje 60 bajtów. W Emerald Square to 599 763 540 bajtów przed doliczeniem BVH i kopii na urządzeniach.

## Pierwsza próba

```bash
python tools/prepare.py sponza-intel
python run.py render scenes/benchmarks/sponza-intel.toml --width 384 --height 216 --samples 24 --depth 3 --threads 7 --out results/intel.png
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi verify configs/benchmarks/sponza-intel.toml
mpiexec -n 2 --bind-to none python -m gfxhpc.mpi run configs/benchmarks/sponza-intel.toml --strategy pilot --out results/intel-pilot
```

Dla wszystkich siedmiu nazw istnieje taki sam profil w `configs/benchmarks`. Mała rozdzielczość i 64 próbki referencji służą wyłącznie do sprawdzenia przepływu danych. Własny próg i jakość referencji ustal w oddzielnym pilotażu. Wywołanie `verify --references` daje niezależne oszacowanie szumu referencji i różnicy po zwiększeniu limitu odbić. W przypadku dystrybucji umieść ten sam bufor pod tą samą ścieżką względną na każdym węźle. Zobacz [instrukcję klastra](klaster.md).

## Subway

W pracy [Bitterli i in. o ReSTIR](https://cdn.pharr.org/ReSTIR.pdf) autorem sceny Subway jest SilverTm. [Model w Fab](https://www.fab.com/listings/d0ee8ef3-51e8-400f-ac80-bdf8f7c86ce2) jest udostępniany do Unreal Engine. Profil dotyczy lokalnej kopii użytkownika. Nie zawiera danych sprzedawcy ani oryginalnego ustawienia ujęcia z artykułu.

Jeżeli masz odpowiednie uprawnienia, wyeksportuj statyczną geometrię z zastosowanymi transformacjami do FBX, GLB lub glTF. Przekonwertuj ją poleceniem `python tools/prepare.py subway --input /path/to/Subway.fbx`. Sprawdź skalę, granice oraz kamery w `assets/cache/subway.bin.json`. Skoryguj kamerę i położenie świateł w TOML. Sprawdź podgląd AO i kolorowy render, zanim zatwierdzisz kadr. Sama konwersja nie odtwarza blueprintów, animacji ani niestandardowych shaderów Unreal Engine. Nie oznaczaj wyników sceny Platform jako wyników SilverTm Subway.

## Jak odtwarzać pomiar

Profil `neutral` daje wszystkim trójkątom albedo RGB równe 0,65 i zerową emisję. Światło nieba i do ośmiu jawnych źródeł punktowych definiują pliki TOML. Zastosowano test widoczności i tłumienie odwrotnie proporcjonalne do kwadratu odległości. Wariant `diffuse` pobiera podstawowe parametry materiału. Oba warianty pomijają tekstury, wycinanie przezroczystością, mapy normalnych i efekty PBR. Liście zapisane jako prostokąty mogą silniej zasłaniać geometrię. Nie używaj tych wyników jako równoważnika oryginalnych scen z publikacji o ReSTIR.

Przy każdej zmianie pliku zapisz skrót bufora, pozycję i orientację kamery, pole widzenia, właściwości materiałów, światła i wersje narzędzi. Konwerter sortuje całe rekordy według bajtów, zachowując kolejność wierzchołków wewnątrz trójkątów. Przy wczytywaniu na każdym aktywnym urządzeniu sprawdzany jest skrót bufora rangi 0. Konwersję ze źródeł mierz osobno. [Dokumentacja konwertera](../tools/README.md) i [szczegóły BVH](../native/render/README.md) opisują reprezentację.

## Źródła, autorzy i warunki

* [Klasyczna Sponza, Khronos glTF Sample Assets](https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/Sponza) powstała na podstawie modelu Crytek autorstwa Franka Meinla. Zobacz wskazane tam warunki Cryengine Limited License Agreement. W projekcie udostępniono ustawienia widoku, procedurę pobrania i wynik technicznego testu bez dystrybucji modelu.
* [Intel Sample Library, Sponza Base Scene](https://www.intel.com/content/www/us/en/developer/topic-technology/graphics-research/samples.html), Frank Meinl i Anton Kaplanyan, 2022. Zastosowano scenę bazową bez dodatków. Zachowaj `credits_license.txt`, w tym informację o zastosowaniu edukacyjnym, wskazanie cytowania i [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* [ORCA Amazon Lumberyard Bistro](https://developer.nvidia.com/orca/amazon-lumberyard-bistro), Amazon Lumberyard, 2017, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Wykorzystano FBX wnętrza i zewnętrza bez wariantu Wine.
* [ORCA NVIDIA Emerald Square](https://developer.nvidia.com/orca/nvidia-emerald-square), © NVIDIA Corporation, Nicholas Hull, Kate Anderson i Nir Benty, 2017. Wariant Day, [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/). Bufor po adaptacji i jego podgląd pozostają na tej licencji. Nie włączaj ich do zastosowań komercyjnych.

Przekształcenia modeli dołączonych do badań obejmują eksport siatek statycznych, rozwinięcie instancji, przeliczenie współrzędnych, triangulację, uproszczenie materiałów i zmianę oświetlenia. Powyższe informacje odnoszą się też do podglądów w README i w katalogu przykładów.
