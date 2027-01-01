g(){ echo "=== $1"; curl -sL -m 20 -A "DailyNewsPanel/1.0" -o /tmp/o -w "%{http_code} %{content_type} %{size_download} %{url_effective}\n" "$1"; }
g https://www.rtve.es/sitemaps/sitemaps-news.xml; date -u; head -c 3500 /tmp/o; echo
python3 - <<'P'
import re
h=open('/tmp/o',encoding='utf8',errors='replace').read()
print('locs',len(re.findall('<loc>',h)))
for l,d,t in zip(re.findall(r'<loc>([^<]*)',h),re.findall(r'<news:publication_date>([^<]*)',h),re.findall(r'<news:title>([^<]*)',h)):print(d,l[:110],'|',t[:90])
u=[x for x in re.findall(r'<loc>([^<]*)',h)]
open('/tmp/u','w').write(next((x for x in u if '/noticias/' in x),u[0] if u else ''))
P
g "$(cat /tmp/u)"; grep -oiE '<meta[^>]+(og:|description|robots|article:|tdm)[^>]*>' /tmp/o | head -30
g https://www.rtve.es/noticias/; python3 - <<'P'
import re;h=open('/tmp/o',encoding='utf8',errors='replace').read();print(len(set(re.findall(r'/noticias/20\d{6}/[^"]+shtml',h))));i=h.find('<article');print(h[i:i+1800])
P
g https://www.rtve.es/comunes/aviso-legal/ ; g https://www.rtve.es/rtve/20110204/aviso-legal/400899.shtml; python3 - <<'P'
import re;h=open('/tmp/o',encoding='utf8',errors='replace').read();t=re.sub(r'\s+',' ',re.sub('<[^>]+>',' ',h))
for m in re.finditer(r'(?i)enlace|hiperv|RSS|sindicaci|robot|automati|miner[ií]a|scrap',t):print('..',t[max(0,m.start()-150):m.start()+250])
P
