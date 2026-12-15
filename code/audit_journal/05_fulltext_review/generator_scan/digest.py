import re,json
from load import *
from common import split_body,sentences,SEEDS
SEEDP=re.compile('|'.join(f'(?:{p})' for k,p in SEEDS.items() if k not in('Zhang','Wang','Lee','Gao','Cao','Cohen','Shapiro','Besbes','Bertsimas','Kallus','Agrawal','Amos-Kolter / OptNet / sudoku','MNIST/CIFAR','Tambe','Boutilier','Kotary','Sadana')))
STRONGP=re.compile(r'generat\w*|synthetic|simulated data|data ?sets?\b|benchmark|instances (?:are|were|from)|draw[ns]? from|sampled from|i\.i\.d\.|we follow|following (?:the )?(?:setup|setting|experiment|data|procedure|work|approach)|as in \[|as in [A-Z]|introduced (?:by|in)|proposed (?:by|in)|taken from|obtained from|collected|real[- ]world data|publicly available|downloaded|Kaggle|historical data',re.I)
PROB=re.compile(r'shortest[- ]path|knapsack|portfolio|TSP|travel+ing sales|scheduling|newsvendor|inventory|matching|routing|facility|assortment|pricing|allocation|LP\b|linear program',re.I)
def digest(rid,k=6,w=260):
    T=text(rid); rows=[]
    for part,t in T.items():
        body,_=split_body(t); ss=sentences(body); n=len(ss) or 1
        for i,s in enumerate(ss):
            sc=0
            st=len(STRONGP.findall(s)); sd=bool(SEEDP.search(s))
            if st: sc+=2+min(st,3)
            if sd and st: sc+=3
            if PROB.search(s) and st: sc+=1
            if re.search(r'generat\w* (?:the |our )?(?:data|instances|costs?|features|samples)|data (?:are|is|were) generated|synthetic (?:data|instances|dataset)',s,re.I): sc+=3
            pos=i/n if part=='main' else 1.0
            if pos<0.12: sc-=3
            if sc>=4: rows.append((sc,part,round(pos*100),s))
    rows=sorted(rows,key=lambda r:-r[0])[:k]
    rows.sort(key=lambda r:(r[1]!='main',r[2]))
    out=[]
    for sc,part,pos,s in rows:
        m=SEEDP.search(s) or STRONGP.search(s)
        a=max(0,m.start()-w//2); out.append(f"[{part[0]}{pos}] "+s[a:a+w])
    return out
if __name__=='__main__':
    D={rid:digest(rid) for rid in PAPERS if text(rid)}
    json.dump(D,open(OUT/'digests.json','w'),indent=0,ensure_ascii=False)
    print(sum(len(v) for v in D.values()), sum(len(x) for v in D.values() for x in v), sum(1 for v in D.values() if not v))
