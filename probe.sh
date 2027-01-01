python3 - <<'P'
import sys,json,re;sys.path.insert(0,'scripts');import build as b,find_sources as f
from concurrent.futures import ThreadPoolExecutor as T
c=json.load(open('sources.json'));src=[(g,s) for g in c for s in c[g]]+[('found',s) for s in json.load(open('found.json'))['sources']]
def one(x):
    g,s=x
    try: items=(b.parse_sitemap if s.get('sitemap') else b.parse_feed)(b.fetch(s),s)
    except Exception as e: return g,s['name'],'FEED '+str(e)[:60],'',''
    if s.get('per_item_source'): return g,s['name'],'agregador','',''
    step=max(1,len(items[:45])//15); r=[];w=[];ex=''
    for i in items[:45:step][:15]:
        try:p=f.text_of(i['link'],3_000_000)
        except Exception as e:r.append('E');ex=ex or str(e)[:40];continue
        paid=bool(f.PAID.search(p))
        t=re.sub(r"<(script|style)\b.*?</\1>"," ",p,flags=re.S|re.I)
        n=len(" ".join(re.sub(r"<[^>]+>"," ",q) for q in re.findall(r"<p\b[^>]*>(.*?)</p>",t,re.S|re.I)).split());w.append(n)
        soft=bool(re.search(r'suscr[ií]bete para (seguir|leer)|contenido exclusivo para suscriptores|solo para suscriptores|para seguir leyendo|nom[eé]s per a subscriptors|metered|paywall',p,re.I))
        r.append('P' if paid else 's' if soft else '.')
        if paid and not ex: ex=i['link'][:110]
    w.sort();return g,s['name'],''.join(r),w[len(w)//2] if w else 0,ex
with T(16) as p:
    for r in p.map(one,src):print('S|','|'.join(map(str,r)),flush=True)
P
g(){ curl -sL -m 20 -A "DailyNewsPanel/1.0" -o /tmp/o -w "%{http_code} %{content_type} %{size_download} %{url_effective}\n" "$1"; }
for h in www.elperiodico.com www.publico.es efe.com www.vozpopuli.com www.eltotmataro.cat eltotmataro.cat www.totmataro.cat; do echo "R| == $h $(g https://$h/robots.txt)"; grep -iE "sitemap|DailyNews" /tmp/o | head -25 | sed 's/^/R| /'; awk 'tolower($0)~/^user-agent: *\*/{p=1;print;next} tolower($0)~/^user-agent/{p=0} p' /tmp/o | head -25 | sed 's/^/R|    /'
 for p in sitemap-news.xml news-sitemap.xml sitemap_news.xml sitemap-google-news.xml sitemaps/news.xml sitemap/news.xml sitemap.xml sitemap_index.xml feed/ rss rss.xml; do echo "R| $p $(g https://$h/$p) noticias=$(grep -oE '<news:title|<item' /tmp/o | wc -l)"; done; echo "R| portada $(g https://$h/)"; grep -oiE '<link[^>]+(rss|atom)[^>]*>' /tmp/o | head -3 | sed 's/^/R| /'; done
