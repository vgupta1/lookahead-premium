"""Shared helpers for the generator scan (session B, 2026-12-14). No side effects on import."""
import re,collections,json
from load import *
REFH=re.compile(r'^\s*(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Literature Cited|Works Cited)\s*$',re.M)
CUE=re.compile(r'\b(generat\w*|synthetic|simulat\w*|benchmark\w*|data ?sets?|instances?|follow(?:ing|s|ed)?|as in|adopt\w*|setup|set-up|setting|testbed|borrow\w*|same (?:way|procedure|experimental)|taken from|obtained from|provided by|publicly available|downloaded|real[- ]world data)\b',re.I)
def split_body(t):
    ms=list(REFH.finditer(t))
    if not ms: return t,''
    # take last references heading that is past 40% of text
    cand=[m for m in ms if m.start()>0.4*len(t)] or ms[-1:]
    m=cand[0]; return t[:m.start()],t[m.end():]
def sentences(body):
    b=re.sub(r'-\n(?=[a-z])','',body); b=re.sub(r'\s+',' ',b)
    return re.split(r'(?<=[.!?])\s+(?=[A-Z\[(])',b)
SUR=r"[A-Z][A-Za-z'’\-]+(?:\s(?:de|van|von|der|Van|De)\s[A-Z][A-Za-z'’\-]+)?"
AY=re.compile(rf"({SUR})(?:\s+(?:et al\.?|and|&)\s*(?:{SUR})?)?,?\s*\(?\s*((?:19|20)\d\d)[a-z]?")
NUM=re.compile(r'\[(\d{1,3}(?:\s*[,–-]\s*\d{1,3})*)\]')
def refmap(refs):
    m={}
    r=re.sub(r'\s+',' ',refs)
    for mm in re.finditer(r'\[(\d{1,3})\]\s*(.{0,200})',r):
        n=int(mm.group(1)); s=mm.group(2)
        if n in m: continue
        sur=re.match(rf"\s*(?:[A-Z]\.\s*)*({SUR})",s); yr=re.search(r'(19|20)\d\d',s)
        if sur: m[n]=(sur.group(1),yr.group(0) if yr else '')
    if len(m)<5:  # "12. Author" style
        for mm in re.finditer(r'(?:^|\s)(\d{1,3})\.\s+((?:[A-Z]\.\s*)*[A-Z][^\d]{0,150}?((?:19|20)\d\d))',r):
            n=int(mm.group(1))
            if n in m: continue
            sur=re.match(rf"\s*(?:[A-Z]\.\s*)*({SUR})",mm.group(2))
            if sur: m[n]=(sur.group(1),mm.group(3))
    return m
def nums(s):
    out=[]
    for part in re.split(r',',s):
        p=re.split(r'[–-]',part.strip())
        try:
            if len(p)==2: out+=list(range(int(p[0]),int(p[1])+1))
            else: out.append(int(p[0]))
        except: pass
    return out
STOP=set('The This That These In We Our For Section Table Figure Fig Appendix Eq Equation Theorem Lemma Algorithm Proceedings January February March April May June July August September October November December Conference Journal Learning Science Optimization Management Operations IEEE International Advances Neural As See And A An If It Following Similar Each All Using Given With From On To At By Then Since When Note Both Here Data Figures Tables Sections Chapter Corollary Proposition Definition Assumption Example Remark Step Case Problem Model Experiments Results Thus Also'.split())
def cites(sent,rm):
    keys=set()
    for m in AY.finditer(sent):
        s=m.group(1)
        if s in STOP or len(s)<3: continue
        keys.add((s,m.group(2)))
    for m in NUM.finditer(sent):
        for n in nums(m.group(1)):
            if n in rm: keys.add(rm[n])
    return keys
BENCH={'PyEPO':r'PyEPO','PredOpt':r'PredOpt|predopt','Warcraft':r'Warcraft','ICON/energy':r'\bICON\b|energy[- ]cost|energy price|electricity price','knapsack':r'knapsack','shortest path':r'shortest[- ]path','portfolio':r'portfolio','TSP':r'\bTSP\b|traveling salesman|travelling salesman','newsvendor':r'news ?vendor','matching/cora':r'\bcora\b|citeseer|bipartite matching','budget allocation':r'budget allocation','M5/Walmart':r'\bM5\b|Walmart','Kaggle':r'Kaggle','UCI':r'\bUCI\b','yellow cab/NYC taxi':r'taxi|yellow cab','S&P/stocks':r'S&P|Quandl|stock','facility location':r'facility location','vehicle routing':r'vehicle routing|\bVRP\b','scheduling':r'scheduling','bike':r'bike','power/grid':r'power (?:grid|system)|load forecast|unit commitment','inventory':r'inventory','assortment':r'assortment','MovieLens':r'MovieLens','MNIST':r'MNIST'}

H=re.compile(r'^\s*(?:(?:[0-9]+|[A-Z]|[IVX]+)(?:\.[0-9]+)*\.?\s+)?(?:[A-Z][a-z]+\s+){0,3}(Numerical|Computational|Experiment\w*|Empirical|Simulation\w*|Case [Ss]tud\w*|Applications?|Evaluation|NUMERICAL|COMPUTATIONAL|EXPERIMENT\w*|EMPIRICAL|SIMULATION\w*|CASE STUD\w*)\b[^.]{0,50}$',re.M)
STRONG=re.compile(r'\b(generat\w*|synthetic|simulat\w*|follow(?:ing|s|ed)?|as in|similar to|adopt\w*|same (?:\w+ )?(?:setup|setting|procedure|experiment\w*|data\w*|instances)|setup|set-up|data ?sets?|benchmark\w*|taken from|obtained from|collected|provided by|publicly available|download\w*|real[- ]world|instances? (?:from|of)|testbed|borrow\w*|used (?:in|by))\b',re.I)
SEEDS={
'E&G (Elmachtoub/Grigas)':r'Elmachtoub|Grigas',
'PyEPO / Tang-Khalil':r'PyEPO|Tang (?:and|&) Khalil|Khalil',
'Mandi et al.':r'Mandi',
'ICON / energy price data':r'\bICON\b|Ifrim|Simonis|energy[- ]cost|energy price|electricity price',
'Warcraft':r'Warcraft|Vlastelica|Poganč|Pogancic',
'Wilder et al.':r'Wilder',
'Donti et al.':r'Donti',
'Amos-Kolter / OptNet / sudoku':r'\bAmos\b|OptNet|[Ss]udoku',
'Bertsimas':r'Bertsimas',
'Kallus':r'Kallus',
'Ban-Rudin':r'Rudin',
'Esfahani-Kuhn':r'Esfahani|Mohajerin',
'Shah et al. (LODL)':r'Shah et al|LODL|[Ll]ocally [Oo]ptimi',
'Ferber / MIPaaL':r'Ferber|MIPaaL',
'Berthet':r'Berthet',
'Niepert / I-MLE':r'Niepert|I-MLE',
'Agrawal (cvxpylayers)':r'Agrawal|cvxpylayers',
'Quandl / S&P 500':r'Quandl|S&P ?500|S\&P',
'NYC taxi':r'[Tt]axi|[Yy]ellow [Cc]ab',
'MNIST/CIFAR':r'MNIST|CIFAR',
'cora/citeseer':r'\b[Cc]ora\b|[Cc]ite[Ss]eer',
'Demirovic':r'Demirovi',
'McNellis':r'McNellis',
'Sen-Deng':r'Sen (?:and|&) Deng',
'Guyomarch':r'Guyomarch',
'Trabucco / Design-Bench':r'Trabucco|Design-?Bench',
'Kaggle':r'Kaggle','M5/Walmart/Rossmann':r'\bM5\b|Walmart|Rossmann','MovieLens':r'MovieLens','UCI':r'\bUCI\b',
'OR-Library/TSPLIB/MIPLIB/Solomon':r'OR-?Library|Beasley|TSPLIB|MIPLIB|Solomon|CVRPLIB|QAPLIB',
'PJM/ERCOT/CAISO grid data':r'\bPJM\b|ERCOT|CAISO|NYISO',
'Yahoo':r'Yahoo','Fama-French/CRSP':r'Fama|CRSP','Uber/Lyft':r'\bUber\b|\bLyft\b','bike share':r'[Bb]ike',
'Hu-Kallus-Mao':r'Hu, Kallus|Hu et al',
'Liu-Grigas':r'Liu (?:and|&) Grigas',
'Shapiro':r'Shapiro','Besbes':r'Besbes','Cohen':r'Cohen','Cao':r'\bCao\b','Lee':r'\bLee\b','Everingham/PASCAL':r'Everingham|PASCAL',
'Boutilier':r'Boutilier','Kotary':r'Kotary','Vlastelica':r'Vlastelica','Sadana':r'Sadana','Gao':r'\bGao\b','Zhang':r'\bZhang\b','Wang':r'\bWang\b','Tambe':r'Tambe',
}
