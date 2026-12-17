# Co dokładnie mierzy GFX Research HPC

Ten dokument dotyczy eksperymentów graficznych uruchamianych przez `run` i `study`.

## Jednostka obserwacji

Jedną konfigurację wyznaczają liczba próbek na piksel, maksymalna liczba odbić i plan wykonania. Plan zawiera urządzenia oraz ich parametry. Plany badane w jednym uruchomieniu mają tę samą kamerę, rozdzielczość, scenę, algorytm i ziarno. Wspólny ciąg losowań zmniejsza różnice wynikające z przypadku między wariantami, ale koreluje ich błędy.

W każdym powtórzeniu program losuje kolejność konfiguracji. Przed każdą próbą przygotowuje rozmiary buforów i listę wierszy oraz wykonuje `warmup` przebiegów. Rozgrzewkę pomija przy wyliczaniu mediany. Oznacza to, że badamy ponowne wykonania w zainicjalizowanym środowisku. Dla niezależnego pomiaru jednorazowego zadania trzeba dodatkowo uwzględnić koszt uruchomienia procesów, kompilacji wykonywanej przez sterownik i przygotowania danych.

Procesy GPU i CPU działają równocześnie po wysłaniu im poleceń. Przydział wierszy jest statyczny i przeplatany według wag. W obrębie CPU kolejne wiersze pobierają wolne wątki ze wspólnego licznika. Nie ma kradzieży pracy pomiędzy procesami. Jeżeli jeden z nich kończy znacznie wcześniej, porównaj jego `worker_batch_ms` i liczbę wierszy z pozostałymi. W przypadku dużej nierównowagi powtórz pomiar z innymi wagami.

## Czas i energia w trybie MPI

Ranga 0 wysyła ustawienia do pozostałych rang. Każda wyznacza ten sam deterministyczny przydział wierszy do urządzeń. Układ pakietu danych jest liczony dla każdej próby. Dla małych scen OBJ koordynator przekazuje geometrię przy każdym przygotowaniu. Dla dużego modelu binarnego przekazuje ścieżkę, skrót i parametry widoku. Każdy aktywny proces natywny wczytuje trójkąty przez lokalny proces Pythona oraz buduje BVH przy pierwszym użyciu nowego bufora. Kolejne wywołania tego procesu ponownie wykorzystują dane. Koszty te i przesłanie danych do GPU są poza `time_ms`, lecz wchodzą do czasu przeszukiwania, jeśli wykonano je w trakcie oceny konfiguracji. Przed pomiarem procesy przygotowują bufory i przypisują wiersze z globalnymi współrzędnymi. Ewentualna rozgrzewka wykonuje pełną ścieżkę przesyłania wyników.

Każda ranga uruchamia swoje procesy wykonawcze. W każdej iteracji pobiera od nich liniowe RGB float32 i przekazuje swoją część do MPI. Operacja `Gatherv` zbiera bufory różnej długości, także puste. Ranga 0 odtwarza kolejność wierszy. Animacji i kompresji obrazu nie ma w tej ścieżce. Liczba bajtów RGB dla wiersza to 12 razy szerokość obrazu.

| Pole | Interpretacja w trybie MPI |
| --- | --- |
| `prepare_ms` | Czas wywołania przygotowania na koordynatorze przed rozgrzewką, w tym pierwszy transfer geometrii do procesu, budowa BVH i załadowanie na urządzenie, jeśli wystąpiły. Pierwsze użycie CPU rangi 0 do referencji zapisuje się osobno w manifeście. |
| `batch_ms` | Czas zegara monotonicznego rangi 0 od powrotu z bariery startowej do powrotu z końcowej. Obejmuje wszystkie obrazy w partii, komunikację z lokalnymi procesami, synchronizację, zebranie danych i odtworzenie obrazu. |
| `time_ms` | Czas partii podzielony przez liczbę obrazów. Każdy obraz jest osobno zbierany. |
| `collect_ms` | Część czasu na obraz spędzona przez rangę 0 na `Gatherv` i składaniu RGB. Obejmuje również część oczekiwania, nie stanowi pomiaru samego łącza. |
| `remote_bytes` | Bajty pikseli otrzymane od pozostałych rang na obraz, bez nagłówków i danych kontrolnych. Mogą pochodzić z tego samego hosta. |
| `row_counts` | Liczba wierszy na urządzenie, np. klucz `r1/cpu:0` oznacza CPU drugiej rangi. |
| `worker_batch_ms` | Czasy pracy poszczególnych procesów wykonawczych w partii. Mogą się nakładać. |
| `domain_batch_j` | Dodatnie przyrosty liczników każdego węzła, również gdy nie renderuje wierszy w danym planie. |

Odczyt liczników na każdym hoście poprzedza barierę startową i następuje po barierze końcowej. Okno energii obejmuje więc również oczekiwanie podczas uzgadniania startu. Dane są agregowane na randze 0. Nie wyliczamy czasu jako różnicy zegarów na dwóch komputerach. Przed właściwym pomiarem sprawdź, czy przebieg jest długi w stosunku do kosztu synchronizacji i okresu odświeżania czujników.

Przy ocenie skalowania używaj tego samego trybu MPI także dla wariantu z jednym urządzeniem. W wielorangowej alokacji taki plan nadal obejmuje synchronizację pozostałych rang. Jeżeli badasz koszt ich obecności, wykonaj też osobne uruchomienie z jedną rangą. Zmiana liczby hostów wymaga osobnego eksperymentu. Polecenie `compare` sprawdza strategie strojenia przy stałych warunkach, dlatego odrzuca inną topologię.

## Czas i energia w trybie lokalnym bez MPI

Miarą czasu jest różnica wskazań zegara monotonicznego koordynatora od rozpoczęcia wysyłania poleceń do potwierdzenia zakończenia przez wszystkie procesy. Wynik jest wtedy w pamięci RAM poszczególnych procesów. Wliczamy synchronizację, skopiowanie z GPU do RAM oraz narzut krótkich komunikatów sterujących. Wyłączamy przesyłanie całych fragmentów przez potoki do Pythona, składanie obrazu, metryki i zapis plików. Przy bardzo małych zadaniach narzut sterowania może zdominować pomiar.

Przy `batch = B` każdy proces wykonuje swoją część B razy z identycznym wejściem. Procesy synchronizują się na końcu partii. Wynik `time_ms = batch_ms / B` opisuje zamortyzowany koszt obrazu. Do badania opóźnienia pojedynczego zadania ustaw `batch = 1`. Zmierz również zadanie większe, jeżeli pojedynczy obraz jest zbyt krótki dla licznika energii.

Odczyt liczników następuje tuż przed uruchomieniem zegara i tuż po zatrzymaniu. Dla jawnie wybranych, rozłącznych domen sumujemy dodatnie przyrosty liczników w J i dzielimy przez B. Czas i energia w tabeli to oddzielne mediany. MAD czasu to mediana modułu różnicy od jego mediany. Jeżeli potrzebujesz EDP, wyznacz dla każdej próby `energy_j * time_ms / 1000` w J·s i dopiero potem podsumuj rozkład.

## Wspólny bilans strojenia

| Pole w `summary.json` | Znaczenie |
| --- | --- |
| `reference_time_s` | Utworzenie referencji, pobranie danych, zapis wzorca i podglądu |
| `measured_time_s` | Suma czasów wszystkich mierzonych partii, w tym wstępnych, bez rozgrzewek |
| `measured_energy_j` | Suma energii tych samych partii. Nie obejmuje rozgrzewek, referencji ani pracy Pythona między próbami |
| `search_time_s` | Czas strategii z przygotowaniem prób, rozgrzewkami, częściowymi obliczeniami, odczytami obrazów, oceną, logiem i selekcją, po odjęciu eksportu obrazów |
| `image_export_time_s` | Czas tworzenia podglądów i opcjonalnego zapisu obrazów liniowych kandydatów |

W obu trybach czas strategii nie zawiera uruchamiania procesów, budowania referencji, generowania końcowego raportu i wcześniejszej siatki źródłowej. Na potrzeby pełnego bilansu energii całego strojenia użyj ciągłego pomiaru zewnętrznego obejmującego także pracę między próbami. Eksport jest odjęty czasowo, lecz może zmieniać temperaturę i stan energetyczny urządzeń pomiędzy próbami.

## Jakość

Dla obrazu liniowego RGB o wymiarach W × H liczymy pierwiastek średniej z kwadratów różnic wszystkich 3WH składowych względem niezależnie wyrenderowanego wzorca CPU. Dla AO kanały są identyczne. Średnia obejmuje również tło. Nie porównuj bezpośrednio wartości RMSE różnych algorytmów i odmiennych kadrów. Przed publikacją uzupełnij wyniki o maskę widocznej geometrii, przestrzenną mapę błędu i rozkład błędu regionalnego.

Pierwsza próba danej konfiguracji dostarcza obrazu do oceny. Dla więcej niż jednego powtórzenia sprawdzamy dodatkowo zgodność SHA-256 pierwszego i ostatniego obrazu. Nie zwiększa to liczby niezależnych próbek jakości. Jeżeli zmieniasz ziarno w kolejnych seriach, weryfikuj również stabilność samego wzorca. Funkcja `verify --references` podaje RMSE między dwiema referencjami na różnych ziarnach. Dodatkowo dla path tracingu porównuje pierwotną i zwiększoną głębokość przy tym samym ziarnie, jeśli głębokość nie osiągnęła limitu 64.

Dwa bliskie sobie wzorce nadal mogą mieć wspólny błąd systematyczny. Wzorzec jest wynikiem tego samego modelu o większym budżecie. Do weryfikacji poprawności modelu wykorzystaj również sceny z wynikiem analitycznym lub niezależny renderer.

## Wybór i kontrola kosztu strojenia

1. Warunek dopuszczalności to `rmse <= max_rmse`. Wśród dopuszczalnych konfiguracji A dominuje B, jeżeli we wszystkich wybranych celach A jest co najmniej tak dobra jak B i w jednym celu jest lepsza. Wszystkie cele są minimalizowane. Identyczne punkty pozostają na froncie razem. Brak dopuszczalnej konfiguracji oznacza pusty front.
2. Strategia `pilot` dzieli obraz na poziome przedziały i losuje jeden wiersz z każdego. Przelicza te same współrzędne co w pełnym obrazie. Wykorzystuje odpowiednie wiersze uprzednio obliczonego wzorca. Małe próbki mogą pominąć cienkie obiekty albo obszary trudne do renderowania. Wynik wstępny służy wyłącznie do selekcji.
3. Strategie `pilot` i `transfer` wybierają kolejne warstwy Pareto. Jeżeli warstwa nie mieści się w budżecie, selekcja zachowuje kolejno minima poszczególnych celów w kolejności z TOML, a następnie punkty najdalej od dotychczas wybranych w znormalizowanej przestrzeni. Przy niewystarczającej liczbie dopuszczalnych wyników uzupełnia listę najbliższymi progu. Każdy wybrany kandydat musi ponownie spełnić warunek dla pełnego obrazu docelowego.
4. `compare` sprawdza zgodność sprzętu zapisanego w manifeście, skrótów kodu źródłowego, parametrów i planów. Sprawdza też identyfikatory kandydatów. Wersje sterowników, temperatury i inne programy uruchomione w tle trzeba udokumentować niezależnie. Podczas serii nie zmieniaj źródeł, nawet plików dotyczących raportowania.
5. Pokrycie frontu to liczba punktów pełnego frontu zachowanych do końcowej oceny podzielona przez liczebność tego frontu. Stratę wyboru liczymy względem najlepszej dopuszczalnej konfiguracji pełnej siatki. Dla czasu jest to `T_grid(wybrana) / T_grid(najszybsza) - 1`. Oba czasy pochodzą z tej samej siatki. Strata zatrzymanego podzbioru wykorzystuje najlepszy wynik siatki w podzbiorze. Rozróżnienie pokazuje, czy zawiodła selekcja wstępna, czy wybór końcowy.
6. Brak możliwej oceny oznacza `null`. W `medians.csv` każda statystyka ma liczność `n_...`. Raportuj również odsetek nietrafionych progów, aby nie pomijać nieudanych prób. Zgodność z siatką nie dowodzi globalnej optymalności poza zbadanym zbiorem.

## Pliki po uruchomieniu

* `manifest.json` zawiera efektywne ustawienia po nadpisaniach z CLI, metadane procesora, kompilatora, pracowników i liczników, skróty plików, ziarna oraz decyzje. Status `incomplete` oznacza przerwaną serię.
* `trials.csv` zawiera pełną kolejność prób, czasy, rozmiary porcji i energię domen. Pole `rmse` jest wypełniane przy pierwszej próbie danego kandydata w danej fazie. Pola z rozbiciem na urządzenia to JSON w komórce CSV.
* `pilot.csv` obejmuje wyłącznie wyniki wstępne. `summary.csv` i `summary.json` zawierają wyniki pełnych obrazów. `report.html` odwołuje się do podglądów PNG obok raportu.
* `reference.rgb32f` i opcjonalne `images/*.rgb32f` zawierają liniowe RGB float32 little-endian, bez nagłówka i bez odstępów, wierszami od góry. W NumPy odczytasz je przez `np.fromfile(path, dtype="<f4").reshape(height, width, 3)`. Podglądy PNG są przekształcone do sRGB.
