python - <<'P'
import sys,re;sys.path.insert(0,'scripts');import build as b
x=b.parse_sitemap(b.download("https://www.rtve.es/sitemaps/sitemaps-news.xml",9**9),{"name":"R","path":"/noticias/"})[:8]
for i in x:
    n=re.search(r'/(\d+)\.shtml',i['link'])[1]
    for u in(f"https://img.rtve.es/n/{n}?w=1600",f"https://img.rtve.es/n/{n}?w=1200",f"https://img.rtve.es/n/{n}"):
        try:r=b.download(u,2*10**7);print('*',b.image_width(r),len(r)//1024,'KB',u,r[:4])
        except Exception as e:print('*',e,u)
P
