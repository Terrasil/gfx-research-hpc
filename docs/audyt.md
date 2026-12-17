# Niezależna kontrola jakości obrazów

Po zakończeniu strojenia ponownie wykonaj wybraną konfigurację, używając odłożonego ziarna. Porównaj pełny obraz z dwiema niezależnymi referencjami A i B przy tej samej kamerze, geometrii, materiałach, oświetleniu, algorytmie i rozdzielczości. W path tracingu przygotuj dodatkowo obraz D z większą głębokością ścieżki. Te cztery obrazy nie powinny mieć wpływu na wybór konfiguracji w badanej próbie.

Program [audit.py](../tools/audit.py) czyta liniowe RGB float32 w porządku little-endian. Każdy piksel zajmuje 12 bajtów. W pliku nie ma nagłówka. Audyt sprawdza długość plików, skończoność wszystkich wartości i zgodność skrótów z pozostałymi wejściami. Identyczna zawartość w dwóch rolach przerywa analizę, również gdy pliki mają inne nazwy. Sprawdź wtedy pochodzenie danych. Nawet przy prawidłowych parametrach jednolita scena może dać dwa identyczne obrazy. Sam skrót nie dowodzi niezależności próbek. Plik binarny nie wykrywa zamiany szerokości z wysokością. Zachowaj osobno konfigurację każdego przebiegu, polecenia, ziarna, skrót sceny i identyfikatory wersji kodu.

## Przykład

Poniższa procedura ilustruje mechanizm na Bistro Interior. Przygotuj scenę zgodnie z [katalogiem](katalog.md) i zbuduj program CPU. Użyj świeżego katalogu na każdy eksperyment. Te parametry są przykładowe, a wymaganą liczbę próbek i głębokość określ w pilotażu przed badaniem końcowym.

```bash
python run.py render scenes/benchmarks/bistro-interior.toml --width 96 --height 54 --samples 8 --depth 3 --seed 7101 --out results/audit/candidate.rgb32f
python run.py render scenes/benchmarks/bistro-interior.toml --width 96 --height 54 --samples 64 --depth 8 --seed 8201 --out results/audit/a.rgb32f
python run.py render scenes/benchmarks/bistro-interior.toml --width 96 --height 54 --samples 64 --depth 8 --seed 8202 --out results/audit/b.rgb32f
python run.py render scenes/benchmarks/bistro-interior.toml --width 96 --height 54 --samples 64 --depth 16 --seed 8201 --out results/audit/deep.rgb32f
python -m tools.audit results/audit/candidate.rgb32f results/audit/a.rgb32f results/audit/b.rgb32f --deep results/audit/deep.rgb32f --width 96 --height 54 --tile 16 --out results/audit/metrics.json
```

Dla AO ustaw głębokość 1 i pomiń D oraz argument `--deep`. Jeżeli kandydatem jest plan wielourządzeniowy, zachowaj jego faktyczny podział pracy. Możesz wykonać osobny przebieg z tym planem, nowym ziarnem i `save_linear = true`, a jako pierwszy argument podać pełny plik z katalogu `images`. Nie zastępuj tego wyniku obrazem referencyjnym ani renderem na innym urządzeniu. Bez `--out` program wypisuje JSON w konsoli.

## Odczyt wyniku

| Pole | Sposób obliczenia i interpretacja |
| --- | --- |
| `rmse` | Pierwiastek średniego błędu kwadratowego kandydata względem (A + B) / 2, po wszystkich 3 · szerokość · wysokość wartościach liniowego RGB, bez obcinania jasności. |
| `reference_pair_rmse` | RMSE(A, B). Pokazuje rozbieżność powtórzeń wzorca przy tej samej głębokości. |
| `reference_noise_rmse` | RMSE(A, B) / 2. Oszacowanie skali szumu średniej dwóch referencji. Dla niezależnych A i B o tej samej wartości oczekiwanej wariancja ich średniej wynosi jedną czwartą wariancji różnicy. To uzasadnia dzielnik 2 po pierwiastkowaniu. |
| `depth_shift_rmse` | RMSE(A, D), opcjonalnie. A i D mają to samo ziarno i liczbę próbek. Podwojenie głębokości przy tych samych strumieniach losowych pozwala sprawdzić wrażliwość wyniku na ucięcie ścieżek. |
| `worst_tile` | Największy RMSE względem średniej referencji w rozłącznych kaflach. Współrzędne liczone są od zera od lewego górnego rogu. Na brzegu liczy się rzeczywisty rozmiar kafla. Remis wygrywa pierwszy kafel w kolejności wierszy. |
| `sha256` | Skróty pełnych buforów wejściowych przypisane do ról w badaniu. |

Z góry ustal dopuszczalny błąd globalny i lokalny, rozmiar kafla oraz budżet błędu wzorca. Małe kafle brzegowe mogą wykazywać większy rozrzut. Do porównań stosuj tę samą siatkę, najlepiej o wymiarach dzielących obraz. Jeżeli szum referencji lub zmiana po zwiększeniu głębokości są porównywalne z progiem jakości, wynik jest niejednoznaczny. Zwiększ odpowiednio liczbę próbek albo głębokość i powtórz ocenę według ustalonego wcześniej protokołu. Nie odejmuj oszacowania szumu od RMSE wprost.

Dwa wzorce nie wystarczą do wyznaczenia przedziału ufności. Mała różnica A i D również nie wyklucza wspólnego błędu implementacji. Powtórz audyt dla kolejnych niezależnych ziaren i widoków. Koszt wzorców wykorzystanych podczas strojenia dolicz do strojenia. Koszt końcowego audytu raportuj osobno. Metryki dotyczą radiancji, bez interpretacji błędu percepcyjnego.
