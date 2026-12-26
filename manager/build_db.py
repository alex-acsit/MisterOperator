"""Build momanager/gamedata.json.gz from MAME source, catver.ini and the libretro screenshot lists.

    python build_db.py <data folder>

The data folder needs these clones:
    git clone --depth 1 https://github.com/mamedev/mame.git mame
    git clone --depth 1 https://github.com/AntoPISA/MAME_SupportFiles.git msf
    git clone --depth 1 --filter=blob:none --no-checkout https://github.com/libretro-thumbnails/MAME.git t_MAME
    git clone --depth 1 --filter=blob:none --no-checkout https://github.com/libretro-thumbnails/FBNeo_-_Arcade_Games.git t_FBNeo_-_Arcade_Games
"""
import re,os,json,gzip,subprocess,sys
if len(sys.argv)!=2: sys.exit(__doc__)
D=sys.argv[1]
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'momanager','gamedata.json.gz')
pat=re.compile(r'^[ \t]*(?:/\*.*?\*/[ \t]*)?(GAMEL?|CONS|COMP|SYST)\s*\(',re.M)
def grab(t,i):
    d=1;q=False;j=i
    while j<len(t) and d:
        c=t[j]
        if q:
            if c=='\\': j+=1
            elif c=='"': q=False
        elif c=='"': q=True
        elif c=='(': d+=1
        elif c==')': d-=1
        j+=1
    return t[i:j-1]
def split(s):
    out=[];cur='';q=False;d=0;i=0
    while i<len(s):
        c=s[i]
        if q:
            cur+=c
            if c=='\\': i+=1; cur+=s[i]
            elif c=='"': q=False
        elif c=='"': q=True;cur+=c
        elif c=='/' and s[i:i+2]=='/*': i=s.index('*/',i)+1
        elif c=='(': d+=1;cur+=c
        elif c==')': d-=1;cur+=c
        elif c==',' and d==0: out.append(cur.strip());cur=''
        else: cur+=c
        i+=1
    return out+[cur.strip()]
def unq(x):
    x=x.strip()
    if '"' in x:
        x=''.join(re.findall(r'"((?:[^"\\]|\\.)*)"',x)).replace('\\"','"').replace('\\\\','\\')
        x=re.sub(r'(?:\\x[0-9a-fA-F]{2})+',lambda m:bytes.fromhex(m.group().replace('\\x','')).decode('utf-8','replace'),x)
    return x
ROT={'ROT0':'horizontal','ROT180':'horizontal','ROT90':'vertical (cw)','ROT270':'vertical (ccw)'}
db={}
for dp,_,fs in os.walk(D+'/mame/src/mame'):
    for f in fs:
        if not f.endswith('.cpp'): continue
        t=open(os.path.join(dp,f),encoding='utf-8',errors='replace').read()
        for m in pat.finditer(t):
            try: a=split(grab(t,m.end()))
            except ValueError: continue
            g=m.group(1).startswith('GAME')
            if len(a)<(10 if g else 9): continue
            year,name,parent=a[0],a[1],a[2]
            mon,comp,desc=(a[7],a[8],a[9]) if g else ('',a[7],a[8])
            if not re.fullmatch(r'\w+',name): continue
            db[name]=[unq(desc),unq(year),unq(comp),parent if parent!='0' else '',ROT.get(mon,''),1 if g else 0]
cat={};sec=''
for l in open(D+'/msf/catver.ini/catver.ini',encoding='utf-8',errors='replace'):
    l=l.strip()
    if l.startswith('['): sec=l
    elif sec=='[Category]' and '=' in l:
        k,v=l.split('=',1); cat[k.strip()]=v.strip()
for k,v in db.items(): v.append(cat.get(k,''))
snaps={}
for r in ('MAME','FBNeo_-_Arcade_Games'):
    o=subprocess.run(['git','-C',f'{D}/t_{r}','ls-tree','-r','-z','--name-only','HEAD'],capture_output=True,text=True).stdout.split('\0')
    snaps[r]=[p[12:-4] for p in o if p.startswith('Named_Snaps/') and p.endswith('.png')]
# keep only arcade-ish sets: every GAME entry
db={k:v for k,v in db.items() if v[5]}
rev=subprocess.run(['git','-C',D+'/mame','log','-1','--format=%cs'],capture_output=True,text=True).stdout.strip()
out={'built':rev,'mame':db,'snaps':snaps}
with gzip.GzipFile(OUT,'wb',9,mtime=0) as z: z.write(json.dumps(out,ensure_ascii=False,separators=(',',':')).encode())
print(len(db),{k:len(v) for k,v in snaps.items()},os.path.getsize(OUT)//1024,'KB',rev)
for k in ['1941','aburner','88games','2020bb','btoads','ffight','mslug3','gtmr','airbustr','asteroid']: print(k,db.get(k))
