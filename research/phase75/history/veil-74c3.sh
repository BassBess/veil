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
"""Veil 7.4C3 development-only scaling study."""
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

import time,fcntl,gc,inspect,sys
import learning,study
from prepare import feature_path
import evaluation.semantic_cohorts as semantic_cohorts
import evaluation.semantic_models as semantic_models
frozen='bbaacd8d40ca3cb6c4101c1e5c7bd8543d28d48ebadea0a4e18c227a6bd20a68'
stages={48:104991,112:222389,224:436264,448:841121}
spia_n=4936
cap=20998
kinds=('joint','bioes-context')
seeds=(7302026,7302027,7302028)
def digest(b):return hashlib.sha256(b).hexdigest()
def read_inputs():
    blob=(cache/'veil-74c2/split.json').read_bytes()
    if digest(blob)!=frozen:raise ValueError('Different 7.4C2 split manifest')
    split=json.loads(blob)
    dev={};train=[];sizes={};seen=set();hasher=hashlib.sha256()
    for k,n in [('tab-dev',18),('spia-dev',24),('tab-train',448),('spia-train',72)]:
        docs,src=load(root/'assets',k,n)
        if len(docs)!=n or src!=split['sources'][k]:raise ValueError('Source changed: '+k)
        if k.endswith('train'):
            if [digest(d['text'].encode()) for d in docs]!=split['ordered_text_sha256'][k.split('-')[0]+'_pool']:
                raise ValueError('Split order mismatch')
            train.append(docs)
        else:dev[k]=[]
        for d in docs:
            h=key(d)
            if h in seen:raise ValueError('Duplicate normalized text in training/development inputs')
            seen.add(h)
            off,x,_=representations(cache,d)
            if not len(x) or x.shape!=(len(off),384) or not np.isfinite(x).all():raise ValueError('Invalid embeddings')
            hasher.update(h);hasher.update(off.tobytes());hasher.update(x.tobytes())
            sizes[h]=len(x)
            if k in dev:dev[k].append((d,off,x))
    return train,dev,sizes,hasher.hexdigest()

def matrix(train,sizes,n,kind,arm,seed):
    t,s=train[0][:n],train[1]
    docs=[a[i] for i in range(max(len(t),len(s))) for a in (t,s) if i<len(a)]
    total=sum(sizes[key(r)] for r in docs)
    if total!=stages[n] or sum(sizes[key(r)] for r in s)!=spia_n:raise ValueError('C2 token count mismatch')
    flags=np.concatenate([np.full(sizes[key(d)],any(d is v for v in s)) for d in docs])
    idx=np.arange(total)
    if arm=='capped':
        rng=np.random.default_rng(seed)
        idx=np.r_[rng.choice(np.flatnonzero(~flags),total-cap,replace=False),
                  rng.choice(np.flatnonzero(flags),cap,replace=True)]
        rng.shuffle(idx)
    # Fill destination directly, never materializing both full model designs.
    order=np.argsort(idx)
    origin=idx[order]
    X=np.empty((total,384 if kind=='joint' else 768),np.float32)
    Y=np.empty(total,np.int64);P=np.empty_like(Y)
    cursor=0
    for row in docs:
        off,x,_=representations(cache,row)
        policy,tags=project(off,row['gold'])
        end=cursor+len(off)
        left,right=np.searchsorted(origin,[cursor,end])
        dst=order[left:right];source=origin[left:right]-cursor
        X[dst]=token_features(x,kind!='joint')[source]
        P[dst]=policy[source];Y[dst]=tags[source]
        cursor=end
    if cursor!=total:raise ValueError('Changed cache')
    return X,P,Y,dict(tokens=total,spia_draws=int(flags[idx].sum()),distinct_spia_tokens=int(np.unique(idx[flags[idx]]).size),distinct_tab_tokens=int(np.unique(idx[~flags[idx]]).size))

def checkpoint(path,head,row):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            np.savez(stream,**head,record_json=np.array(json.dumps(row,allow_nan=False)))
            stream.flush();os.fsync(stream.fileno())
        os.link(tmp,path)
    finally:os.unlink(tmp)

def one(path,train,dev,sizes,n,kind,arm,seed,bias):
    if path.exists():
        with np.load(path,allow_pickle=False) as z:
            for k in z.files:
                if k!='record_json' and not np.isfinite(z[k]).all():raise ValueError('Invalid checkpoint')
            return json.loads(str(z['record_json'].item()))
    t0=time.monotonic()
    X,P,Y,meta=matrix(train,sizes,n,kind,arm,seed)
    if kind=='joint':head,_=fit_joint(X,P,Y,seed)
    else:head,_=fit(X,Y,1+4*len(TYPES),seed)
    del X,P,Y
    if not all(np.isfinite(v).all() for v in head.values()):raise ValueError('Nonfinite head')
    results={k:evaluate(ds,kind,head,bias,k) for k,ds in dev.items()}
    row=dict(tab=n,spia=72,kind=kind,arm=arm,seed=seed,training=meta,development=results,seconds=time.monotonic()-t0)
    checkpoint(path,head,row)
    return row

def main():
    print('Validating C2 partition and embeddings...',flush=True)
    train,dev,sizes,inputs=read_inputs()
    pts=json.loads((root/'results/detection-study.json').read_text())['frozen_operating_points']
    bias={k:pts[k] for k in kinds}
    sources=[digest(Path(m.__file__).read_bytes()) for m in (learning,study,semantic_cohorts,semantic_models)]
    cfg=dict(revision='74c3-v1',split=frozen,inputs=inputs,numpy=np.__version__,code=sources,thresholds=bias,stages=stages,seeds=seeds,cap=cap)
    runid=digest(json.dumps(cfg,sort_keys=True).encode())[:16]
    folder=cache/'veil-74c3'/runid
    folder.mkdir(parents=True,mode=0o700,exist_ok=True)
    lock=(folder/'lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    runs=[];summary={}
    jobs=[(n,k,a,s) for n in stages for k in kinds for a in ('natural','capped') for s in seeds]
    print('Checkpoint folder',folder)
    for j,(n,k,a,s) in enumerate(jobs,1):
        path=folder/f'{n}-{k}-{a}-{s}.npz'
        action='resume' if path.exists() else 'fit'
        print(f'[{j}/{len(jobs)}] {action} TAB={n} {k} {a} seed={s}',flush=True)
        r=one(path,train,dev,sizes,n,k,a,s,bias[k])
        runs.append(r)
        gc.collect()
        if s==seeds[-1]:
            label=f'{n}/{k}/{a}'
            summary[label]={}
            for cohort in dev:
                values=[v['development'][cohort] for v in runs[-len(seeds):]]
                out={}
                for metric in ('f1','precision','recall','typed_f1','direct','quasi','DIRECT_full','QUASI_full'):
                    v=[x.get(metric,x['counts'].get(metric)) for x in values]
                    out[metric]=dict(mean=float(np.mean(v)),low=min(v),high=max(v))
                summary[label][cohort]=out
                print(cohort,'mean F1 %.2f%% typed %.2f%% direct recall %.2f%%'%(100*out['f1']['mean'],100*out['typed_f1']['mean'],100*out['direct']['mean']))
    report=dict(config=cfg,run_id=runid,runs=runs,summary=summary,
        scope='Exploratory dev only. No test or reserve scoring. Frozen points, default head recipes. Natural uses all tokens. Capped replaces TAB draws with SPIA sampling with replacement at equal within-stage token budget. Larger stages also increase optimization steps. Seed ranges are not confidence intervals.')
    payload=json.dumps(report,allow_nan=False,indent=2)
    fd,path=tempfile.mkstemp(prefix='veil-74c3-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
