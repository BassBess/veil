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
"""Replay on previously exposed dev, test and challenge cohorts. No fitting or reserved data."""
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
def main():
    report=dict(run=run,scope='Exploratory, previously seen cohorts. Primary size 224, sensitivity check 448. Fixed bias -1.25. Extension admits whole BIOES spans touching at least one v1 character. No chaining. Matching seed pairs. Unfiltered candidate unions, no learned verifier. Full means every character covered. Exact requires a single correctly typed candidate. Deltas count gains and losses separately.',cohorts={})
    for cohort,count in [('tab-dev',18),('spia-dev',24),('tab-test',32),('spia-test',24),('challenge',16)]:
        rows,_=load(root/'assets',cohort,count)
        if len(rows)!=count:raise ValueError('Incomplete cohort')
        docs=[];base=[]
        for row in rows:
            hits,_,_,ok=detector(cache,'v1',row)
            if not ok:raise ValueError('Missing cached v1 evidence')
            base.append({(int(c.start),int(c.end),category_projection(c.category,cohort,False) or 'UNKNOWN') for c in hits})
            docs.append((row,*representations(cache,row)[:2]))
        out=report['cohorts'][cohort]=dict(v1=summarize(docs,base),seeds={})
        print(cohort,'v1 complete direct',out['v1']['counts']['DIRECT_full'],'/',out['v1']['counts']['DIRECT_total'])
        for sd in seeds:
            runs=out['seeds'][sd]={}
            unions={}
            for size in sizes:
                streams=[]
                for kind in ('joint','bioes-context'):
                    path=folder/f'{size}-{kind}-capped-{sd}.npz'
                    with np.load(path,allow_pickle=False) as z:
                        record=json.loads(str(z['record_json'].item()))
                        head={k:z[k] for k in z.files if k!='record_json'}
                    if (record['tab'],record['kind'],record['seed'],record['arm'])!=(size,kind,sd,'capped'):raise ValueError('Checkpoint metadata mismatch')
                    preds=[]
                    for row,off,x in docs:
                        logits=joint_scores(head,x)[0] if kind=='joint' else scores(head,token_features(x,True))
                        hits=structured(row['text'],off,logits,-1.25)
                        preds.append({(int(c.start),int(c.end),category_projection(c.category,cohort,True) or 'UNKNOWN') for c in hits})
                    if cohort.endswith('-dev'):
                        c=summarize(docs,preds)['counts'];orig=record['development'][cohort]['counts']
                        if (c['tp'],c['fp']+c['tp'],c['typed_tp'],c['typed_pred'],c['DIRECT_full'])!=(orig['tp'],orig['pred'],orig['exact'],orig['typed_pred'],orig['DIRECT_full']):
                            raise ValueError('C3 replay differs: '+path.name+' '+cohort)
                    streams.append(preds)
                j,b=streams
                joint=[v|a for v,a in zip(base,j)]
                full=[v|z for v,z in zip(joint,b)]
                ext=[]
                for v,a,z in zip(base,joint,b):
                    extra={p for p in z if any(p[0]<q[1] and q[0]<p[1] for q in v)}
                    ext.append(a|extra)
                variants={'semantic_pair':[a|z for a,z in zip(j,b)],'v1_joint':joint,
                          'v1_bioes':[v|z for v,z in zip(base,b)],'extend':ext,'all':full}
                runs[size]={}
                for name,sets in variants.items():
                    if name!='semantic_pair' and any(v-p for v,p in zip(base,sets)):
                        raise ValueError('Baseline predictions lost')
                    stats=summarize(docs,sets)
                    stats['vs_v1']=delta(docs,base,sets)
                    stats['vs_joint_with_v1']=delta(docs,joint,sets)
                    stats['missing_vs_full']=delta(docs,sets,full)
                    runs[size][name]=stats
                if size==224:
                    print(sd,'joint+v1 / extension / all  (F1, complete direct, false positive characters)')
                    for name in ('v1_joint','extend','all'):
                        m=runs[size][name];c=m['counts']
                        print(name,f"{m['f1']:.2%}",c['DIRECT_full'],c['fp'])
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,path=tempfile.mkstemp(prefix='veil-74c5-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Development replay matched. Aggregate report',path)
if __name__=='__main__':main()
PY
