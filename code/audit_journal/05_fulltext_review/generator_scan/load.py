"""Corpus loader: non-test row_ids and cached text (main + supplement). Sealed test papers are dropped here."""
import csv,re,os
from pathlib import Path
HERE=Path(__file__).resolve()
REPO=HERE.parents[4]  # lookahead-premium-code/
B=str(HERE.parents[5])+'/'  # folder root, holds papers/
R=str(REPO/'data'/'audit_journal')+'/'
OUT=REPO/'data'/'audit_journal'/'05_fulltext_review'/'generator_scan'
split={r['row_id']:r['set'] for r in csv.DictReader(open(R+'05_fulltext_review/dev_test_split_2026-12-13.csv'))}
arr={r['row_id']:r for r in csv.DictReader(open(R+'04_retrieve/arrival_checks_2026-10-27.csv'))}
sheet={r['row_id']:r for r in csv.DictReader(open(R+'04_retrieve/retrieval_sheet_export_2026-10-27.csv'))}
def text(rid):
    out={}
    for k in ('main','supp'):
        h=arr[rid][k+'_sha256']; p=B+f'papers/journal/_text_cache/{h}.txt'
        if h and os.path.exists(p): out[k]=open(p,errors='ignore').read()
    return out
PAPERS=[r for r in arr if split.get(r)!='test']
