# Plan badań nad kosztem strojenia w systemach heterogenicznych

**Proponowany temat rozprawy**

Wielokryterialna optymalizacja czasu wykonania i zużycia energii równoległych algorytmów renderowania w heterogenicznych systemach HPC przy zadanej dokładności obrazu

## 1. Co wymaga odpowiedzi

Czy na podstawie niewielu fragmentów nowego zadania i historii podobnych obliczeń można dobrać konfigurację spełniającą próg błędu, oszczędzając czas oraz energię po uwzględnieniu kosztu samego wyboru? Kiedy bardziej opłaca się wykonać zadanie od razu z ustalonymi parametrami?

Warto rozdzielić dwie decyzje. Najpierw zbadaj podział **tej samej pracy** między urządzeniami przy stałym algorytmie. Następnie dopuść zmianę nakładu obliczeń, np. liczby próbek i głębokości ścieżki, przy ustalonym kryterium jakości. Przyspieszenie wskutek mniejszej liczby próbek i przyspieszenie równoległe mają różne znaczenie.

Proponowany wkład to reguła decydująca, kiedy zaufać wcześniejszym pomiarom, kiedy zebrać kolejne dane, a kiedy zakończyć strojenie. Samo wykorzystanie MPI, frontu Pareto, prób częściowych lub transferu konfiguracji nie przesądza o nowości naukowej. Przed zamknięciem tematu zestaw założenia reguły z publikacjami o automatycznym strojeniu, optymalizacji wielokryterialnej i pomiarach o różnej dokładności.

### Hipotezy do sprawdzenia

| Hipoteza | Jak ją podważyć |
| --- | --- |
| H1. Ocena na rozproszonych przestrzennie fragmentach pozwala wybrać lepsze konfiguracje niż losowanie przy tym samym budżecie strojenia. | Na odłożonych scenach zmierz odsetek naruszeń progu oraz stratę czasu i energii względem zbioru odniesienia. Uwzględnij sceny z lokalnym, rzadkim źródłem światła. |
| H2. Kontrola zgodności rankingu ogranicza ryzyko nieudanego transferu między zadaniami. | Zmierz, jak często bezpośredni transfer i transfer z kontrolą przegrywają z metodą bez historii. Wykaż narzut kontroli również dla dobrze dopasowanych źródeł. |
| H3. Włączenie kosztu komunikacji i bezczynności pozwala lepiej dobrać zestaw urządzeń niż kalibracja samą przepustowością. | Porównaj wybór urządzeń na niewidzianych scenach z najszybszym pojedynczym urządzeniem, wszystkimi urządzeniami i wagami z kalibracji lokalnej. Oceń czas oraz dżule na poprawny wynik. |

Określ z góry minimalną praktycznie istotną korzyść i akceptowalny wzrost ryzyka niedotrzymania jakości. Jeśli metoda przynosi korzyść tylko dla serii obrazów, raportuj najkrótszą opłacalną serię.

## 2. Zestaw zadań

| Zadanie i stan implementacji | Powód wyboru | Miary i zmienne |
| --- | --- | --- |
| Path tracing, CPU oraz kod HIP i CUDA | Zmienna liczba przecięć i odbić, nieregularny dostęp do BVH, statyczny podział pikseli | Czas i energia na obraz, błąd liniowego RGB, liczba próbek, głębokość, liczba wątków, rozmiar bloku, wagi urządzeń |
| Ambient occlusion, te same backendy | Krótsze ścieżki na tej samej geometrii pozwalają sprawdzić wrażliwość na koszt zebrania wyniku | Liczba próbek przy głębokości 1, błąd względem niezależnej referencji AO, bajty na obraz |
| [Erozja termiczna](teren.md), odrębny przykład NumPy i MPI na CPU | Kolejne kroki zależą od danych sąsiadów, co pozwala badać komunikację w każdej iteracji | Czas najwolniejszej rangi, koszt wymiany brzegów, aktualizacje na sekundę, błąd wysokości, dryf sumy, float32 i float64 |
| Widoczność komórek lub wypalanie oświetlenia, proponowane rozszerzenie | Wielokrotne wykorzystanie kosztownego wyniku i inny rozkład pracy | Dla widoczności licz oddzielnie błędne odrzucenia i nadmiar widocznych komórek. Dla lightmap kontroluj błąd na powierzchniach i szwach. |

Zacznij od path tracingu i AO. Traktuj je jako dwa warianty obciążenia korzystające z tego samego kodu geometrii. Erozja daje niezależny test komunikacji. Aby oceniać na niej ogólność metody wyboru konfiguracji, dodaj adapter do tego samego protokołu strojenia oraz pomiar energii. Aktualny przykład erozji sprawdza poprawność i czasy. Dodatkowy algorytm ma sens wtedy, gdy sprawdza konkretną hipotezę.

### Podział danych przed rozpoczęciem strojenia

1. Zachowaj sześć ustawionych kamer i stałe oświetlenie dla każdego modelu. Po zmianie geometrii, kamery lub materiału oznacz serię nowym identyfikatorem.
2. W analizie między rodzinami grupuj razem oba warianty Bistro i oba ujęcia metra. Intel New Sponza i NVIDIA Emerald Square tworzą dwie pozostałe rodziny. Z 30 uporządkowanych par 4 dotyczą transferu wewnątrz rodziny, a 26 między rodzinami. Pary mają wspólne źródła i cele.
3. Dla oceny transferu między rodzinami kolejno wyłączaj całą rodzinę z tworzenia historii i wyboru parametrów metody. Dobieraj progi w wewnętrznym podziale pozostałych danych. Jako końcowy test zachowaj dodatkową scenę, której wyników nie przeglądano podczas projektowania reguły. Dostępne w repozytorium podglądy i wykonane próby traktuj jako dane pilotażowe.
4. Odłóż również ziarna weryfikacyjne, widoki i układy sprzętu. Transfer na inną kartę wymaga osobnego badania. Obecna komenda transferu kontroluje zgodność platform. Przy zmianie sprzętu trzeba zdefiniować mapowanie parametrów, ponowną kalibrację i obsługę niedozwolonych konfiguracji.
5. Udokumentuj [warianty scen i uproszczenia](katalog.md). Pomiar z neutralnym materiałem dobrze nadaje się do izolacji kosztu geometrii. Przed uogólnieniem na pełne renderery dołącz przynajmniej jedną serię z teksturami i maskami przezroczystości po wdrożeniu ich obsługi.

## 3. Eksperyment z wyborem konfiguracji

[Protokół](plan.md) rozdziela trzy rodzaje porównań. Polecenie `run.py run` porównuje strategie o ustalonej liczbie pełnych ocen i wspólnym pełnym wzorcu. W `experiments.replay` limitem jest suma kosztów zmierzonych partii. Strategia częściowa liczy wzorzec na wybranych wierszach. W `experiments.live` mierzymy koszt uzyskania pojedynczego wyniku, łącznie z przygotowaniem urządzeń i próbami. Pełna siatka wyznacza punkt odniesienia wyłącznie w obrębie przetestowanej przestrzeni.

**Proponowana reguła do opracowania.**

1. Z poprzednich przebiegów wyznacz zbiór kandydatów spełniających próg jakości. Dodaj plan domyślny, najlepsze pojedyncze urządzenia i losowe konfiguracje spoza czołówki. W przypadku braku historii zacznij od planów bazowych.
2. Wykonaj próbę na tych samych rozproszonych fragmentach wejścia. Oddziel fragmenty do wyboru od fragmentów do kontroli. Badaj kilka poziomów kosztu. Użyj różnych przesunięć wierszy i sprawdź wpływ przejścia na kafle, aby wychwycić ryzyko okresowych struktur.
3. Porównaj porządek konfiguracji źródłowych i docelowych, np. współczynnikiem Kendalla z obsługą remisów, osobno dla czasu i energii. Zmierz też zgodność kwalifikacji według błędu. Mała próba lub niespójny ranking powinny powodować rozszerzenie poszukiwania. Dobierz parametry reguły na danych rozwojowych.
4. W ramach pozostałego budżetu pogłębiaj ocenę rozwiązań bliskich granicy dopuszczalności i frontu Pareto. Zachowaj część budżetu na eksplorację oraz końcową walidację. Zdefiniuj z góry, który punkt frontu zostanie zwrócony, np. minimalna energia przy zadanym terminie i jakości.
5. Przerwij, gdy następny pomiar przekroczyłby budżet lub oszacowana oszczędność na pozostałych zadaniach nie pokrywa kosztu próby. Zapisuj każdy przypadek rezygnacji, awarii, braku pamięci i niespełnienia progu. Brak rozwiązania dopuszczalnego jest wynikiem eksperymentu.

Porównaj z wykonaniem bez strojenia, kalibracją przepustowości, losowaniem, samym pomiarem częściowym, samym transferem i przeszukaniem pełnym. Do większej przestrzeni dołącz uznaną metodę wieloetapowej selekcji, np. kolejne odrzucanie części kandydatów po zwiększeniu budżetu. Zbadaj też zachowanie proponowanej reguły po wyłączeniu kontroli transferu oraz po pominięciu kosztu komunikacji. Osobno porównuj taki sam limit sekund i taki sam limit dżuli. Raportuj osiągniętą jakość w funkcji faktycznie wydanego budżetu.

### Dokładność i koszt referencji

Ustal ekspozycję i przestrzeń wartości. Dla obrazu mierz RMSE w liniowym RGB, dodatkowo błąd w wydzielonych obszarach i pomocniczo miarę percepcyjną po identycznym przekształceniu obrazu. Przed wyborem progu oceń różnicę między dwiema niezależnymi referencjami o dużej liczbie próbek i wpływ dalszego zwiększenia głębokości. Wykorzystaj też prosty przypadek o znanym rozwiązaniu. Identyczność między procesami nie wykrywa wspólnego błędu modelu oświetlenia.

Dla zadania jednorazowego pełny wzorzec obliczony przed wyborem może być droższy od zadania. Opracuj wariant z kosztowną referencją tylko na wybranych obszarach. Dwa niezależne oszacowania pozwalają ocenić składnik losowy, ale nie wykryją wspólnego obciążenia wynikającego np. z obcięcia ścieżek. W końcowym audycie użyj niezależnego wzorca o większej głębokości. Dolicz do strojenia wszystkie wzorce, które wpłynęły na wybór. Koszt audytu naukowego wykaż oddzielnie.

## 4. Pomiary HPC

* **Skalowanie silne.** Na jednym, dwóch i w miarę dostępności czterech oraz ośmiu węzłach utrzymuj ten sam problem. Raportuj przyspieszenie T₁/Tₚ i dla identycznych zasobów sprawność T₁/(p · Tₚ). Zachowaj tryb MPI także przy jednej randze. Zmierz dodatkowo koszt obecności bezczynnych rang. Zestaw wyniki z modelem Amdahla i pokaż, które koszty rosną wraz z liczbą procesów.
* **Skalowanie słabe.** Zwiększaj rozmiar zadania proporcjonalnie do liczby jednakowych wykonawców. Dla erozji utrzymuj wymiary pasa na rangę oraz liczbę kroków. W renderingu można zachować stały kadr i zwiększać przybliżoną liczbę pikseli proporcjonalnie do p przy stałych proporcjach obrazu i liczbie próbek. Kontroluj liczbę promieni i zróżnicowanie kosztu pikseli. Zapisuj przepustowość oraz T₁/Tₚ.
* **Asymetria.** Sprawdź CPU, AMD, NVIDIA, oba GPU, CPU z każdym GPU i komplet. Porównaj podział równy, proporcjonalny do osobnej przepustowości oraz sąsiednie wagi. Użyj najlepszego pojedynczego urządzenia jako odniesienia. Raportuj stosunek przepustowości układu do sumy przepustowości osobnych urządzeń. Zbadaj koszt współdzielenia pamięci i PCIe.
* **Komunikacja.** Dla RGB32F koordynator odbiera 12 · szerokość · liczba zdalnych wierszy bajtów na obraz. Zmieniaj oddzielnie rozdzielczość i liczbę próbek. Dla erozji przez każdą granicę pasów przechodzą dwa wiersze na krok. Zweryfikuj opóźnienie i przepustowość sieci niezależnym testem dla właściwych rozmiarów komunikatów. Czas zebrania wyniku obejmuje oczekiwanie. Nie sumuj równoległych czasów jako czasu zadania.
* **Pamięć i wejście.** Mierz zimny start, wczytanie, przygotowanie BVH, kopiowanie na GPU i serię z gotowymi danymi. Zapisz szczyty RAM i VRAM, liczbę kopii geometrii, system plików i politykę buforowania. Obecny renderer replikuje geometrię na aktywnych urządzeniach. Dodanie węzła nie rozwiązuje przekroczenia pamięci pojedynczej karty.
* **Kontrola środowiska.** Zapisz rewizje obu repozytoriów, skróty scen, wersje MPI, kompilatorów, sterowników, parametry budowania, mapowanie NUMA, przypięcie rdzeni, identyfikatory GPU i trasę sieci. Losuj kolejność w blokach czasowych. Monitoruj temperaturę, zegary, ograniczenia termiczne i współdzielenie węzłów. Zbierz osobne serie po ponownej alokacji klastra.

### Energia i opłacalność

Rozdziel energię zadania na urządzeniach i energię całej alokacji. Dla drugiej użyj pomiaru na wejściu zasilania wszystkich węzłów w uzgodnionym oknie. Uwzględnij koordynatora i czas oczekiwania. Nie dodawaj ponownie liczników podzespołów do odczytu całej maszyny. Zapisz częstotliwość próbkowania, rozdzielczość, zakres i sposób synchronizacji. Sprawdź [granice pomiarów](metodyka.md) i [liczniki](energia.md). Brak danych nie oznacza zera.

Dla N wykorzystań planu oblicz T(N) = T_strojenia + N · T_zadania i analogiczne E(N). Wlicz kalibrację, wszystkie odrzucone próby, rozgrzewkę i selekcję. Koszt historii pokaż w dwóch wariantach, z poprzednimi wynikami już dostępnymi oraz z wytworzeniem ich od początku. Jeśli próbę można wykorzystać w wyniku końcowym, odejmij tylko rzeczywiście ponownie użyte obliczenia. Dla porównania z metodą bazową korzyść czasowa występuje, gdy N · (T_bazy − T_metody) przewyższa dodatkowy koszt strojenia. Dla niekorzystnej różnicy czasów sam wzrost N nie uzasadni dodatkowego kosztu. Policz drugi próg dla energii. Pokaż przypadek N = 1.

Dla strategii race-to-idle oraz pace-to-idle ustaw wspólny termin, wykonaj tę samą pracę, wlicz bezczynność do terminu i raportuj jego przekroczenia. Badaj rzeczywiste limity mocy i zegary wyłącznie tam, gdzie sprzęt i regulamin na to pozwalają. Obecne pole `profile` dokumentuje ustawienia. Narzędzia nie zmieniają częstotliwości ani limitów mocy.

## 5. Wnioskowanie i kolejność prac

W pilotażu oszacuj zmienność. Na jej podstawie dobierz liczbę niezależnych alokacji, widoków i powtórzeń potrzebną do wykrycia ustalonego efektu. Porównuj te same przypadki parami, podawaj medianę, MAD, rozkład i przedziały ufności. W bootstrapie zachowuj pary i grupuj obserwacje według niezależnych rodzin scen, widoków oraz alokacji. Kolejnych klatek tej samej próby nie traktuj jako niezależnych scen. Przy kilku rodzinach pokaż każdą osobno. Przy szerokich wnioskach o generalizacji rozszerz zbiór.

Dla rozwiązań dopuszczalnych podaj stratę względem najlepszego zmierzonego wariantu i pokrycie frontu. Przy porównaniu hiperobjętości zamroź skalowanie celów i punkt odniesienia przed testem. Pokaż też częstość porażek oraz ich koszt. Ponownie zmierz zwycięskie konfiguracje na niezależnych próbach, aby ograniczyć efekt wyboru wyjątkowo korzystnego pomiaru.

1. **Najpierw dane i poprawność.** Sprawdź [raporty techniczne](../examples/README.md), skonfiguruj dwie karty i oceń dostępność liczników. Zamroź kamery i progi po pilotażu.
2. **Następnie pomiary bazowe.** Zrealizuj [listę doświadczeń](plan.md) na lokalnym sprzęcie i na dwóch fizycznych węzłach. Sprawdź, czy w zadaniu jednorazowym pozostaje realny budżet na strojenie.
3. **Potem metoda.** Rozszerz kontrolę transferu o niepewność decyzji i prognozę kosztów. Zestaw rzeczywisty koszt wykonania z przewidywaniem zarejestrowanym przed uruchomieniem. Wyłączaj kolejno składniki metody, by ocenić wkład każdego z nich.
4. **Na końcu ocena niezależna.** Zamroź kod i konfiguracje, przeprowadź badanie na odłożonych rodzinach oraz innym sprzęcie. Zachowaj surowe dane, skrypty analizy i nieudane próby.

## Literatura na początek

* [Hoefler i Belli, Scientific Benchmarking of Parallel Computing Systems](https://htor.spcl.ethz.ch/publications/index.php?pub=222). Projektowanie i raportowanie eksperymentów równoległych.
* [Power Measurement Methodology](https://www.top500.org/static/media/uploads/methodology-2.0rc1.pdf). Zakres pomiarów i pokrycie systemu. Przydatny punkt odniesienia do opisania własnego stanowiska.
* [A Multi-Backend Autotuning Study of Feature Selection on GPUs](https://escholarship.org/content/qt06p8d0jz/qt06p8d0jz.pdf). Punkt wyjścia do przeglądu przenoszenia wiedzy między zadaniami i urządzeniami.
