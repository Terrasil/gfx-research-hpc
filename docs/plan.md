# Plan badań rozproszonych z GFX Research HPC

Szczegóły protokołu, podziału danych, miar i hipotez zawiera [plan badania HPC](badania.md).

## Pytanie badawcze

Kiedy zwiększenie liczby węzłów skraca czas przygotowania obrazu o zadanej dokładności na tyle, że rekompensuje koszt komunikacji, dodatkową energię i koszt poszukiwania odpowiedniej konfiguracji?

Zacznij od gotowego path tracingu. Scena `open` pozwala ocenić narzut najprostszego przypadku, `corridor` pokazuje wpływ odbić, a [galeria OBJ](../scenes/gallery.toml) wprowadza trójkąty, BVH i emitery. Ustal parametry kamery i zachowaj jedną własną scenę wyłącznie do końcowej oceny transferu. Przy pomiarach wydajności i energii w pierwszej kolejności utrzymuj stałą liczbę próbek i odbić. Zmieniając liczbę urządzeń oraz jakość równocześnie, trudno rozpoznać, skąd wynika przyspieszenie.

## Pierwsze eksperymenty

| Kolejność | Do wykonania | Wynik do zachowania |
| --- | --- | --- |
| 1 | Uruchomić `doctor` i `verify` dla dwóch rang na jednym komputerze, następnie na dwóch fizycznych serwerach. | Wersje oprogramowania, nazwy węzłów, identyfikatory PCI, zgodność bitowa, RMSE i przydziały wierszy. |
| 2 | Na dwóch węzłach wykonać profil CPU z planami ranga 0, ranga 1, oba węzły po równo i w proporcji 1 do 2. | Mediana czasu oraz MAD, czas zbierania RGB, ilość przesłanych danych i rozrzut czasów urządzeń. |
| 3 | Wyznaczyć udziały z pomiarów osobnych urządzeń przez `calibrate`. Dodać plan z proponowanymi wagami i sąsiednie warianty. | Porównanie podziału równego i proporcjonalnego z najlepszym pojedynczym węzłem w tych samych warunkach MPI. |
| 4 | Powtórzyć dla GPU na każdym węźle osobno, obu GPU, lokalnego CPU z GPU i wszystkich urządzeń. | Zakresy wielkości obrazu i liczby próbek, przy których dodatkowy węzeł pomaga lub przeszkadza. |
| 5 | Uruchomić liczniki na wszystkich węzłach. Wyznaczyć energię partii i energię na obraz. | Front Pareto czasu i energii przy ustalonym progu błędu. Oddzielny bilans dla całego strojenia przy użyciu miernika zewnętrznego. |
| 6 | Zmienić liczbę próbek i odbić, przeprowadzić serię `study` dla wielu ziaren i różnych scen źródłowych. | Koszt selekcji, odsetek spełnienia progu, strata względem pełnej siatki, pokrycie frontu, przypadki ujemnego transferu. |

### Jak oddzielić koszt komunikacji od obliczeń

Przy stałej rozdzielczości zwiększaj liczbę próbek na piksel. Zmieni się koszt obliczeń, a liczba bajtów wynikowego RGB pozostanie stała przy tym samym podziale wierszy. W osobnej serii zwiększaj rozdzielczość przy stałych parametrach algorytmu. Między seriami kontroluj liczbę urządzeń, plan przydziału wierszy, temperatury, przypisanie rdzeni i obciążenie sieci. Wykresy czasu zbierania i udziału tego czasu w całej próbie pokażą, kiedy koordynator zaczyna ograniczać skalowanie.

Wyznacz czas odniesienia jako minimum z median dla osobnych węzłów przy identycznej jakości. Przyspieszenie to iloraz czasu odniesienia i czasu wspólnego wykonania. Dla sprzętu heterogenicznego podaj także stosunek zaobserwowanej przepustowości do sumy przepustowości urządzeń mierzonych osobno. Wynik opisz razem z informacją, które warianty uwzględniają transfer obrazu do rangi 0. Bez tego porównanie może faworyzować sprzęt lokalny.

### Co wymaga opracowania po pomiarach bazowych

1. **Adaptacyjny rozdział pracy.** Obecna implementacja rozdziela wiersze według stałych wag. Porównaj ją z kolejką kafli obsługiwaną przez wolne urządzenia. Dobieraj rozmiar kafla do kosztu komunikacji i zróżnicowania sceny. Pilnuj globalnych współrzędnych pikseli i próbek.
2. **Bezpieczny transfer ustawień.** Wykorzystaj krótką próbę kontrolną na scenie docelowej do oceny, czy ranking ze sceny źródłowej pozostaje użyteczny. Porównaj transfer, próbę częściową oraz ich połączenie przy jednakowym budżecie strojenia. Zostaw oddzielne sceny i ziarna na ocenę końcową.
3. **Jakość bez pełnego wzorca w trakcie strojenia.** Obecna wersja tworzy wzorzec na CPU rangi 0. Zmierz jego koszt. Dla jednorazowego zadania może pochłonąć całą oszczędność. Zbadaj ocenę niepewności na wybranych fragmentach obrazu, zachowując dokładny wzorzec do niezależnego audytu.
4. **Strategie mocy.** Profile sprzętowe są obecnie etykietami. Po ustabilizowaniu pomiarów dodaj kontrolowane zmiany limitów oraz odtwarzanie ustawień. Dla race-to-idle i pace-to-idle porównuj energię aż do wspólnego terminu, wliczając okres bezczynności szybszych węzłów.
5. **Większe sceny i inne zadania.** Najpierw przygotuj scenę z silnie nierównomiernym kosztem promieni. Zmierz osobno odczyt OBJ, przesłanie geometrii oraz budowę BVH. Jako drugi typ zadania przygotuj np. wyznaczanie widoczności dla niezależnych komórek przestrzeni przez `hiphpclib.map_tasks`. Porównaj koszty przesyłania wyników dla obu algorytmów. Osobno zaplanuj porównanie z CUDAMPILIB na zgodnym sprzęcie NVIDIA.

## Co pokazać promotorowi

Przygotuj wykres czasu względem liczby próbek dla jednego i dwóch węzłów, wykres energii względem czasu dla konfiguracji spełniających próg jakości oraz jeden przykład, w którym transfer ustawień zawiódł. Na tym etapie warto ustalić dostęp do serwerów, liczników i właściwej wersji CUDAMPILIB. Materiał z jednego hosta sprawdza poprawność środowiska. Wnioski o skalowaniu sieciowym wymagają pomiarów na kilku fizycznych hostach.
