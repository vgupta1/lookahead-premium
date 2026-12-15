"""Pass 2 of the generator scan (2026-12-14): every sentence, past the first 10% of a paper's
body or anywhere in its supplement, that pairs a data cue with a citation. Numbered citations
are resolved to 'Surname Year' from the paper's own reference list. No cap per paper."""
import re,json
from load import *
from common import split_body,sentences,refmap,cites,SUR
DATA=re.compile(r'generat\w*|synthetic|simulat\w*|\bdata\b|data ?sets?|instances?|benchmark\w*|follow\w*|\bas in\b|same|adopt\w*|set-?up|setting|borrow\w*|taken from|obtained from|introduced|proposed (?:by|in)|used (?:in|by)|experiment\w*|test (?:problem|case|bed)|procedure|replicat\w*|reproduc\w*|consider(?:ed)? (?:the|a) [\w-]+ (?:problem|task)',re.I)
NUMC=re.compile(r'\[(\d{1,3}(?:\s*[,–-]\s*\d{1,3})*)\]')
AYC=re.compile(rf'{SUR}(?:\s+(?:et al\.?|and|&)\s*(?:{SUR})?)?,?\s*[\(\[]?\s*(?:19|20)\d\d')
out={}; n_s=0
for rid in PAPERS:
    T=text(rid)
    if not T: continue
    mrefs=split_body(T['main'])[1] if 'main' in T else ''
    rows=[]
    for part,t in T.items():
        body,refs=split_body(t); rm=refmap(refs or mrefs)
        ss=sentences(body); n=len(ss) or 1
        for i,s in enumerate(ss):
            if part=='main' and i<0.10*n: continue
            if not (NUMC.search(s) or AYC.search(s)): continue
            if not DATA.search(s): continue
            c=sorted({f'{a} {y}' for a,y in cites(s,rm)})
            rows.append(dict(p=f'{part[0]}{round(100*i/n)}',s=re.sub(r'\s+',' ',s)[:420],c=c))
    out[rid]=rows; n_s+=len(rows)
json.dump(out,open(OUT/'pass2_cite_sentences.json','w'),indent=0,ensure_ascii=False)
print(len(out),'papers',n_s,'sentences',sum(len(r['s']) for v in out.values() for r in v),'chars')

# Filter for reading: keep sentences where the citation sits next to a data word, drop duplicates
# (main and supplement often repeat a sentence), and lay them out beside the pass-1 labels.
STR=re.compile(r'generat\w* (?:the |our |a |synthetic |random )?(?:data|instances?|costs?|features|samples|dataset|problems?|graphs?|returns|demands?)|synthetic|simulated (?:data|instances)|data ?sets?\b|\bdata (?:is|are|was|were|from|of)\b|\bthe data\b|instances (?:are|were|from|of)|benchmark (?:data|problem|instance|suite|set)|test (?:problem|case|instance)s?|(?:experimental|same) (?:set-?up|setting)s?|taken from|obtained from|downloaded|publicly available|real[- ]world data|historical data|we (?:use|adopt|follow|consider) the (?:\w+ ){0,3}(?:problem|task|domain|experiment|setting|setup)',re.I)
keep={}
for rid,rows in out.items():
    seen=set(); k=[]
    for r in rows:
        key=r['s'][:120]
        if key in seen or not STR.search(r['s']): continue
        seen.add(key); k.append(r)
    keep[rid]=k
json.dump(keep,open(OUT/'pass2_filtered.json','w'),indent=0,ensure_ascii=False)
lab={}
src=OUT/'paper_sources_labels_pass1.txt'
for l in open(src if src.exists() else OUT/'paper_sources_labels.txt'):
    m=re.match(r'^(S[FW]\d{4}):\s*(.*)',l.rstrip())
    if m: lab[m.group(1)]=m.group(2)
with open(OUT/'pass2_review.txt','w') as f:
    for rid in sorted(keep):
        if not keep[rid]: continue
        f.write(f'## {rid} | {lab.get(rid,"")[:110]}\n')
        for r in keep[rid]:
            c=(' {'+', '.join(r['c'])+'}') if r['c'] else ''
            f.write(f"  [{r['p']}] {r['s'][:300]}{c}\n")
print(sum(len(v) for v in keep.values()),'sentences kept for reading')
