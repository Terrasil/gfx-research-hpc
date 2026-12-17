# Dane pilotażowe i interpretacja

Wyniki uzyskano na CPU AMD EPYC 9V74 pod Linuksem na jednym hoście, bez liczników energii. Procesy MPI działały lokalnie. Podglądy 384 × 216 w [katalogu](benchmarks/catalog.json) są oddzielnymi renderami. Nie służyły jako referencje w badaniu błędu. [Autorzy i warunki użycia](../docs/katalog.md) dotyczą również obrazów i adaptacji geometrii.

## Wpływ kamery na błąd

Stała konfiguracja `c004` z profilu kontrolnego dla path tracingu to 2 próbki na piksel, głębokość 3 i 4 wątki CPU. Poniżej RMSE liniowego RGB dla obrazów 48 × 27. W kolumnie „5 wierszy” użyto fragmentów referencji do selekcji. W kolumnie „27 wierszy” zachowano ziarno i referencję, zmieniając zakres na cały obraz. Audyt porównuje nową realizację obrazu ze średnią dwóch niezależnych wzorców. Identyfikatory 514 i 515 oznaczają bloki losowań, a nie ziarna wszystkich obrazów w bloku.

| Kadr | 5 wierszy, 514 | 27 wierszy, 514 | Audyt 514 | Audyt 515 |
| --- | ---: | ---: | ---: | ---: |
| Intel New Sponza | 0,148 | 0,321 | 1,445 | 1,104 |
| Amazon Bistro Interior | 0,140 | 0,156 | 0,170 | 0,174 |
| NVIDIA Emerald Square | 0,176 | 0,169 | 0,172 | 0,170 |
| Amazon Bistro Exterior | 0,147 | 0,153 | 0,150 | 0,147 |
| Subway R46 Platform | 0,207 | 0,218 | 0,287 | 0,337 |
| Subway R46 Train | 0,134 | 0,136 | 0,128 | 0,129 |

Przy przykładowym progu 0,20 ten sam plan w obu audytach przeszedł w wagonie i nie przeszedł na peronie. To przykład ryzyka przenoszenia ustawień między kamerami. Nie oznacza, że każda konfiguracja przeniesiona z wagonu zawiedzie. W pierwszym bloku plan `c002` przeniesiony bez kontroli z wagonu na peron dał RMSE 0,192.

W Sponzie pięć wierszy kwalifikowało `c004` w obu blokach. Pełne obrazy z tymi samymi ziarnami przekraczały próg jeszcze przed niezależnym audytem. W [audycie pierwszego bloku](pilot/514/path/sponza-intel/audit.json) najgorszy kafel 9 × 9 dla `c004` miał RMSE 5,281, a oszacowanie szumu całego wzorca wyniosło 0,155. Żadna z ośmiu konfiguracji siatki path tracingu w tej scenie nie przeszła audytu w żadnym bloku. Przed oceną metody trzeba zwiększyć jakość wzorców i sprawdzić wrażliwość prób na rozmieszczenie jasnych pikseli.

## Jak odtworzyć wybór

```bash
python -m experiments.replay examples/pilot --budget-ms 2000 --max-rmse 0.20 --fixed c004 --draws 10 --out results/decisions
python -m experiments.overview results/decisions --out results/decisions/overview.csv
```

[Plan zbiorczy](pilot/design.json) obejmuje sześć kadrów, path tracing i AO oraz dwa bloki po pięć rozłącznych strumieni losowych. W bloku 514 wykonano osobno [cztery pierwsze kadry](pilot/design-initial.json) i [dwa kadry R46](pilot/design-r46.json). W [bloku 515](pilot/design-repeat.json) wylosowano kolejność dla całego zestawu. Użyto [pierwszego profilu](../configs/research/smoke.toml) i [drugiego profilu](../configs/research/smoke-515.toml), zmieniając tylko ziarna. Polecenie z `--seeds 514 515` odtwarza strumienie dla jednego wspólnego przebiegu, kolejność pierwszego bloku będzie inna.

Łącznie zebrano 1260 wpisów w plikach `trials.csv` dla 24 siatek. Siatki obejmują 8 konfiguracji path tracingu i 4 konfiguracje AO na widok i blok. Referencje mają 32 próbki na piksel. Przy path tracingu głębokość wzorca wynosi 6, a kontroli głębokości 12. Próby na pięciu wierszach powtarzano dwukrotnie, pełne trzykrotnie. Powtórzenia z tym samym ziarnem służą do oceny czasu.

[Odtworzone decyzje](decisions/decisions.csv) wykorzystują kolejności kandydatów z dziesięciu losowań i wspólny materiał pomiarowy. Z 1848 decyzji nie wolno wyprowadzać liczby niezależnych obserwacji. [Zestawienie](decisions/overview.csv) rozdziela 176 grup według algorytmu, widoku docelowego, bloku, sposobu transferu i strategii. Zobacz też [reguły i limity](decisions/protocol.json) oraz [fronty z audytu](decisions/fronts.json). Brak danych energetycznych oznaczono przez `null` lub pustą komórkę.

| Strategia | Przeszła audyt | Przekroczyła próg | Brak wyboru |
| --- | ---: | ---: | ---: |
| Stała `c004` | 20 | 4 | 0 |
| Losowanie pełnych ocen | 117 | 0 | 123 |
| Próby na pięciu wierszach | 213 | 20 | 7 |
| Transfer bez kontroli | 92 | 18 | 10 |
| Transfer z kontrolą | 1065 | 100 | 35 |
| Pełna siatka bez limitu | 22 | 0 | 2 |

Różne strategie mają różne mianowniki. Warianty transferu wykorzystują po pięć możliwych źródeł na cel. Deterministyczne reguły wykonano raz na przypadek. Budżet 2000 ms ogranicza zmierzone partie i wzorzec do wyboru. Na części widoków nie wystarczał nawet na pełną referencję. To wynik demonstracyjny zależny od wybranego budżetu, progów, rozmiaru siatki i tej maszyny. [Protokół](../docs/plan.md) rozróżnia koszty partii, historię i rzeczywiste wykonanie.

## Jednorazowe wykonanie Bistro Interior

| Strategia | ID | Do zapisu wyniku | RMSE audytu |
| --- | --- | ---: | ---: |
| [Stała](live/fixed/window.json) | c008 | 1,584 s | 0,095 |
| [Częściowa](live/pilot/window.json) | c004 | 2,400 s | 0,170 |
| [Pełna siatka](live/grid/window.json) | c004 | 10,647 s | 0,170 |
| [Osobna próba MPI](live/mpi-fixed/window.json) | c003 | 1,195 s | 0,208 |

To pojedyncze okna wykonania. Punkt stały `c008` w tym doświadczeniu ma inne parametry niż `c004` w odtwarzaniu budżetu. Identyfikatory są lokalne dla profilu. Wariant MPI przekroczył próg 0,20. W każdym podkatalogu `live` jest zapis obrazu oraz audyt wykonany po jego uzyskaniu. Sam status `rendered` nie wystarcza do uznania obrazu za dopuszczalny.

## MPI i skalowanie

W `validation` zapisano 12 raportów. W każdym z czterech planów CPU obraz i wybrane wiersze odpowiadały bitowo referencji. Daje to 48 porównań całych obrazów i 48 porównań fragmentów. Przykładowe raporty dotyczą [peronu](validation/subway-platform-path.json) i [wnętrza](validation/subway-train-path.json).

W [skalowaniu silnym](scaling/strong.json) Bistro Interior zwiększenie liczby lokalnych rang z jednej do dwóch zmieniło medianę z 313,24 do 179,95 ms. Przyspieszenie wyniosło 1,74 przy tej samej pracy. [Skalowanie słabe](scaling/weak.json) dotyczy wzrostu liczby próbek. Są to próby na jednej maszynie. Na podstawie tych pomiarów nie można prognozować przepustowości sieci klastra.

W oddzielnym teście MPI 96 × 54 przy stałej liczbie pełnych ocen kandydatów porównano [pełną siatkę](bistro/grid/report.html), [selekcję częściową](bistro/pilot/report.html) i [losowanie](bistro/random/report.html). Warianty skrócone ponoszą tu koszt pełnej referencji. [Próba sekwencyjna erozji](terrain-local.json) i [próba MPI](terrain-mpi.json) ilustrują drugi rodzaj komunikacji.
