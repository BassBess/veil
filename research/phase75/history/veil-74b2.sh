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
"""Veil 7.4B2. Exploratory verifier training and evaluation on cached public research data."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import mkstemp
import os,json,unicodedata
import numpy as np
from veil_engine.local_only import offline
offline()
from evaluation.semantic_cohorts import load
from learning import (scores, token_features, structured, joint_scores, merge_candidates,
                      TYPES, span_features, select)
from study import representations, detector, category_projection
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
import sklearn

root=Path('research/phase7')
cache=root/'private-cache'
streams=('v1','opf','yalen','joint','bioes-context')
pools={'compact':(streams[0],*streams[3:]),'v1_only':streams[:1],'semantic':streams[3:],'five':streams}
dev=('tab-dev','spia-dev')
test=('tab-test','spia-test','challenge')
counts=dict(zip(dev+test,(18,24,32,24,16)))
seed=7402
thresholds=(.15,.30,.45,.60,.75,.90)

def fingerprint(row):
    text=' '.join(unicodedata.normalize('NFKC',row['text']).casefold().split())
    return sha256(text.encode()).hexdigest()

def prepare(row,key,heads,points):
    src={}
    for name in streams[:1]:
        hits,_,_,ok=detector(cache,name,row)
        if not ok:
            raise FileNotFoundError(name)
        src[name]=hits
    offsets,x,_=representations(cache,row)
    for name,h in heads.items():
        logits=joint_scores(h,x)[0] if name=='joint' else scores(h,token_features(x,True))
        src[name]=structured(row['text'],offsets,logits,points[name])
    for name,hits in src.items():
        src[name]=[replace(c,category=category_projection(c.category,key,name in heads)) for c in hits]
    # Keep pooled span vectors only. Each pool gets its own candidate evidence.
    allhits=merge_candidates(*src.values())
    vectors=span_features(offsets,x,allhits)[:,:x.shape[1]].copy()
    return dict(row=row,src=src,vectors={(c.start,c.end):v for c,v in zip(allhits,vectors,strict=True)})

def features(d,names):
    src=d['src']
    text=d['row']['text']
    hits=merge_candidates(*(src[k] for k in names))
    matrix=[]
    for c in hits:
        a,b=c.start,c.end
        val=text[a:b]
        if not 0<=a<b<=len(text):
            raise ValueError('Invalid candidate span')
        f=[np.log1p(b-a),np.log1p(len(val.split())),c.confidence,
           d['row']['language']=='en',c.category not in TYPES]
        f.extend(c.category==k for k in TYPES)
        f.extend(sum(fn(x) for x in val)/len(val) for fn in (str.isdigit,str.isupper,str.isalpha,str.isspace))
        for k in names:
            overlap=[z for z in src[k] if z.start<b and a<z.end]
            same=[z for z in overlap if z.start==a and z.end==b]
            exact=[z for z in same if z.category==c.category]
            f.extend([bool(overlap),bool(same),bool(exact),max((z.confidence for z in exact),default=0.),
                      any(z.category==c.category for z in overlap),
                      max(((min(b,z.end)-max(a,z.start))/(max(b,z.end)-min(a,z.start)) for z in overlap),default=0.)])
        matrix.append(f)
    width=9+len(TYPES)+6*len(names)
    basic=np.asarray(matrix,dtype=np.float32).reshape(-1,width)
    ctx=np.column_stack([basic,np.stack([d['vectors'][c.start,c.end] for c in hits])]) if hits and 'joint' in names else basic
    return dict(hits=hits,basic=basic,context=ctx)

def mask(n,spans):
    m=np.zeros(n,dtype=bool)
    for a,b,*_ in spans:
        if not 0<=a<b<=n: raise ValueError('Invalid span')
        m[a:b]=True
    return m

def metrics(docs,preds):
    totals=Counter()
    policies={}
    for d,hits in zip(docs,preds,strict=True):
        row=d['row']
        gold=row['gold']
        n=len(row['text'])
        found={(c.start,c.end,c.category or 'UNKNOWN') for c in hits}
        truth={(a,b,k) for a,b,k,_ in gold}
        g=mask(n,gold)
        pred=mask(n,found)
        base=mask(n,[(c.start,c.end) for c in d['src']['v1']])
        totals.update(tp=int((g&pred).sum()),gold=int(g.sum()),predicted=int(pred.sum()),
                      typed_tp=len(found&truth),typed_gold=len(truth),typed_predicted=len(found))
        for policy in {z[3] for z in gold}:
            items=[z for z in gold if z[3]==policy]
            m=mask(n,items)
            p=policies.setdefault(str(policy),Counter())
            p.update(gold=int(m.sum()),covered=int((m&pred).sum()),lost_vs_v1=int((m&base&~pred).sum()),
                     gained_vs_v1=int((m&pred&~base).sum()),mentions=len(items),
                     full=sum(int(pred[a:b].all()) for a,b,_,_ in items),
                     exact=sum((a,b,k) in found for a,b,k,_ in items))
    def prf(prefix):
        t,g,p=[totals[prefix+k] for k in ('tp','gold','predicted')]
        return dict(tp=t,fp=p-t,fn=g-t,precision=t/p if p else 0.,recall=t/g if g else 0.,
                    f1=2*t/(g+p) if g+p else 0.,f2=5*t/(4*g+p) if 4*g+p else 0.)
    return dict(character=prf(''),typed=prf('typed_'),policy=policies)

def predict(model,kind,features):
    X=features['context' if kind=='context' else 'basic']
    if not len(X):return []
    y=model.predict_proba(X)[:,1] if kind=='exact' else model.predict(X)
    if not np.isfinite(y).all(): raise ValueError('Nonfinite output')
    return np.clip(y,0,1).tolist()

def batch(model,kind,fs):
    col='context' if kind=='context' else 'basic'
    lengths=[len(f['hits']) for f in fs]
    if not sum(lengths):return [[] for f in fs]
    arr=np.vstack([f[col] for f in fs if len(f['hits'])])
    values=predict(model,kind,{col:arr})
    return np.split(np.array(values),np.cumsum(lengths)[:-1])

def proposal(d):
    # Only new characters can change union coverage. Reuse the frozen compact streams.
    f=features(d,pools['compact'])
    base=mask(len(d['row']['text']),[(c.start,c.end) for c in d['src']['v1']])
    hits=[]; X=[]
    for c,v in zip(f['hits'],f['basic'],strict=True):
        added=~base[c.start:c.end]
        if not added.any():continue
        hits.append(c)
        X.append(np.r_[v,np.log1p(added.sum()),added.mean(),added[0],added[-1]])
    return dict(hits=hits,basic=np.asarray(X,dtype=np.float32),base=base)

def train_new(docs):
    X=[];y=[];weights=[]
    for d in docs:
        f=d['f']
        truth=mask(len(d['row']['text']),d['row']['gold'])
        for c,x in zip(f['hits'],f['basic'],strict=True):
            a,b=c.start,c.end
            new=~f['base'][a:b]
            X.append(x)
            y.append(float(truth[a:b][new].mean()))
            weights.append(float(np.sqrt(new.sum())))
    if not X:raise ValueError('No new evidence to fit')
    return ExtraTreesRegressor(n_estimators=128,min_samples_leaf=5,random_state=seed,n_jobs=2).fit(X,y,sample_weight=weights)

def predict_new(model,docs):
    return batch(model,'graded',[d['f'] for d in docs])

def compare(docs,values,mode,t):
    predictions=[]
    unprotected=0
    for d,ys in zip(docs,values,strict=True):
        f=d['f']
        hits=list(d['src']['v1'])
        for c,y in zip(f['hits'],ys,strict=True):
            if y<t or (mode=='separate' and f['base'][c.start:c.end].any()):continue
            hits.append(c)
        pred=mask(len(f['base']),[(c.start,c.end) for c in hits])
        unprotected+=int((f['base']&~pred).sum())
        predictions.append(hits)
    if unprotected:raise ValueError("v1 preservation invariant failed")
    r=metrics(docs,predictions)
    r['baseline_positions_lost']=unprotected
    return r

def evaluate_modes(groups,values,mode,t):
    return {k:compare(docs,values[k],mode,t) for k,docs in groups.items()}

def main():
    points=json.loads((root/'results/detection-study.json').read_text())['frozen_operating_points']
    heads={}
    for k in streams[3:]:
        with np.load(root/'artifacts'/(k+'.npz'),allow_pickle=False) as state:
            heads[k]=dict(state)
    rows={k:list(load(root/'assets',k,n)[0]) for k,n in counts.items()}
    blocked={fingerprint(r) for k in test for r in rows[k]}
    report=dict(seed=seed,sklearn=sklearn.__version__,splits={},trials={},
      scope='Exploratory compact verifier on previously exposed cohorts. Frozen upstream heads. Development texts deduplicated by normalized hash against tests and each other. Subject overlap unknown.',
      method='Extra Trees predicts sensitive fraction of positions outside v1, weighted by square root of added length. All original v1 spans retained. Overlapping candidates allowed in extend, excluded in separate. Typed scores describe candidate sets. Character scores describe coverage after union.',
      selection='Three document folds within each dev corpus. Maximize average pooled out-of-fold character F1 across corpora with neither corpus below v1. Ties favor baseline then higher threshold. Refit on all dev before evaluation.',
      warning='Predictions can overlap. No production replacement or redaction operations. Extra coverage may include false positives.')
    data={}
    for k in dev+test:
        docs=[]
        for row in rows[k]:
            h=fingerprint(row)
            if k in dev and h in blocked:continue
            if k in dev:blocked.add(h)
            d=prepare(row,k,heads,points)
            d['f']=proposal(d)
            del d['vectors']
            docs.append(d)
        if (k in test and len(docs)!=counts[k]) or len(docs)<6:raise ValueError('Insufficient documents '+k)
        docs.sort(key=lambda d:sha256((str(seed)+fingerprint(d['row'])).encode()).digest())
        data[k]=docs
        report['splits'][k]=len(docs)
        print(k,len(docs))
    devdata={k:data[k] for k in dev}
    oof={k:[None]*len(data[k]) for k in dev}
    for fold in range(3):
        fit=[d for k in dev for i,d in enumerate(data[k]) if i%3!=fold]
        model=train_new(fit)
        for k in dev:
            oof[k][fold::3]=predict_new(model,data[k][fold::3])
        print('Completed development fold',fold+1)
    def baseline(groups):
        return {k:metrics(ds,[d['src']['v1'] for d in ds]) for k,ds in groups.items()}
    prior=baseline(devdata)
    report['development_v1']=prior
    def score(res):return sum(v['character']['f1'] for v in res.values())/len(res)
    evaluate={'v1':('extend',2.)}
    for mode in ('separate','extend'):
        best=(score(prior),2.)
        for t in (.2,.35,.5,.65,.8,.95):
            r=evaluate_modes(devdata,oof,mode,t)
            report['trials'][mode+'_'+str(t)]=r
            if all(r[k]['character']['f1']>=prior[k]['character']['f1'] for k in dev):
                best=max(best,(score(r),t))
        evaluate[mode]=(mode,best[1])
    evaluate['extend_all']=('extend',0.)
    report['thresholds']={k:(t if t<=1 else 'v1 fallback') for k,(_,t) in evaluate.items()}
    print('Locked thresholds',report['thresholds'])
    model=train_new(data[dev[0]]+data[dev[1]])
    tests={k:data[k] for k in test}
    vals={k:predict_new(model,ds) for k,ds in tests.items()}
    out=report['evaluation']={name:evaluate_modes(tests,vals,mode,t) for name,(mode,t) in evaluate.items()}
    print('Cohort / method / F1 / extra TP / extra FP / direct gained / direct lost')
    for k in test:
        base=out['v1'][k]['character']
        for name,r in out.items():
            a=r[k]['character'];p=r[k]['policy']['DIRECT']
            print(k,name,f"{a['f1']:.2%}",a['tp']-base['tp'],a['fp']-base['fp'],p['gained_vs_v1'],p['lost_vs_v1'])
    payload=json.dumps(report,allow_nan=False,indent=2)
    fd,path=mkstemp(prefix='veil-74b2-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as out:out.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
