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
"""Veil 7.4B. Exploratory verifier training and evaluation on cached public research data."""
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
    for name in streams[:3]:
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

def targets(d,hits):
    gold=d['row']['gold']
    typed={(a,b,k) for a,b,k,_ in gold}
    m=mask(len(d['row']['text']),gold)
    for c in hits:
        a,b=c.start,c.end
        exact=int((a,b,c.category) in typed)
        purity=m[a:b].mean()
        iou=max(((min(b,y)-max(a,x))/(max(b,y)-min(a,x)) for x,y,k in typed
                 if k==c.category and x<b and a<y),default=0.)
        yield exact,.75*purity+.25*iou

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

def rank(results):
    return sum(.8*r['character']['f1']+.2*r['typed']['f1'] for r in results.values())/len(results)

def losses(results):
    return sum(r['policy'].get('DIRECT',{}).get('lost_vs_v1',0) for r in results.values())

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

def decode(d,f,values,mode,threshold):
    # learning.select subtracts .20 from the confidence when computing utility.
    if mode=='union':return f['hits']
    hits=[replace(c,confidence=.20+s-threshold) for c,s in zip(f['hits'],values,strict=True) if s>threshold]
    if mode=='independent':return hits
    return select(hits,d['src']['v1'] if mode=='add' else ())

def main():
    points=json.loads((root/'results/detection-study.json').read_text())['frozen_operating_points']
    heads={}
    for k in streams[3:]:
        with np.load(root/'artifacts'/(k+'.npz'),allow_pickle=False) as state:
            heads[k]=dict(state)
    rows={k:list(load(root/'assets',k,n)[0]) for k,n in counts.items()}
    blocked={fingerprint(r) for k in test for r in rows[k]}
    report=dict(seed=seed,sklearn=sklearn.__version__,numpy=np.__version__,splits={},models={},
      scope='Exploratory frozen heads. Prior evaluations exposed these cohorts. Normalized duplicate dev texts removed against test and other dev rows. No near-duplicate or subject-level guarantee.',
      protocol='Seeded hash order per dev corpus, every third document held for calibration. Selection maximizes equal-corpus mean of 80% character F1 and 20% typed F1, subject to zero loss of v1-covered DIRECT characters on calibration. V1 fallback wins ties. Test labels used after selection only.',
      targets='Exact typed logistic. Trees and contextual ridge use 75% sensitive fraction plus 25% best same-type IoU. Context adds pooled frozen embeddings. No test refit.',
      metrics='Micro character positions and unique typed spans. Policy full counts gold mentions completely covered by any union. Lost and gained compare individual characters with v1. Add locks all v1 spans. Independent permits overlap. Disjoint uses weighted interval selection.',
      pools=pools,thresholds=thresholds,points={k:points[k] for k in heads})
    data={}
    for k in dev+test:
        docs=[]
        omitted=Counter()
        for row in rows[k]:
            h=fingerprint(row)
            if k in dev and h in blocked:
                omitted['duplicate']+=1
                continue
            try: d=prepare(row,k,heads,points)
            except FileNotFoundError as exc:
                if k in test: raise
                omitted['missing_'+(str(exc) if str(exc) in streams else 'embeddings')]+=1
                continue
            if k in dev: blocked.add(h)
            docs.append(d)
        if k in test:
            if len(docs)!=counts[k]: raise ValueError('Incomplete evaluation cohort '+k)
            data[k]=docs
        else:
            if len(docs)<6: raise ValueError(f'Insufficient dev cache for {k}: {len(docs)} usable, {omitted}')
            docs.sort(key=lambda d:sha256((str(seed)+fingerprint(d['row'])).encode()).digest())
            data[k]=docs[::3]
            data[k+'-fit']=[d for i,d in enumerate(docs) if i%3]
        report['splits'][k]=dict(loaded=len(rows[k]),omitted=omitted,fit=len(docs)-len(data[k]),calibration_or_test=len(data[k]))
        print(k,report['splits'][k])
    train=sum([data[k+'-fit'] for k in dev],[])
    base=lambda keys:{k:metrics(data[k],[d['src']['v1'] for d in data[k]]) for k in keys}
    calbase=base(dev)
    report['calibration_v1']=calbase
    best=rank(calbase)
    winner='v1'
    configs={}
    for pool,names in pools.items():
        print('Fitting',pool,flush=True)
        fit=[features(d,names) for d in train]
        cal={k:[features(d,names) for d in data[k]] for k in dev}
        labels=np.array([pair for d,f in zip(train,fit) for pair in targets(d,f['hits'])])
        if len(labels)==0 or len(np.unique(labels[:,0]))!=2: raise ValueError('Insufficient exact training labels for '+pool)
        report.setdefault('fit_counts',{})[pool]=dict(candidates=len(labels),exact=int(labels[:,0].sum()))
        models={'exact':make_pipeline(StandardScaler(),LogisticRegression(C=.3,max_iter=1000)),
                'graded':ExtraTreesRegressor(n_estimators=96,min_samples_leaf=5,random_state=seed,n_jobs=2)}
        if 'joint' in names:models['context']=make_pipeline(StandardScaler(),Ridge(alpha=300.))
        for kind,model in models.items():
            col='context' if kind=='context' else 'basic'
            X=np.vstack([f[col] for f in fit if len(f['hits'])])
            model.fit(X,labels[:,0 if kind=='exact' else 1])
            values={k:batch(model,kind,cal[k]) for k in dev}
            modes=['independent','disjoint']
            if 'v1' in names and len(names)>1:modes.append('add')
            for mode in modes:
                trials=[]
                for threshold in thresholds:
                    res={k:metrics(data[k],[decode(d,f,v,mode,threshold) for d,f,v in zip(data[k],cal[k],values[k],strict=True)]) for k in dev}
                    trials.append((losses(res)==0,rank(res),threshold,res))
                safe,score,threshold,res=max(trials,key=lambda z:z[:3])
                name='/'.join([pool,kind,mode])
                configs[name]=(pool,kind,mode,threshold,model)
                report['models'][name]=dict(calibration=res,eligible=safe,score=score,threshold=threshold)
                if safe and score>best:
                    best,winner=score,name
    report['locked_choice']=winner
    print('Locked before evaluation:',winner)
    evaluation={'v1':base(test)}
    for pool,names in pools.items():
        for k in test:
            docs=data[k]
            fs=[features(d,names) for d in docs]
            evaluation.setdefault(pool+'/union',{})[k]=metrics(docs,[f['hits'] for f in fs])
            predictions={}
            for name,(p,kind,mode,t,model) in configs.items():
                if p!=pool:continue
                if kind not in predictions: predictions[kind]=batch(model,kind,fs)
                evaluation.setdefault(name,{})[k]=metrics(docs,[decode(d,f,y,mode,t) for d,f,y in zip(docs,fs,predictions[kind],strict=True)])
    report['evaluation']=evaluation
    print('Cohort | v1 F1 | locked F1 | typed F1 | direct characters lost vs v1')
    for k,r in evaluation[winner].items():
        print(k,*(f'{v:.2%}' for v in (evaluation['v1'][k]['character']['f1'],r['character']['f1'],r['typed']['f1'])),r['policy']['DIRECT']['lost_vs_v1'])
    if losses(evaluation[winner]): print('WARNING: previously covered direct characters were lost. Do not promote.')
    payload=json.dumps(report,allow_nan=False,indent=2)
    fd,path=mkstemp(prefix='veil-74b-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as out:out.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
