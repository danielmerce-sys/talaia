python - <<'P'
import sys,json,time;sys.path.insert(0,'scripts');import build as b
from datetime import datetime,timezone
c=json.load(open('sources.json'));now=datetime.now(timezone.utc)
for k in('national','local'):
    s=[x for x in c[k] if x.get('sitemap')];t=time.time();i,e=b.collect(s,now,zones=k=='local');print(k,len(i),e,round(time.time()-t,1),'s')
    for x in i:print('-',x['_cat'],'|',x.get('foreign'),'|',x['zone'],'|',x['title'][:60],'|',x['summary'][:90],'|',bool(x['image']))
P
time python scripts/build.py
python - <<'P'
import json
d=json.load(open('docs/data.json'))
for k,v in d['sections'].items():
    for s in v:
        if 'RTVE' in s['source'] or any('RTVE' in o['source'] for o in s['others']):print('*',k,s['source'],s['covered_by'],s.get('image_width'),s['title'][:80])
P
