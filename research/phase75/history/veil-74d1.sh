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
"""Phase 7.4D1. Challenge-only retrospective diagnostic. No fitting."""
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

from study import detector
run='31a758941b2a92c7'
folder=cache/'veil-74c3'/run
seeds=(7302026,7302027,7302028)
sizes=(224,448)
def summarize(docs,preds):
    c=Counter()
    for (row,_,_),hits in zip(docs,preds,strict=True):
        n=len(row['text'])
        p=mask(n,hits);g=mask(n,row['gold'])
        truth={(a,b,k) for a,b,k,_ in row['gold']}
        c.update(tp=int((g&p).sum()),fp=int((p&~g).sum()),fn=int((g&~p).sum()),
                 typed_tp=len(hits&truth),typed_pred=len(hits),typed_gold=len(truth))
        for kind in ('DIRECT','QUASI','INDIRECT'):
            items=[s for s in row['gold'] if s[3]==kind]
            m=mask(n,items)
            c[kind+'_gold']+=int(m.sum())
            c[kind+'_tp']+=int((m&p).sum())
            c[kind+'_total']+=len(items)
            c[kind+'_full']+=sum(int(p[a:b].all()) for a,b,*_ in items)
            c[kind+'_exact']+=sum((a,b,k) in hits for a,b,k,_ in items)
    return dict(counts=c,f1=2*c['tp']/max(1,2*c['tp']+c['fp']+c['fn']),
                typed_f1=2*c['typed_tp']/max(1,c['typed_gold']+c['typed_pred']))
def delta(docs,old,new):
    c=Counter()
    for (row,_,_),a,b in zip(docs,old,new,strict=True):
        n=len(row['text']);x=mask(n,a);y=mask(n,b);g=mask(n,row['gold'])
        c.update(extra_fp=int((y&~x&~g).sum()),removed_fp=int((x&~y&~g).sum()))
        for kind in ('DIRECT','QUASI','INDIRECT'):
            items=[s for s in row['gold'] if s[3]==kind]
            m=mask(n,items)
            for label,u,v in [('gained',x,y),('lost',y,x)]:
                c[kind+'_chars_'+label]+=int((m&v&~u).sum())
                c[kind+'_full_'+label]+=sum(int(v[i:j].all() and not u[i:j].all()) for i,j,*_ in items)
                c[kind+'_exact_'+label]+=sum((i,j,k) in (b if label=='gained' else a) and (i,j,k) not in (a if label=='gained' else b) for i,j,k,_ in items)
    return c
import learning
def details(docs,preds):
    out=summarize(docs,preds)
    langs={}
    for (row,_,_),hits in zip(docs,preds,strict=True):
        n=len(row['text'])
        p=mask(n,hits)
        g=mask(n,row['gold'])
        l=langs.setdefault(row['language'],Counter())
        l.update(docs=1,fp=int((p&~g).sum()))
        for a,b,_,policy in row['gold']:
            if policy!='INDIRECT':continue
            l.update(mentions=1,chars=b-a,covered=int(p[a:b].sum()),touched=int(p[a:b].any()),
                     full=int(p[a:b].all()),exact_bounds=int(any(x==a and y==b for x,y,_ in hits)))
    out['languages']=langs
    out['touched']=sum(l['touched'] for l in langs.values())
    out['exact_indirect_bounds']=sum(l['exact_bounds'] for l in langs.values())
    return out

def read(kind,size=None,sd=None):
    path=root/'artifacts'/(kind+'.npz') if size is None else folder/f'{size}-{kind}-capped-{sd}.npz'
    with np.load(path,allow_pickle=False) as f:
        if size is not None:
            r=json.loads(str(f['record_json'].item()))
            if (r['tab'],r['kind'],r['arm'],r['seed'])!=(size,kind,'capped',sd):raise ValueError('Wrong head')
        return {k:f[k] for k in f.files if k!='record_json'}

def main():
    rows,_=load(root/'assets','challenge',16)
    if len(rows)!=16:raise ValueError('Challenge size changed')
    docs=[];base=[]
    for row in rows:
        h,_,_,ok=detector(cache,'v1',row)
        if not ok:raise ValueError('Missing v1')
        base.append({(int(c.start),int(c.end),category_projection(c.category,'challenge',False) or 'UNKNOWN') for c in h})
        docs.append((row,*representations(cache,row)[:2]))
    budgets=(50,75,100,150,250,360)
    report=dict(scope='Retrospective 16-document challenge only. No fitting. Budget points maximize indirect character coverage under the given total FP cap on the same exposed examples. Compare actual FP too. Not validation or deployment settings.',
                labels=list(learning.TYPES),policies=list(learning.POLICIES),
                projected={k:category_projection(k,'challenge',True) for k in learning.TYPES},
                v1=details(docs,base),results={})
    def replay(size=None,sd=None):
        logits=[]
        for kind in ('joint','bioes-context'):
            h=read(kind,size,sd)
            logits.append([joint_scores(h,x)[0] if kind=='joint' else scores(h,token_features(x,True)) for _,_,x in docs])
        curve=[];fixed={}
        for step in range(-32,9):
            bias=step/4
            streams=[]
            for values in logits:
                stream=[]
                for (row,off,_),v in zip(docs,values):
                    hits=structured(row['text'],off,v,bias)
                    stream.append({(int(c.start),int(c.end),category_projection(c.category,'challenge',True) or 'UNKNOWN') for c in hits})
                streams.append(stream)
            j,b=streams
            u=[x|y|z for x,y,z in zip(base,j,b)]
            summary=details(docs,u)
            c=summary['counts']
            curve.append(dict(bias=bias,fp=c['fp'],covered=c['INDIRECT_tp'],full=c['INDIRECT_full'],touched=summary['touched'],exact_bounds=summary['exact_indirect_bounds']))
            if bias==-1.25:
                fixed=dict(all=summary,joint_v1=details(docs,[x|y for x,y in zip(base,j)]),bioes_v1=details(docs,[x|y for x,y in zip(base,b)]))
        matched={t:max((v for v in curve if v['fp']<=t),key=lambda v:(v['covered'],-v['fp']),default=None) for t in budgets}
        return dict(fixed=fixed,curve=curve,budgets=matched)
    for size,sd in [(None,None)]+[(n,s) for n in (48,112,224,448) for s in seeds]:
        key='original' if size is None else f'{size}/{sd}'
        q=report['results'][key]=replay(size,sd)
        c=q['fixed']['all']['counts']
        print(key,'indirect',c['INDIRECT_tp'],'FP',c['fp'],'at <=100 and <=360 FP',*[q['budgets'][t]['covered'] if q['budgets'][t] else '-' for t in (100,360)])
    old=report['results']['original']['fixed']['all']['counts']
    report['previous_reference_matches']=(old['INDIRECT_gold'],old['INDIRECT_tp'],old['fp'],old['DIRECT_tp'])==(530,197,360,116)
    print('Previous reference matches',report['previous_reference_matches'])
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,path=tempfile.mkstemp(prefix='veil-74d1-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
