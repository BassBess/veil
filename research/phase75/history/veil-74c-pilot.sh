#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "${1:-$HOME/Downloads/veil-phase7}"
export VEIL73_ROOT="$PWD" VEIL73_WORK="$PWD/research/phase7"
export VEIL_DEV_PYTHON="$VEIL73_WORK/.venv/native/bin/python"
export VEIL_PHASE7_TEST_CATALOG="$VEIL73_WORK/assets/v1-catalog"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ORT_DISABLE_TELEMETRY=1
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
test -x "$VEIL_DEV_PYTHON" || { echo "Missing $VEIL_DEV_PYTHON" >&2; exit 1; }
nix develop --offline -c env PYTHONPATH="$VEIL73_WORK/.venv/extra:$PWD/engines/python:$VEIL73_WORK/experiments" "$VEIL_DEV_PYTHON" -u - <<'PY'
"""Veil 7.4C pilot: dev-only cached semantic head comparisons."""
import json,os,tempfile,hashlib,unicodedata
from pathlib import Path
from collections import Counter
from dataclasses import replace
import numpy as np
from veil_engine.local_only import offline
offline()
from evaluation.semantic_cohorts import load
from learning import fit,fit_joint,project,token_features,joint_scores,scores,structured,TYPES
from study import representations,category_projection
from prepare import PROTOCOL

root=Path('research/phase7')
cache=root/'private-cache'
def key(row):
    return hashlib.sha256(' '.join(unicodedata.normalize('NFKC',row['text']).casefold().split()).encode()).digest()
def mask(n,spans):
    m=np.zeros(n,dtype=bool)
    for a,b,*rest in spans:
        if not 0<=a<b<=n:raise ValueError('Unexpected offsets')
        m[a:b]=True
    return m

def evaluate(docs,kind,head,bias,cohort):
    stats=Counter()
    for row,offsets,x in docs:
        logits=joint_scores(head,x)[0] if kind=='joint' else scores(head,token_features(x,True))
        hits=structured(row['text'],offsets,logits,bias)
        found={(int(c.start),int(c.end),category_projection(c.category,cohort,True) or 'UNKNOWN') for c in hits}
        gold={(a,b,k) for a,b,k,_ in row['gold']}
        n=len(row['text'])
        m=mask(n,gold)
        p=mask(n,found)
        stats.update(tp=int((p&m).sum()),pred=int(p.sum()),gold=int(m.sum()),exact=len(gold&found),typed_pred=len(found),typed_gold=len(gold))
        for policy in ['DIRECT','QUASI']:
            spans=[v for v in row['gold'] if v[3]==policy]
            covered=mask(n,spans)
            stats[policy+'_tp']+=int((covered&p).sum())
            stats[policy+'_gold']+=int(covered.sum())
            stats[policy+'_full']+=sum(int(p[a:b].all()) for a,b,*_ in spans)
            stats[policy+'_mentions']+=len(spans)
    def ratio(a,b):return a/b if b else 0.
    return dict(counts=stats,precision=ratio(stats['tp'],stats['pred']),recall=ratio(stats['tp'],stats['gold']),
                f1=ratio(2*stats['tp'],stats['gold']+stats['pred']),typed_f1=ratio(2*stats['exact'],stats['typed_gold']+stats['typed_pred']),
                direct=ratio(stats['DIRECT_tp'],stats['DIRECT_gold']),quasi=ratio(stats['QUASI_tp'],stats['QUASI_gold']))

def design(train,arm,seed):
    # Generate context within each document before resampling token rows.
    groups=[docs[:int(.8*len(docs))] if arm=='original' else docs for docs in train]
    parts=[doc for i in range(max(map(len,groups))) for ds in groups for doc in ds[i:i+1]]
    X,C,P,Y,S=[np.concatenate(z) for z in zip(*parts,strict=True)]
    if arm=='spia20':
        rng=np.random.default_rng(seed)
        a,b=np.flatnonzero(~S),np.flatnonzero(S)
        n=round(.2*len(S))
        idx=np.r_[rng.choice(a,len(S)-n,replace=len(S)-n>len(a)),rng.choice(b,n,replace=n>len(b))]
        rng.shuffle(idx)
        X,C,P,Y,S=[z[idx] for z in (X,C,P,Y,S)]
    return X,C,P,Y,dict(source_documents=sum(map(len,groups)),training_tokens=len(S),spia_tokens=int(S.sum()))

def main():
    protocol=json.loads(Path(PROTOCOL).read_text())
    seed=int(protocol['seed'])
    points=json.loads((root/'results/detection-study.json').read_text())['frozen_operating_points']
    kinds=('joint','bioes-context')
    seeds=[seed,seed+1,seed+2]
    report=dict(scope='Exploratory dev only. Existing operating points fixed. No test scoring or checkpoint changes. Fresh heads only, no v1 or verifier.',
        arms='original: first 80% per corpus. expanded: all 120. spia20: same expanded token budget, 20% SPIA via resampling after within-document context. Repetition adds no independent examples.',
        caveats='Original uses default cross-entropy BIOES and joint recipes, not guaranteed historical checkpoints. Dev used before. Normalized text duplicate check only. Do not use these expanded heads for in-sample verifier training.',
        thresholds={k:points[k] for k in kinds},seeds=seeds,runs=[],summary={})
    blocked=set()
    dev={}
    for cohort,n in [('tab-test',32),('spia-test',24),('challenge',16),('tab-dev',18),('spia-dev',24)]:
        rows=list(load(root/'assets',cohort,n)[0])
        if len(rows)!=n:raise ValueError('Cohort size changed: '+cohort)
        blocked.update(map(key,rows))
        if cohort.endswith('-dev'):
            dev[cohort]=[(row,*representations(cache,row)[:2]) for row in rows]
    train=[]
    for j,(k,n) in enumerate([('tab-train',48),('spia-train',72)]):
        if protocol['train'][k]!=n:raise ValueError('Protocol changed')
        docs=[]
        for row in load(root/'assets',k,n)[0]:
            h=key(row)
            if h in blocked:raise ValueError('Normalized training duplicate or split overlap')
            blocked.add(h)
            offsets,x,_=representations(cache,row)
            policy,tags=project(offsets,row['gold'])
            docs.append((x,token_features(x,True),policy,tags,np.full(len(x),bool(j))))
        if len(docs)!=n:raise ValueError('Missing training documents')
        train.append(docs)
    for arm in ['original','expanded','spia20']:
        for sd in seeds:
            X,C,P,Y,meta=design(train,arm,sd)
            print(arm,'seed',sd,meta,flush=True)
            for kind in kinds:
                if kind=='joint':head,_=fit_joint(X,P,Y,sd)
                else:head,_=fit(C,Y,1+4*len(TYPES),sd)
                res={k:evaluate(ds,kind,head,points[kind],k) for k,ds in dev.items()}
                report['runs'].append(dict(arm=arm,seed=sd,model=kind,training=meta,development=res))
            del X,C,P,Y
        for kind in kinds:
            results=[r['development'] for r in report['runs'] if r['model']==kind and r['arm']==arm]
            name=arm+'/'+kind
            report['summary'][name]={}
            for k in dev:
                out={}
                for m in ('f1','precision','recall','typed_f1','direct','quasi'):
                    vals=[r[k][m] for r in results]
                    out[m]=dict(mean=float(np.mean(vals)),minimum=min(vals),maximum=max(vals))
                report['summary'][name][k]=out
                print(name,k,'mean F1 %.2f%% direct recall %.2f%%'%(100*out['f1']['mean'],100*out['direct']['mean']))
    payload=json.dumps(report,allow_nan=False,indent=2)
    fd,path=tempfile.mkstemp(prefix='veil-74c-pilot-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
