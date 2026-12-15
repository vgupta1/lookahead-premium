"""Candidate table for the generator / data-source vocabulary (session B, 2026-12-14, pass 2).
Reads paper_sources_labels.txt; writes generator_candidates.csv with one verified example passage per row."""
import re,csv,unicodedata,collections
from load import *
def norm(s):
    s=unicodedata.normalize('NFC',s)
    for a,b in {'ﬁ':'fi','ﬂ':'fl','ﬀ':'ff','ﬃ':'ffi','ﬄ':'ffl'}.items(): s=s.replace(a,b)
    return re.sub(r'\s+',' ',s).strip()
def find(rid,pat):
    for part,t in text(rid).items():
        for pi,pg in enumerate(t.split('\f')):
            n=norm(pg); m=re.search(pat,n)
            if m:
                ends=[x.end() for x in re.finditer(r'(?<!\bal)(?<!\bFig)(?<!\bEq)(?<!\be\.g)(?<!\bi\.e)\.\s',n)]
                a=max([e for e in ends if e<=m.start()]+[0]); b=min([e for e in ends if e>m.end()]+[len(n)])
                a=a if (m.start()-a<=200 and not re.search(r'(?:\b\w ){6}',n[a:m.start()])) else m.start()  # a sentence start more than 200 characters back means pdftotext lost the boundary
                return part,pi+1,n[a:b].strip()[:400]
    return None
lab={}
for l in open(OUT/'paper_sources_labels.txt'):
    m=re.match(r'^(S[FW]\d{4}):\s*(.*)',l.rstrip())
    if m: lab[m.group(1)]=m.group(2)
def papers(keys):
    d=collections.defaultdict(set)
    for rid,s in lab.items():
        for it in s.split(';'):
            mm=re.match(r'\s*([^\[]+)\[(\w+)\]',it)
            if mm and mm.group(1).strip() in keys: d[mm.group(2)].add(rid)
    return d
G,D='generator','named data source'
# (value, kind, data type, premium code, status, label keys, example (rid, regex))
CANDS=[
('E&G shortest path',G,'synthetic','yes','on list',['EG-SP'],('SF0179',r'closely mirror the procedure in Elmachtoub')),
('PyEPO shortest path',G,'synthetic (E&G rescaled)','yes (same as E&G)','on list',['PyEPO-SP'],('SW0219',r'data is generated as in PyEPO')),
('PyEPO TSP',G,'synthetic','yes','on list',['PyEPO-TSP'],('SF0271',r'dataset generated from PyEPO')),
('E&G portfolio',G,'synthetic','yes','on list',['EG-portfolio'],('SF0171',r'consider d = 50 assets')),
('PyEPO knapsack',G,'synthetic','yes','on list',['PyEPO-knapsack'],('SF0270',r'The multi-dimensional knapsack problem \[32\]')),
('Hu, Kallus & Mao (2022) stochastic shortest path',G,'synthetic','no','promote (VG)',['HKM-shortest-path'],('SW0280',r'shortest path problem considered in Elmachtoub')),
('Bertsimas & Kallus (2020) shipment planning',G,'synthetic','no','promote (VG)',['BK-shipment'],('SF0032',r'shipment planning problem of Bertsimas')),
('Kallus & Mao (2023) CVaR portfolio',G,'synthetic','no','promote (VG)',['Kallus-Mao-CVaR-portfolio'],('SW0378',r'same setup as Kallus and Mao')),
('Donti et al. (2017) inventory',G,'synthetic','no','open',['Donti-inventory'],('SW0059',r'We extend the classical MPBP')),
('Bertsimas & Van Parys (2022) newsvendor (temperature, weekday)',G,'synthetic','no','open (new in pass 2)',['BertsimasVanParys-newsvendor'],('SF0287',r'generated similarly to the setting in \[25\]')),
('Demirović et al. artificial knapsack',G,'synthetic','no','open',['Demirovic-artificial-knapsack'],('SF0070',r'artificial dataset was constructed')),
('Amos & Kolter (2017) sudoku',G,'synthetic, deterministic (Gate B)','no','data source (VG)',['Amos-Kolter-sudoku'],('SW0002',r'follows prior work \(Amos and Kolter 2017\)')),
('Warcraft maps (Vlastelica et al. 2020)',D,'semi-synthetic, deterministic costs (Gate B)','no','data source (VG)',['Warcraft'],('SW0007',r'Warcraft II tile dataset')),
('ICON / SEM-O energy prices, incl. energy knapsack and scheduling instances',D,'real prices; synthetic weights or instances','no','data source (VG)',['ICON-energy','Mandi2020-energy-knapsack','Demirovic-energy-knapsack','ICON-scheduling','Demirovic-approach'],('SF0115',r'dataset from the ICON energy challenge')),
('Quandl WIKI / Nasdaq S&P 500 stocks',D,'real','no','data source (VG)',['Quandl-stocks'],('SF0154',r'downloaded from the Quandl WIKI dataset')),
('Shah et al. (2022) LODL domains',D,'mixed synthetic and real','no','data source (VG)',['Shah-LODL-domains'],('SW0284',r'experimental settings from \[Shah et al\., 2022\]')),
('CORA bipartite matching (Wilder et al. 2019; Ferber et al. 2020 diverse variant)',D,'semi-synthetic (real graph)','no','data source (VG)',['Wilder-cora-matching','Ferber-diverse-matching'],('SF0097',r'matching instances are constructed from the CORA')),
('PJM grid data (load, prices; Donti et al. power scheduling)',D,'real','no','data source (VG)',['PJM-load','PJM-price','Donti-power-scheduling'],('SW0118',r'8 years of real electrical grid data from PJM')),
('Kallus & Mao (2023) Uber Movement shortest path',D,'real travel times','no','promote (VG)',['Kallus-Mao-Uber-shortest-path'],('SW0191',r'mean vector as in Kallus')),
('Hong Kong port-state-control inspection records',D,'real','no','data source (VG)',['HK-PSC-inspections'],('SF0301',r'initial inspection records at the Hong Kong port')),
('Paulus et al. (2021) CombOptNet knapsack data',D,'semi-synthetic','no','data source (VG)',['Paulus-CombOptNet-knapsack'],('SW0014',r'knapsack problem \(Paulus et al\. 2021\)')),
('Fama-French factors',D,'real','no','data source (VG)',['FamaFrench'],('SF0063',r'Fama-French factors')),
('MNIST',D,'real images','no','data source (VG)',['MNIST','MNIST-matching'],('SW0166',r'1\) MNIST; 2\) USPS')),
('CIFAR',D,'real images','no','data source (VG)',['CIFAR'],('SF0026',r'CIFAR-10 dataset')),
('MovieLens',D,'real','no','data source (VG)',['MovieLens'],('SF0286',r'We use MovieLens')),
('BeerAdvocate (L2X)',D,'real','no','data source (VG)',['BeerAdvocate-L2X'],('SF0216',r'We used the BeerAdvocate dataset')),
('SPair-71k / Pascal VOC keypoints',D,'real images','no','data source (VG)',['SPair-71k','VOC-keypoints'],('SF0236',r'report performance on SPair-71k')),
('UCI repository',D,'real','no','data source (VG)',['UCI','UCI-wine'],('SW0230',r'wine quality data set')),
]
rows=[]
for val,kind,typ,prem,status,keys,(rid,pat) in CANDS:
    d=papers(keys); allp=set().union(*d.values()) if d else set()
    r=find(rid,pat); assert rid in allp,(val,rid); assert r,(val,'passage not found')
    rows.append(dict(proposed_value=val,kind=kind,data_type=typ,premium_code=prem,status=status,n_papers=len(allp),
        n_use=len(d['use']),n_modified=len(d['mod']),n_origin=len(d['origin']),papers='; '.join(sorted(allp)),
        origin='; '.join(sorted(d['origin'])),modified='; '.join(sorted(d['mod'])),
        example_row_id=rid,example_file=r[0],example_page=r[1],example_passage=r[2]))
with open(OUT/'generator_candidates.csv','w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
fam=lambda ks: len(set().union(*papers(ks).values()))
print('FAMILY E&G shortest path (E&G + PyEPO SP):',fam(['EG-SP','PyEPO-SP']))
print('FAMILY any E&G/PyEPO generator:',fam(['EG-SP','PyEPO-SP','PyEPO-TSP','PyEPO-knapsack','PyEPO-portfolio','EG-portfolio']))
for r in rows: print(f"{r['n_papers']:3d} {r['kind'][:9]:9s} {r['status'][:20]:20s} {r['proposed_value'][:60]:60s} | {r['example_row_id']} p{r['example_page']} | {r['example_passage'][:110]}")
