# Jądra obliczeniowe

Plik `render.hpp` udostępnia funkcję `gfxhpc::render_pixel(settings, x, y)`. Oba algorytmy współdzielą kamerę perspektywiczną, geometrię i generator próbek. Trzy wbudowane sceny mają pionowy kąt widzenia 45°. Dla sceny z pliku kąt widzenia ustalasz w konfiguracji kamery. Współrzędne liczymy od lewego górnego rogu całego obrazu również wtedy, gdy urządzenie renderuje tylko fragment.

## Co mierzymy

| Algorytm | Wynik pojedynczej próbki | Parametry wpływające na dokładność |
| --- | --- | --- |
| `ao` (0) | 1 dla odsłoniętego kierunku, 0 dla przeszkody w promieniu 2,5 jednostki. Tło ma wartość 1. | Liczba próbek na piksel |
| `path` (1) | Suma emisji powierzchni, radiancji otoczenia i wkładu widocznych źródeł punktowych. Każdy wkład jest ważony iloczynem albedo poprzednich odbić. | Liczba próbek na piksel oraz maksymalna liczba odbić |

Każda próbka losuje położenie w obrębie piksela. Kierunki wtórne mają gęstość równą cosinusowi kąta z normalną podzielonemu przez π. Dla materiału lambertowskiego po uwzględnieniu tej gęstości waga odbicia jest równa albedo. Wartość `depth = 1` obejmuje światło docierające z nieba po jednym odbiciu. Większe wartości dopuszczają także światło pośrednie. Na ostatniej powierzchni uwzględniamy jej własną emisję. W AO pomijamy `depth` oraz parametry materiału.

Wynik stanowi średnia liniowych wartości RGB typu `float`. AO zapisuje tę samą wartość do trzech kanałów. Błędy należy mierzyć przed korekcją gamma, zaokrągleniem i zapisem podglądu. AO oraz path tracing opisują różne wielkości fizyczne, dlatego każdy z nich wymaga osobnego obrazu odniesienia.

## Sceny

| Identyfikator | Geometria | Cel eksperymentu |
| --- | --- | --- |
| `open` (0) | Trzy kule i otwarta przestrzeń | Sprawdzenie narzutu wykonania i kosztu krótkich ścieżek |
| `cluster` (1) | 25 kul o różnych promieniach w pięciu przesuniętych rzędach | Wpływ kosztu testów przecięcia i zróżnicowanego zasłonięcia |
| `corridor` (2) | Trzy kule i trzy ściany, otwarty dach i wejście | Wpływ liczby odbić i pośredniego oświetlenia barwnych ścian |

Wbudowane sceny definiuje `scenes.hpp`. Każda zawiera płaszczyznę podłoża, a test przecięcia sprawdza prymitywy liniowo. Po zmianie geometrii, kamery, materiału lub oświetlenia oblicz nowy obraz odniesienia.

## Sceny z plików

Koordynator odczytuje opis sceny TOML oraz geometrię OBJ i wysyła jej dane do urządzeń. Podczas przygotowania zadania identyfikator 3 oznacza scenę z własną kamerą, kolorami nieba, opcjonalnym podłożem, kulami i trójkątami. Dopuszczamy po 100 000 obiektów obu typów. Podłoże leży w płaszczyźnie `y = 0` i jest widoczne od góry. Dla kamery patrzącej w stronę ujemnej osi Z z osią Y skierowaną w górę dodatnia oś X biegnie w prawo. Kolor nieba poniżej horyzontu jest równy kolorowi horyzontu.

W pliku `scene_input.hpp` proces roboczy odtwarza parametry kamery i geometrię. Następnie kod w `bvh.hpp` buduje na CPU hierarchię brył ograniczających (BVH). Budowniczy BVH wyznacza środki obwiedni poszczególnych obiektów i dzieli najdłuższą oś ich rozkładu na 16 przedziałów. Wybiera granicę o najmniejszej sumie pól powierzchni obwiedni obu części ważonych liczbą obiektów (SAH). Każda część musi zawierać co najmniej dwa obiekty i co najmniej 1/16 obiektów rodzica. Jeśli takiej granicy nie ma, bieżącą sekwencję dzieli na połowy. Dzięki tym warunkom koszt budowy wynosi O(n log n), a pamięci O(n). Liść zawiera do czterech obiektów. Węzły zajmują ciągłą tablicę. Pole `escape` umożliwia przejście za całe pominięte poddrzewo bez stosu i rekurencji w jądrze obliczeniowym. Wariant GPU kopiuje węzły i obiekty do pamięci urządzenia przed renderowaniem. Przygotowanie BVH i przesłanie geometrii odbywają się poza pomiarem czasu renderowania.

W `custom_scene.hpp` trójkąty mają płaskie normalne geometryczne. Obie strony powierzchni mogą emitować i rozpraszać światło. Albedo ma wartości od 0 do 1. Emisja i światło otoczenia mogą przekraczać 1. Path tracer losuje kierunki zgodnie z rozkładem cosinusowym. Nie próbkuje bezpośrednio emisyjnych powierzchni, więc małe emitujące trójkąty mogą dawać duży szum nawet przy wielu próbkach na piksel. Dla źródeł punktowych w scenie 4 oblicza bezpośredni wkład każdego z nich przy użyciu promienia cienia.

## Duże siatki trójkątów

Proces roboczy obsługuje też scenę o identyfikatorze 4. W tym trybie koordynator przekazuje osobno geometrię i parametry widoku. Każdy proces natywny przechowuje jedną dużą siatkę wraz z jej BVH. Po pierwszym przesłaniu zmiana kamery, rozdzielczości, próbek, liczby odbić i przydziału wierszy nie wymaga ponownego przesyłania siatki. Przełączenie na jedną z pozostałych scen zachowuje poprzednio załadowaną siatkę. Kolejne polecenie ładowania zastępuje ją i unieważnia poprzednie zadanie. Zamknięcie procesu zwalnia pamięć.

1. Po komunikacie `READY 3` wyślij wiersz `mesh N` zakończony znakiem LF. Liczba trójkątów N może wynosić od 1 do 20 000 000.
2. Bezpośrednio po LF wyślij N rekordów po 60 bajtów, bez separatorów. Każdy rekord to 15 wartości float32 little-endian. Zawiera kolejno pozycje XYZ trzech wierzchołków, albedo RGB i emisję RGB. Wymagane są skończone wartości i niezerowe pole trójkąta w arytmetyce float32.
3. Po sprawdzeniu danych, zbudowaniu BVH i ewentualnym przesłaniu na GPU proces odpowiada `OK`. Dopiero wtedy przygotuj zadanie. W poleceniu `prepare` dla sceny 4 po liście wierszy obrazu podaj 16 liczb tekstowych. Kolejno są to trzy współrzędne oka, trzy współrzędne celu, trzy składowe wektora góry, pionowy kąt widzenia w stopniach, kolor RGB horyzontu i kolor RGB zenitu. Scena 4 nie dodaje domyślnego podłoża.
4. Po 16 parametrach widoku można dopisać liczbę źródeł punktowych od 0 do 8 i po sześć liczb na źródło. Są to kolejno pozycja XYZ i nieujemne natężenie promieniowania RGB w skali liniowej. Pominięcie listy oznacza zero świateł punktowych. Zmiana listy nie wymaga ponownego przesyłania siatki.

### Oświetlenie punktowe

Źródło jest izotropowe. Przy współrzędnych w metrach jego natężenie promieniowania podaj w W/sr. Jeżeli znana jest całkowita moc źródła, podziel ją przez `4π`. Dla odległości `r` od źródła, albedo `ρ`, natężenia `I` i kąta `θ` między normalną a kierunkiem do światła wkład widocznego źródła wynosi `ρ I max(0, cos θ) / (π r²)`. Algorytm mnoży go przez iloczyn albedo poprzednich odbić. Wkład źródła pokrywającego się z punktem trafienia jest pomijany.

Silnik sprawdza widoczność od powierzchni do pozycji światła przy każdym trafieniu, na którym pozostało co najmniej jedno odbicie. Przesunięcie początku promienia cienia wzdłuż normalnej ogranicza samozacienianie. Geometria za światłem nie zasłania źródła. Punktowe źródła nie mają powierzchni, więc losowy promień odbity nie może ich ponownie trafić. Emisja trójkątów jest niezależna. Jeśli zastępujesz świecący panel źródłem punktowym o równoważnej mocy, wyłącz emisję tego panelu. Podczas porównań zachowaj tę samą listę świateł dla każdego wariantu i jego referencji.

### Pamięć i pomiary

Każdy proces ma pełną kopię geometrii. Dla typowego układu struktur C++ jeden obiekt zajmuje 64 bajty, a węzeł BVH 36 bajtów. Węzłów jest co najwyżej tyle, ile trójkątów. Dla 10 milionów trójkątów zaplanuj do 1 GB na te dwie tablice na proces. W trakcie przygotowania wariantu GPU potrzebna jest pamięć zarówno na hoście, jak i na urządzeniu. Po skopiowaniu danych na GPU proces zwalnia hostowe tablice tej siatki. Osobno uwzględnij koszty buforów RGB, koordynatora, MPI i sterownika.

W pomiarach porównaj dwa przypadki. Dla jednorazowego obrazu wlicz odczyt danych, komunikację, inicjalizację urządzeń i budowę BVH. Dla serii obrazów na tej samej siatce raportuj koszt przygotowania osobno i podziel go przez rzeczywistą liczbę obrazów, obliczając średni koszt całkowity.

## Powtarzalność i kontrola błędu

Generator w `sampling.hpp` wykorzystuje 32-bitową funkcję mieszającą PCG RXS-M-XS. Klucz zależy od ziarna oraz globalnych współrzędnych piksela. Każda ścieżka rozpoczyna losowanie od własnego licznika wyznaczonego przez indeks próbki. Skrócenie jednej ścieżki nie zmienia próbek następnych ścieżek.

Przy tym samym ziarnie pierwsze 16 próbek przebiegu z 64 próbkami odpowiada przebiegowi z 16 próbkami. Dzięki temu łatwiej porównać warianty, ale ich błędy są skorelowane. Zastosuj osobne ziarna dla referencji i walidacji. Powtórzenie z jednym ziarnem sprawdza stabilność czasu. Rozrzut błędu Monte Carlo wymaga wielu ziaren.

Przed właściwym pomiarem sprawdź różnicę między dwiema niezależnymi referencjami na tych samych scenach. Dla `path` osobno zwiększ głębokość, ponieważ sam wzrost liczby próbek nie usuwa błędu obcięcia ścieżek. Wartości referencyjne również są przybliżeniem.

Powierzchnie są nieprzezroczyste. Promień wtórny startuje w odległości 0,0001 jednostki od powierzchni, a odległość graniczna wynosi 10 000. Po zmianie skali świata te stałe wymagają weryfikacji. Przy porównywaniu CPU i GPU należy uwzględnić różnice zaokrągleń, funkcji trygonometrycznych i klasyfikacji promieni stycznych do powierzchni.

## Testy

Plik `tests.cpp` można skompilować osobno w C++17. Testy obejmują przecięcia, rozkład kierunków, zgodność początkowych próbek, powtarzalność, wpływ ziarna, zakres RGB i wkład światła pośredniego. Dla scen własnych sprawdzają też działanie kamery, emisję HDR, walidację danych oraz zgodność BVH z liniowym przeglądem geometrii dla 2048 promieni. Testy strumienia binarnego sprawdzają granicę bloku odczytu, zmianę kamery bez zastępowania BVH, obcięcie danych oraz odrzucanie niepoprawnych trójkątów. Testy świateł punktowych sprawdzają osłabienie z odległością, wpływ kąta, zasłanianie, ograniczenie liczby odbić i światło pośrednie po dwóch odbiciach.

Dodatkową próbę obciążenia wykonano na CPU z 10 046 405 syntetycznymi trójkątami. Po przesłaniu siatki sprawdzono renderowanie, powrót ze sceny 3 do sceny 4 i zastąpienie danych inną siatką. Próba dotyczyła pojemności i poprawności protokołu. Geometria była generowana losowo, więc na jej podstawie nie można ocenić wydajności renderowania konkretnej sceny referencyjnej.
