# Temat rozprawy i związek z pracą Pawła Rościszewskiego

**Wielokryterialna optymalizacja czasu wykonania i zużycia energii równoległych algorytmów renderowania w heterogenicznych systemach HPC przy zadanej dokładności obrazu**

Pierwotny temat jest merytorycznie poprawny, ale obejmuje niemal całą grafikę komputerową. Sześć widoków, śledzenie ścieżek i obliczanie okluzji otoczenia uzasadniają węższy zakres. W tym sformułowaniu minimalizujemy czas oraz energię, a dopuszczalny błąd obrazu ustalamy przed pomiarem. Otrzymujemy zadanie dwukryterialne z ograniczeniem. Jeżeli celem będzie również poprawianie obrazu po spełnieniu progu, osobno wyznaczymy front trzech kryteriów, dodając błąd jako trzeci cel.

**Pytanie badawcze.** Kiedy opłaca się wykonać dodatkowe obliczenia próbne lub skorzystać z wyników poprzedniego zadania, aby dobrać parametry renderowania i podział pracy między urządzeniami? Koszt decyzji może przekroczyć oszczędność nawet wtedy, gdy wybrana konfiguracja jest najlepsza w przebadanej siatce.

## Co daje wcześniejsza rozprawa

Punktem odniesienia jest rozprawa Pawła Rościszewskiego [Optimization of hybrid parallel application execution in heterogeneous high performance computing systems considering execution time and power consumption](https://arxiv.org/abs/1809.07611v1), Politechnika Gdańska, 2018. Poniżej podano numery stron drukowanych oraz odpowiadające im strony załączonego PDF w wersji pierwszej, licząc od okładki.

| Fragment rozprawy | Ustalenie autora | Konsekwencja dla badań renderowania |
| --- | --- | --- |
| Rozdz. 1.2, definicje 9–14 i równania 1.1–1.3, s. 6–8, PDF 19–21 | Model obejmuje parametry algorytmu, ustawienia wykonania i przypisanie procesów do urządzeń. Zakłada poprawność wyniku. Główne cele to czas i średnia moc. Autor rozpatruje też ograniczenie mocy maksymalnej. | W rendererze zmiana liczby próbek i głębokości ścieżek wpływa na błąd. Trzeba zmierzyć go również na nowych ziarnach po wyborze konfiguracji. |
| Rozdz. 3.1.3, s. 41–42, PDF 54–55 | Przegląd literatury pokazuje, że zbiór rozwiązań niezdominowanych dla czasu i energii może być mniejszy niż dla czasu i mocy. | Warto wyznaczyć oba fronty z tych samych prób. Możliwe jest jedno rozwiązanie najlepsze jednocześnie pod względem czasu i energii. |
| Rozdz. 5.1, s. 63–64, PDF 76–77 | Autor rozdziela optymalizację implementacji, mapowanie procesów, strojenie parametrów i właściwe wykonanie. Dopuszcza wspólny dobór mapowania i parametrów. | Zamrozić wersję renderera przed porównaniem strategii. Osobno ocenić rozdział stałej pracy oraz zmianę nakładu obliczeń przy zadanej dokładności. |
| Rozdz. 5.2, s. 67–69, PDF 80–82 | MERPSYS łączy modele operacji obliczeniowych i komunikacji z symulacją zdarzeń dyskretnych. Uwzględnia synchronizację oraz pobór mocy w bezczynności. | Porównać koszt decyzji opartej na próbach fragmentów obrazu z prostą prognozą opartą na kalibracji urządzeń i komunikacji. Skalibrowanie modelu też kosztuje. |
| Rozdz. 6.2.2, s. 89–95, PDF 102–108 | Dla uczenia sieci neuronowej autor analizuje od 1 do 8 GPU przy dwóch rozkładach pracy. Podaje 2 godziny i 10 minut symulacji oraz 335 godzin łącznego czasu odpowiadających wykonań. Jeden rozkład jest hipotetyczny. | To porównanie kosztów oceny konfiguracji. Na jego podstawie nie można przewidzieć przyspieszenia renderowania. Dla każdej metody trzeba osobno zmierzyć pełny koszt uzyskania wyniku. |
| Rozdz. 7, s. 98–99, PDF 111–112 | Wśród dalszych kierunków autor wymienia ponowny dobór parametrów podczas wykonania. | Sam pomysł dynamicznego strojenia ma wcześniejsze precedensy. Potencjalny wkład wymaga konkretnej reguły decyzyjnej i porównania z literaturą późniejszą niż ta rozprawa. |

### Przykład liczbowy z rysunku 6.19

Na s. 95 (PDF 108) obie kolumny tabeli zawierają **symulacje**. Nazwa „Actual” oznacza rzeczywisty rozkład danych wejściowych. Dla ośmiu GPU można obliczyć energię z czasu i średniej mocy w tym samym oknie. Ostatnia kolumna poniżej to przeliczenie własne według wzoru E [kWh] = T [s] × P [W] / 3 600 000.

| Rozkład pracy | Czas [s] | Średnia moc [W] | Energia [kWh] |
| --- | ---: | ---: | ---: |
| Rzeczywisty | 38 286 | 437,595 | 4,6538 |
| Hipotetyczny wyrównany | 36 219 | 462,498 | 4,6531 |

Wyrównanie pracy skróciło symulowany czas o około 5,4% i zwiększyło średnią moc o około 5,7%. Obliczona energia zmieniła się o mniej niż 0,02%. Tak mała różnica nie uzasadnia wniosku o mierzalnej oszczędności na sprzęcie. Przykład wyjaśnia, dlaczego warto mierzyć energię całej alokacji, również podczas czekania na najwolniejsze urządzenie.

## Co konkretnie sprawdzić w projekcie

Proponowana metoda ma wybierać między bezpośrednim wykonaniem, wykorzystaniem historii oraz kolejną próbą na fragmentach nowego kadru. Przy decyzji uwzględniałaby przewidywaną liczbę ponownych użyć planu. Poniższe hipotezy dotyczą projektu eksperymentu. Ich rozstrzygnięcie wymaga pomiarów.

| Hipoteza | Porównanie | Miara rozstrzygająca |
| --- | --- | --- |
| H1. Próby na wybranych fragmentach pozwalają lepiej wykorzystać budżet strojenia niż losowanie. | Przy tym samym limicie sekund, a w drugiej serii dżuli, porównać dobór częściowy z losowym. Mała pełna siatka służy wyłącznie do oceny straty. | Dla ustalonego terminu i progu błędu porównać energię do uzyskania obrazu oraz częstość niedotrzymania warunków. W osobnym wariancie ustalić limit energii i mierzyć czas. |
| H2. Krótka kontrola trafności historii zmniejsza koszt błędnego transferu. | Porównać transfer bez kontroli, transfer z kontrolą i dobór bez historii. Sprawdzić oba kierunki transferu w parach widoków i oddzielnie transfer między rodzinami. | Zmierzyć częstość oraz wielkość strat względem metody bez historii. Wliczyć narzut kontroli także wtedy, gdy poprzedni plan był trafny. |
| H3. Uwzględnienie komunikacji i bezczynności poprawia wybór zestawu urządzeń względem samych wag przepustowości. | Przy identycznych próbkach i głębokości porównać najszybsze pojedyncze urządzenie, podział równy, podział według przepustowości i dobór z kosztem komunikacji. | Przy wspólnym terminie i jakości porównać dżule na poprawny obraz, czas najwolniejszego wykonawcy i koszt zebrania wyniku. Powtórzyć na różnych fizycznych węzłach. |

Przed właściwym badaniem ustalić minimalną korzyść praktyczną i dopuszczalny wzrost ryzyka porażki. Osobno wykazać próby bez wyniku dopuszczalnego. Jeżeli po uwzględnieniu strojenia korzyść zanika albo metoda częściej przekracza przyjętą tolerancję porażek, wynik nie potwierdza hipotezy dla badanego przypadku.

### Podział sześciu widoków

* **Intel New Sponza** i **NVIDIA Emerald Square** reprezentują dwie osobne rodziny. Każdą kolejno wyłączyć z historii i doboru parametrów metody.
* **Amazon Bistro Interior** i **Amazon Bistro Exterior** tworzą parę do sprawdzenia transferu między wariantami tego samego środowiska.
* **Subway Platform** i **Subway Train** sprawdzają zmianę punktu obserwacji z peronu do wnętrza wagonu. Oba kadry pochodzą ze statycznego modelu [R46 Alexa Muriasa](subway.md). Przy zmianie kamery pozostawiono wspólną geometrię, materiał i oświetlenie.

Sześć widoków daje cztery rodziny. W ocenie transferu między rodzinami oba widoki Bistro lub oba widoki Subway należy odkładać razem. Ziaren obrazu i powtórzeń czasowych nie wolno liczyć jako nowych rodzin. Przy czterech rodzinach należy pokazać wyniki każdej z nich. Uogólnienie na inne typy grafiki wymaga odrębnych zadań.

### Co musi obejmować bilans

Zacząć od jednego obrazu i planu bez strojenia. Później zestawić koszt doboru z oszczędnością dla serii obrazów. Dla N użyć planu obliczyć łączny koszt wyboru i wszystkich N wykonań. Do wyboru zaliczyć obliczenie wzorca użytego podczas selekcji, próby odrzucone oraz sprawdzenie historii. Koszt wytworzenia historii przedstawić osobno dla historii istniejącej i tworzonej od początku. Niezależny audyt naukowy nie może wpływać na decyzję.

W [metodyce pomiarów](metodyka.md) rozróżniono czas referencji, czas poszukiwania i sumę energii mierzonych partii. Pełny bilans wymaga wspólnego okna obserwacji wszystkich węzłów. Średnią moc liczyć jako iloraz energii i czasu z tego samego okna dla każdej próby. Iloczyn oddzielnych median mocy i czasu nie jest wiarygodnym oszacowaniem mediany energii. Szczegóły dalszych doświadczeń zawiera [plan badań](badania.md).
