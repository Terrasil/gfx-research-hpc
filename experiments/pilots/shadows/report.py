"""Generate an offline, interactive comparison of recorded visibility estimates."""

import csv
import json
import sys
from pathlib import Path


def load(folder):
    data = {}
    maps = {}
    for batch in (16, 64, 4096):
        path = folder / f"batch{batch}"
        data[batch] = {"panel": {}, "bars": {}}
        with (path / "summary.csv").open() as f:
            for row in csv.DictReader(f):
                data[batch][row["scene"]][row["method"]] = [
                    float(row[k])
                    for k in (
                        "pooled_rmse",
                        "ms_median",
                        "mean_bytes",
                        "mean_requests",
                        "mean_bias",
                        "pooled_rmse_lo95",
                        "pooled_rmse_hi95",
                        "seeds",
                    )
                ]
        if batch == 64:
            for scene in data[batch]:
                maps[scene] = {}
                for method in ["reference", *data[batch][scene]]:
                    if method in ("local64", "bounds64", "localBounds64", "bounds36"):
                        continue
                    with (path / f"{scene}_{method}.csv").open() as f:
                        maps[scene][method] = [
                            round(float(x), 8) for r in csv.reader(f) for x in r
                        ]
                    assert len(maps[scene][method]) == 96 * 64
    return json.dumps([data, maps], separators=(",", ":"), allow_nan=False)


PAGE = """<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Widoczność światła | Wyniki testu MPI</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f4;color:#142e36;font:16px/1.48 system-ui,sans-serif}
main{width:min(1120px,94%);margin:32px auto 52px}
header{border-top:4px solid #12685d;padding:22px 0 2px}
.kicker{font-size:12px;letter-spacing:1.55px;font-weight:700;color:#116558;text-transform:uppercase}
h1{font-size:clamp(29px,4.7vw,52px);letter-spacing:-.043em;line-height:1.09;margin:12px 0}
h2{font-size:23px;margin:26px 0 10px;letter-spacing:-.025em}
p{margin:8px 0 16px;max-width:90ch;color:#425962}
.controls{display:flex;align-items:end;gap:12px 18px;flex-wrap:wrap;margin:15px 0 12px}
label,figcaption,th{font-size:13px;font-weight:650}label{flex:1;min-width:210px}
select{font:inherit;font-weight:500;font-size:15px;display:block;width:100%;margin-top:5px;border:1px solid #aebeba;background:white;color:#16363d;border-radius:6px;padding:10px 8px}
.note{padding:10px 13px;border-left:3px solid #1b7a69;background:#e6f2ec;color:#193e37;margin:15px 0 20px;font-size:15px}
.row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}figure{margin:0}
canvas{display:block;width:100%;height:auto;image-rendering:pixelated;background:#13252f;border-radius:4px}
figcaption{margin-bottom:6px}
small,.small{font-size:13px;color:#4f6269}
.legend{margin-top:9px;display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.key{display:inline-block;width:94px;height:10px;border-radius:2px;background:linear-gradient(to right,#0e202e,#c05242,#ffdf71)}
.scroller{overflow-x:auto;border:1px solid #d5dfdc;border-radius:7px;background:white}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:14px}
th,td{text-align:right;padding:8px 12px;border-bottom:1px solid #e6ebe9}
th:first-child,td:first-child{text-align:left}
th{background:#e8edeb;color:#32484e}
tr.sel{background:#e0f3ea;font-weight:650}tr:last-child td{border-bottom:0}
.bar{background:linear-gradient(to right,#a7dcd1 var(--width),transparent var(--width));display:inline-block;width:95px;margin:0 12px 0 0;height:8px;vertical-align:middle;border-radius:1px}
tr.sel .bar{background:linear-gradient(to right,#137762 var(--width),transparent var(--width))}
details{border-top:1px solid #c5d5cf;margin:22px 0 0;padding-top:13px}summary{font-weight:600;cursor:pointer}
@media(max-width:720px){.row{grid-template-columns:1fr 1fr;gap:12px}.row figure:first-child{grid-column:1/-1;width:70%;margin:auto}main{margin-top:15px}th,td{padding:7px}label{min-width:175px}.bar{width:50px}figcaption{font-size:12px}body{font-size:15px}}
</style></head>
<body><main>
<header><div class="kicker">Renderowanie Monte Carlo &nbsp; / &nbsp; Pilotaż MPI</div>
<h1>Ile zapytań o cień można pominąć?</h1>
<p>Pomiar widocznej części kwadratowego źródła światła. Dwa procesy MPI na jednym komputerze, obliczenia na CPU, obraz 96 × 64 piksele. Każdy wariant ma <span id="seeds"></span> powtórzeń.</p></header>
<div class="controls">
<label>Geometria przesłony<select id="scene"><option value="bars">Otwory z cienkimi prętami</option><option value="panel">Otwory bez prętów</option></select></label>
<label>Limit zapytań w komunikacie<select id="batch"><option>16</option><option selected>64</option><option>4096</option></select></label>
<label>Metoda do porównania<select id="method"></select></label>
</div>
<div class="note" id="note" aria-live="polite"></div>
<div class="row"><figure><figcaption>Widoczność referencyjna</figcaption><canvas width="96" height="64" id="ref"></canvas></figure>
<figure><figcaption id="selected"></figcaption><canvas width="96" height="64" id="value"></canvas></figure>
<figure><figcaption>Błąd bezwzględny</figcaption><canvas width="96" height="64" id="error"></canvas></figure></div>
<div class="legend small"><b>Błąd</b> 0 <span class="key"></span> ≥ 0,10 &nbsp; <span>Mapy pokazują pierwsze powtórzenie. Biały piksel oznacza pełną widoczność.</span></div>
<h2>Porównanie metod</h2>
<p class="small">Niższy RMSE oznacza mniejszy błąd względem referencji. Długość paska odpowiada wartości RMSE w skali od 0 do 0,10. Czas to mediana, liczba zapytań i ilość danych to średnie na obraz.</p>
<div class="scroller"><table><thead><tr><th>Metoda</th><th>RMSE</th><th>95% przedział dla RMSE</th><th>Czas [ms]</th><th>Zapytania</th><th>Dane [KiB]</th></tr></thead><tbody id="results"></tbody></table></div>
<details open><summary>Jak odczytać wyniki</summary>
<p>Warianty z granicami korzystają z dodatkowej gwarancji geometrycznej. Każdy otwór mieści się w kole o promieniu 0,35. Jeśli w środku nie ma pręta, całe koło o promieniu 0,25 przepuszcza światło. Zdalnie sprawdzane są tylko te próbki, dla których granice nie rozstrzygają widoczności. Program weryfikuje identyczność pikseli z pełnym wariantem o tej samej liczbie próbek.</p>
<p>Uproszczone pole odległości (SDF) opisuje otwory kołami o promieniu 0,30 i pomija pręty. Kalibracja wykorzystuje 4096 dodatkowych zapytań na obraz, wliczonych do czasu i ilości danych. Pozwala częściej sprawdzać próbki na tych odległościach, przy których prognoza zawodzi. Warianty losowe stosują korektę odwrotnie proporcjonalną do prawdopodobieństwa sprawdzenia.</p>
<p>Referencja wynika z pola przecięcia wielokąta z rzutem źródła. RMSE obejmuje wszystkie piksele i powtórzenia. Przedziały obliczono metodą bootstrap na poziomie powtórzeń. Tylko podgląd widoczności przycina wartości do zakresu od 0 do 1. Wielkość paczki wpływa na czas wykonania. Te same losowania dają zgodne mapy dla każdego rozmiaru paczki z dokładnością zaokrągleń.</p>
<p>Jedno zapytanie i odpowiedź zajmują łącznie 9 bajtów danych użytkowych. Pomiary nie obejmują nagłówków protokołu, przygotowania sceny, energii, GPU ani sieci między węzłami. To test jednego etapu renderowania dla dwóch syntetycznych scen.</p>
</details>
</main><script>
const [data,maps]=__MEASUREMENTS__;
const names={full16:'16 próbek, pełne MPI',full36:'36 próbek, pełne MPI',full49:'49 próbek, pełne MPI',full64:'64 próbki, pełne MPI',bounds36:'36 próbek, granice',bounds64:'64 próbki, granice',uniform:'SDF, stałe 25%',edge:'SDF, priorytet krawędzi',pilot:'SDF z kalibracją',proxy:'Samo SDF',local64:'64 próbki lokalnie',localBounds64:'64 próbki lokalnie, granice'};
const $=id=>document.getElementById(id);
for(const [k,v] of Object.entries(names)) $('method').add(new Option(v,k));
$('method').value='bounds64';
function fmt(n,p=0){return n.toLocaleString('pl-PL',{minimumFractionDigits:p,maximumFractionDigits:p})}
function draw(id,a,err=false){
 const ctx=$(id).getContext('2d'),im=ctx.createImageData(96,64);
 const palette=err?[[14,32,46],[192,82,66],[255,223,113]]:[[14,28,37],[128,142,147],[255,255,255]];
 for(let i=0;i<a.length;i++){
  const t=Math.max(0,Math.min(1,a[i]*(err?10:1)))*2, k=t<1?0:1;
  for(let j=0;j<3;j++)im.data[4*i+j]=palette[k][j]+(t-k)*(palette[k+1][j]-palette[k][j]);
  im.data[4*i+3]=255;
 }
 ctx.putImageData(im,0,0);
}
function refresh(){
 const s=$('scene').value,b=$('batch').value,m=$('method').value,all=data[b][s],v=all[m];
 const baseline=(m==='bounds36'?'full36':m==='full16'||m==='full36'||m==='full49'?m:'full64');
 const ref=all[baseline],a=maps[s][({local64:'full64',bounds64:'full64',localBounds64:'full64',bounds36:'full36'})[m]||m],truth=maps[s].reference;
 $('seeds').textContent=v[7];
 $('selected').textContent=names[m];
 $('note').textContent=names[m]+' • '+fmt(v[1],2)+' ms • RMSE '+fmt(v[0],5)+'. '+(m===baseline?'Każda próbka trafia do drugiego procesu.':m.startsWith('local')?'Wszystkie testy widoczności są wykonywane lokalnie.':m==='proxy'?'Pomijanie weryfikacji może wprowadzić systematyczny błąd.':'Względem pełnego MPI przy '+refLabel(baseline)+' próbkach ilość danych spada o '+fmt((1-v[2]/ref[2])*100,1)+'%. '+(m.startsWith('bounds')?'Wynik jest identyczny z pełnym MPI. Mapa błędu pokazuje odchylenie od referencji analitycznej.':''));
 draw('ref',truth);draw('value',a);draw('error',a.map((x,i)=>Math.abs(x-truth[i])),true);
 $('results').innerHTML=Object.keys(names).map(k=>{
  const [r,t,bytes,q,_,lo,hi]=all[k];
  return '<tr class="'+(k===m?'sel':'')+'"><td>'+names[k]+'</td><td><span class="bar" style="--width:'+Math.min(100,r*1000)+'%"></span>'+fmt(r,5)+'</td><td>'+fmt(lo,5)+' do '+fmt(hi,5)+'</td><td>'+fmt(t,2)+'</td><td>'+fmt(q)+'</td><td>'+fmt(bytes/1024,1)+'</td></tr>';
 }).join('');
}
function refLabel(k){return k.slice(4)}
document.querySelectorAll('select').forEach(el=>el.addEventListener('change',refresh));refresh();
</script></body></html>"""

if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    output = Path(sys.argv[2] if len(sys.argv) > 2 else "ShadowPilot.html")
    output.write_text(PAGE.replace("__MEASUREMENTS__", load(folder)), encoding="utf-8")
