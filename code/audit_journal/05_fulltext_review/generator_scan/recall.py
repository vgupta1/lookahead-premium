import re,json,sys
from load import *
from common import split_body,sentences
CHK={
'EG':(r'Elmachtoub|Grigas|SmartPredictThenOptimize|polynomial kernel|3\.5\s*deg|\+ ?3\)\s*deg',r'EG-'),
'PyEPO':(r'PyEPO|Tang (?:and|&) Khalil|Tang and Khalil',r'PyEPO'),
'Warcraft':(r'Warcraft|Vlastelica|Poganč|Pogancic',r'Warcraft'),
'ICON':(r'\bICON\b|Ifrim|SEM-?O\b|Irish|energy[- ]cost|energy price',r'ICON'),
'Donti':(r'Donti',r'Donti'),
'Shah':(r'Shah et al|LODL|Shah, |Cubic Top',r'Shah'),
'Wilder':(r'Wilder',r'Wilder|cora|Yahoo-webscope'),
'BK':(r'Bertsimas (?:and|&) Kallus|Bertsimas, Kallus',r'BK-'),
'KM':(r'Kallus (?:and|&) Mao|Kallus, Mao',r'Kallus-Mao'),
'BanRudin':(r'Ban (?:and|&) Rudin|Ban, Rudin',r'BanRudin'),
'Demirovic':(r'Demirovi',r'Demirovic'),
'Mandi':(r'Mandi',r'Mandi|ICON'),
'Ferber':(r'Ferber',r'Ferber'),
'Quandl':(r'Quandl',r'Quandl'),
'sudoku':(r'[Ss]udoku',r'sudoku'),
'HuLeeLee':(r'Hu, Lee|Hu et al\.|Hu, J\.',r'Hu-'),
'Liu-Grigas':(r'Liu (?:and|&) Grigas',r'EG-'),
}
CUE=re.compile(r'generat\w*|synthetic|follow\w*|as in\b|same|adopt\w*|data ?sets?|instances|benchmark\w*|taken from|setup|set-up|setting|introduced|used in|borrow\w*|procedure|experiment\w*',re.I)
lab={}
for l in open(OUT/'paper_sources_labels.txt'):
    m=re.match(r'^(S[FW]\d{4}):\s*(.*)',l)
    if m: lab[m.group(1)]=m.group(2)
out={}
for rid in PAPERS:
    T=text(rid)
    if not T: continue
    ss=[]
    for part,t in T.items(): ss+=[(part,s) for s in sentences(split_body(t)[0])]
    n=len(ss)
    for k,(pat,labpat) in CHK.items():
        if re.search(labpat,lab.get(rid,'')): continue
        hits=[(i,p,s) for i,(p,s) in enumerate(ss) if re.search(pat,s) and CUE.search(s) and re.search(r'generat|synthetic|data|instance|follow|adopt|as in|same|setup|setting|benchmark|experiment',s,re.I)]
        # drop pure intro mentions
        hits=[h for h in hits if h[0]>0.15*n or h[1]=='supp']
        if hits: out[(rid,k)]=[f"[{p[0]}{round(100*i/n)}] "+re.sub(r'\s+',' ',s)[:300] for i,p,s in hits[:3]]
json.dump({f'{a}|{b}':v for (a,b),v in out.items()},open(OUT/'recall_check.json','w'),indent=0,ensure_ascii=False)
import collections;print(collections.Counter(k for _,k in out))
