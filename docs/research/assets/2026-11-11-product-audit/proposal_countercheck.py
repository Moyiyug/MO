"""Check the proposal's claim that exact subsets overlap the full truth at ~1."""
import json
from pathlib import Path
import numpy as np
from sklearn.datasets import load_digits
from threadpoolctl import threadpool_limits

x=load_digits().data.astype(float)/16
ids=np.random.default_rng(20261111).permutation(len(x))
q=x[ids[:200]]
base=x[ids[200:]]
with threadpool_limits(limits=1):
    distances=(q*q).sum(1)[:,None]+(base*base).sum(1)[None,:]-2*q@base.T
    truth=distances.argsort(axis=1)[:,:10]
    rows=[]
    for n in (200,500,1000,len(base)):
        found=distances[:,:n].argsort(axis=1)[:,:10]
        overlap=float(np.mean([len(set(a)&set(b))/10 for a,b in zip(found,truth)]))
        rows.append({'base_rows':n,'exact_subset_overlap_with_full_corpus_truth':overlap})
result={'seed':20261111,'original_rows':len(x),'queries':len(q),'available_disjoint_base_rows':len(base),
        'k':10,'rows':rows,'interpretation':'Exactness is relative to the same candidate corpus; smaller corpora cannot recover excluded neighbors.'}
Path(__file__).with_name('results').mkdir(exist_ok=True)
Path(__file__).with_name('results').joinpath('proposal-countercheck.json').write_text(json.dumps(result,indent=2),encoding='utf8')
print(json.dumps(result))
