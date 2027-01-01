python3 - <<'P'
import sys,json,re;sys.path.insert(0,'scripts');import build as b,find_sources as f
from concurrent.futures import ThreadPoolExecutor as T
c=json.load(open('sources.json'));src=[s for g in c for s in c[g]]+json.load(open('found.json'))['sources']
want=['El Mundo','ABC','La Vanguardia','elDiario.es','El Confidencial','El Español','infoLibre','Libertad Digital','Ara','El Punt Avui','VilaWeb','Metrópoli Abierta','Mundo Deportivo','La Voz de Galicia','Diario de Sevilla','Elplural.com','El País','Telemadrid','La Vanguardia Maresme']
seen=set();sel=[s for s in src if s['name'] in want and not(s['name'] in seen or seen.add(s['name']))]
def one(s):
    o=[]
    for i in b.parse_feed(b.fetch(s),s)[:24:4]:
        try:p=f.text_of(i['link'],3_000_000)
        except Exception as e:o.append('ERR '+str(e)[:40]);continue
        free=re.findall(r'isAccessibleForFree\W{0,6}(\w+)',p)
        m=f.PAID.search(p);ctx=re.sub(r'\s+',' ',p[max(0,m.start()-70):m.end()+90]) if m else ''
        k=sorted({re.sub(r'\s+',' ',x) for x in re.findall(r'(?i)["\'\s][\w-]*(?:paywall|premium|metered|isPaid|signwall|regwall|subscriber|exclusiv[oe])[\w-]*["\']?\s*[:=]?\s*["\']?\w{0,14}',p)})[:9]
        o.append(f"{i['link'][-60:]} free={free[:5]} || {ctx} || {k}")
    return s['name'],o
with T(12) as p:
    for n,o in p.map(one,sel):
        print('S| ##',n)
        for x in o:print('S|',x[:900])
P
g(){ curl -sL -m 20 -A "DailyNewsPanel/1.0" -o /tmp/o -w "%{http_code} %{size_download} %{url_effective}\n" "$1"; }
for u in https://www.publico.es/sitemap-google-news.xml https://efe.com/news-sitemap.xml https://www.vozpopuli.com/sitemaps/google-news.xml https://www.vozpopuli.com/portada.xml;do echo "R| $(g $u)"; tr '\n' ' ' </tmp/o | head -c 1500 | sed 's/^/R| /';echo;grep -oE '<loc>[^<]+|<news:publication_date>[^<]+' /tmp/o | sed -n '1,40p' | sed 's/^/R| /';done
