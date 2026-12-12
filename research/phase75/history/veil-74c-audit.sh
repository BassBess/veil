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
"""Offline inventory. No training, cache writes, text exports or new inference."""
import hashlib,json,os,tempfile,unicodedata
from pathlib import Path
from collections import Counter
import numpy as np
from veil_engine.local_only import offline
offline()
from evaluation.semantic_cohorts import load
from prepare import PROTOCOL,feature_path,path_for

root=Path('research/phase7')
cache=root/'private-cache'
assets=root/'assets'
protocol=json.loads(Path(PROTOCOL).read_text())
def key(row):
    value=' '.join(unicodedata.normalize('NFKC',row['text']).casefold().split())
    return hashlib.sha256(value.encode()).digest()

def probe(row):
    text=row['text']
    feat=feature_path(cache,text,'-complete')
    outcome=Counter(documents=1)
    try:
        with np.load(feat,allow_pickle=False) as f:
            offsets,x=f['offsets'],f['features']
            if not (x.ndim==2 and len(x)>0 and offsets.shape==(len(x),2) and np.isfinite(x).all()):
                raise ValueError('shape')
            outcome.update(embeddings=1,tokens=len(x),embedding_bytes=int(x.nbytes))
    except FileNotFoundError:outcome['embedding_missing']+=1
    except Exception as e:outcome['embedding_error_'+type(e).__name__]+=1
    try:
        with np.load(path_for(cache,'v1',row['language']+'\n'+text),allow_pickle=False) as f:
            spans=f['spans']
            if any(len(s)!=3 or not 0<=int(s[0])<int(s[1])<=len(text) for s in spans):
                raise ValueError('span')
            float(f['ms'])
            outcome['v1']+=1
    except FileNotFoundError:outcome['v1_missing']+=1
    except Exception as e:outcome['v1_error_'+type(e).__name__]+=1
    if outcome['v1'] and outcome['embeddings']:outcome['both']+=1
    for _,_,_,policy in row['gold']:
        outcome['mentions_'+str(policy)]+=1
    return outcome

def main():
    excluded=set()
    reference=dict(protocol.get('development',{}))
    reference.update({'tab-dev':18,'spia-dev':24,'tab-test':32,'spia-test':24,'challenge':16})
    for cohort,count in reference.items():
        rows,_=load(assets,cohort,count)
        excluded.update(map(key,rows))
    report=dict(method='Current loader order and protocol 80 percent head split inferred from study.py. No historical membership guarantee. Normalized text dedup only. Extra means outside current protocol training slice, not certified unseen. Both means complete embeddings and v1 cache pass basic checks. No subjects checked.',reference_counts=reference,corpora={})
    old=set()
    for cohort in ('tab-train','spia-train'):
        n=protocol['train'][cohort]
        rows,_=load(assets,cohort,n)
        old.update(map(key,rows))
    seen=set()
    for cohort in ('tab-train','spia-train'):
        n=protocol['train'][cohort]
        rows,_=load(assets,cohort,n)
        rows=list(rows)
        slot=report['corpora'][cohort]=dict(requested=n,loaded=len(rows),excluded=Counter(),groups={})
        expanded=rows
        for limit in sorted({max(n+1,112),max(n+1,256),max(n+1,512)}):
            try:
                more,_=load(assets,cohort,limit)
                more=list(more)
                if len(more)>=len(expanded):expanded=more
            except Exception as e:
                slot.setdefault('larger_request_errors',{})[limit]=type(e).__name__
        slot['largest_returned']=len(expanded)
        slot['prefix_matches']=list(map(key,rows))==list(map(key,expanded[:len(rows)]))
        groups=slot['groups']
        for i,row in enumerate(rows+expanded):
            h=key(row)
            extra=i>=len(rows)
            if extra and h in old:continue
            if h in excluded:
                slot['excluded']['dev_or_test_overlap']+=1
                continue
            if h in seen:
                slot['excluded']['duplicate']+=1
                continue
            seen.add(h)
            group='extra' if extra else ('head_partition' if i<int(.8*len(rows)) else 'original_verifier_partition')
            groups.setdefault(group,Counter()).update(probe(row))
        print(cohort,'largest returned',len(expanded),'excluded',dict(slot['excluded']))
        for group,g in groups.items():
            print(group,'docs',g['documents'],'embeddings',g['embeddings'],'v1',g['v1'],'both',g['both'])
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,name=tempfile.mkstemp(prefix='veil-74c-audit-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',name)
if __name__=='__main__':main()
PY
