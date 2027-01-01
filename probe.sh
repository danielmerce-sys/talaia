time python scripts/build.py; ls -la articles.json; time python scripts/build.py
python - <<'P'
import json,re,sys;sys.path.insert(0,'scripts');import build as b,find_sources as f
from collections import defaultdict,Counter
a=json.load(open('articles.json'));c=defaultdict(Counter)
for u,v in a.items():c[u.split('/')[2]][v['free']]+=1
for k,v in c.items():print('S|',k,dict(v))
d=json.load(open('docs/data.json'));n=Counter();o=Counter()
for g in('sections','reserve'):
  for x in d[g].values():
    for s in x:n[s['source']]+=1;o.update(v['source'] for v in s['others'])
for k in set(n)|set(o):print('S| uso',k,n[k],o[k])
for u,v in list(a.items()):
    if any(k in u for k in('publico.es','efe.com','vozpopuli')) and v.get('summary') :
        print('S|',u[:80],v['free'],v['summary'][:80],(v.get('image')or'')[:90]);
for s in json.load(open('sources.json'))['local']:
    if s['name']=='El Punt Avui':
        for i in b.parse_feed(b.fetch(s),s)[:3]:
            p=f.text_of(i['link'],3_000_000)
            for m in list(re.finditer('"paywall"',p))[:2]:print('S| PUNT',re.sub(r'\s+',' ',p[m.start()-300:m.start()+900]))
P
