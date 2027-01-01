python scripts/build.py
python - <<'P'
import json,sys;sys.path.insert(0,'scripts');import build as b
d=json.load(open('docs/data.json'));n=0
for g in('sections','reserve'):
  for k,v in d[g].items():
    for s in v:
        if 'img.rtve' in (s['image'] or '') and n<8:
            n+=1
            for u in(s['image'],s['image'].split('?')[0]):
                r=b.download(u,20_000_000);print('*',k,s['source'],b.image_width(r),len(r)//1024,'KB',u[-50:])
P
