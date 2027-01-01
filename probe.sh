g(){ echo "=== $1"; curl -sL -m 20 -A "DailyNewsPanel/1.0" -o /tmp/o -w "%{http_code} %{content_type} %{size_download} %{url_effective}\n" "$1"; }
g https://www.rtve.es/robots.txt; cat /tmp/o
g https://api.rtve.es/robots.txt; head -c 800 /tmp/o; echo
g https://api2.rtve.es/robots.txt; head -c 800 /tmp/o; echo
for u in https://api.rtve.es/api/noticias.json?size=5 https://www.rtve.es/api/noticias.json?size=5 https://api2.rtve.es/api/noticias.json?size=5 https://api2.rtve.es/rss/temas_noticias.xml https://www.rtve.es/rss/temas_noticias.xml https://www.rtve.es/rss/ https://www.rtve.es/api/tematicas/827.json https://www.rtve.es/noticias/sitemap-news.xml https://www.rtve.es/sitemap-news.xml; do g "$u"; head -c 2500 /tmp/o; echo; done
g https://www.rtve.es/noticias/; grep -oiE '<link[^>]+(rss|atom|json)[^>]*>' /tmp/o | head; grep -oE 'https://www.rtve.es/noticias/20[0-9]{6}/[^" ]+' /tmp/o | sort -u | head -40
python3 - <<'P'
import re;h=open('/tmp/o',encoding='utf8',errors='replace').read();i=h.find('<article');print(h[i-300:i+3500])
P
