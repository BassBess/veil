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
"""Offline MiniLM preparation, preserving the original cache and training partitions."""
import os,json,time,shutil,hashlib,unicodedata,tempfile,fcntl
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from veil_engine.local_only import offline
offline()
from prepare import feature_path,encode,WINDOW,path_for
from evaluation.semantic_models import Encoder,REVISIONS
from evaluation.semantic_cohorts import load

root=Path('research/phase7')
assets=root/'assets'
cache=root/'private-cache'
state=cache/'veil-74c2'
def sha(t):return hashlib.sha256(t.encode()).hexdigest()
def norm(r):return sha(' '.join(unicodedata.normalize('NFKC',r['text']).casefold().split()))
def raw(r):return sha(r['text'])

def groups(rows):
    # Mirror the loader's transitive links among all aligned SPIA records.
    parent={}
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    byid={}
    with (assets/'spia/entity_panorama_151.jsonl').open(encoding='utf8') as f:
        for line in f:
            item=json.loads(line)
            if any(item['text'][m['start_offset']:m['end_offset']]!=m['span_text'] for m in item['entities'] if m['identifier_type']!='NO_MASK'):continue
            meta=item['metadata'];p=meta['provenance']
            a=('family',p['content_type'],p['content_pair_index'])
            b=('profile',sha(json.dumps(p['profile'],sort_keys=True)))
            for x in (a,b):parent.setdefault(x,x)
            parent[find(a)]=find(b)
            byid[meta['data_id']]=a
    return [find(byid[r['official_id']]) for r in rows]

def validate(path,expected):
    with np.load(path,allow_pickle=False) as f:
        a,x=f['offsets'],f['features']
        if not (len(a) and a.dtype==np.int32 and np.array_equal(a,expected) and x.shape==(len(a),384)
                and x.dtype==np.float16 and np.isfinite(x).all() and 0<=float(f['ms'])<float('inf')):
            raise ValueError('Cache validation failed at '+str(path)+' (no overwrite)')
        return len(a)

def publish(path,write,check):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.partial')
    try:
        with os.fdopen(fd,'wb') as f:
            write(f);f.flush();os.fsync(f.fileno())
        check(tmp)
        os.link(tmp,path) # never replace an existing file
    finally:os.unlink(tmp)

def manifest(path,data):
    blob=json.dumps(data,sort_keys=True,indent=2).encode()
    if path.exists():
        if path.read_bytes()!=blob:raise ValueError('Frozen split differs. Existing files preserved.')
    else:publish(path,lambda f:f.write(blob),lambda _:None)
    return hashlib.sha256(blob).hexdigest()

def main():
    state.mkdir(parents=True,mode=0o700,exist_ok=True)
    lock=(state/'run.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    sizes={'tab-train':512,'spia-train':92,'tab-dev':18,'spia-dev':24,'tab-test':32,'spia-test':24,'challenge':16}
    rows={};sources={}
    for k,n in sizes.items():
        rows[k],sources[k]=load(assets,k,n)
        if len(rows[k])!=n:raise ValueError('Unexpected cohort size '+k)
    tab,spia=rows['tab-train'],rows['spia-train']
    for k,n in [('tab-train',48),('spia-train',72)]:
        if list(map(raw,rows[k][:n]))!=list(map(raw,load(assets,k,n)[0])):raise ValueError('Changed ordering')
    used={norm(r) for k,rs in rows.items() if not k.endswith('-train') for r in rs}
    for r in tab+spia:
        if norm(r) in used:raise ValueError('Training duplicate or split overlap')
        used.add(norm(r))
    parts={'tab_pool':tab[:448],'spia_pool':spia[:72],'tab_reserved':tab[448:],'spia_quarantine':spia[72:]}
    components=groups(spia+rows['spia-dev']+rows['spia-test'])
    if set(components[:92])&set(components[92:]):raise ValueError('SPIA cross-partition component')
    shared=sum(c in set(components[:72]) for c in components[72:92])
    revision=REVISIONS['minilm']
    split=dict(sources=sources,revision=revision,window=WINDOW,ordered_text_sha256={k:list(map(raw,v)) for k,v in parts.items()})
    split_hash=manifest(state/'split.json',split)
    report=dict(split_sha256=split_hash,revision=revision,window=WINDOW,partitions={k:len(v) for k,v in parts.items()},
                spia_quarantined_linked_to_pool=shared,prior_cache_indicators={},
                note='Indicators are measured at start of this run. Cache presence does not prove training and absence does not prove independence. Reserved and quarantined rows never encoded here. No testing or fitting.')
    for k in ('tab_reserved','spia_quarantine'):
        rs=parts[k]
        report['prior_cache_indicators'][k]={
           'complete':sum(feature_path(cache,r['text'],'-complete').exists() for r in rs),
           'legacy':sum(feature_path(cache,r['text'],'').exists() for r in rs),
           'v1':sum(path_for(cache,'v1',r['language']+'\n'+r['text']).exists() for r in rs)}
    print('Partitions',report['partitions'],'SPIA linked to pool',shared,'of 20')
    print('Reserved cache indicators',report['prior_cache_indicators'])
    enc=Encoder(assets,'minilm',2,legacy_tokenizer=False)
    pool=parts['tab_pool']+parts['spia_pool']
    pending=[];totals=Counter();by_stage=Counter()
    def offsets(text):
        return np.asarray([(a,b) for a,b in enc.tokenizer.encode(text,add_special_tokens=False).offsets if 0<=a<b<=len(text)],dtype=np.int32).reshape(-1,2)
    for i,r in enumerate(pool):
        text=r['text'];path=feature_path(cache,text,'-complete')
        expected=offsets(text)
        n=len(expected)
        if not n:raise ValueError('Empty encoding')
        if path.exists():
            validate(path,expected);totals['reused']+=1
        else:pending.append((i,n))
        by_stage['spia' if i>=448 else 'tab_1_48' if i<48 else 'tab_49_112' if i<112 else 'tab_113_224' if i<224 else 'tab_225_448']+=n
        totals['tokens']+=n
    need=sum(n*776+4096 for _,n in pending)
    print('Validated',totals['reused'],'pending',len(pending),'estimated additional MiB',round(need/2**20,1))
    if pending and shutil.disk_usage(cache).free<need+2**30:raise OSError('Insufficient disk space including 1 GiB margin')
    start=time.monotonic();done=0;target=sum(n for _,n in pending)
    for j,(i,n) in enumerate(pending,1):
        text=pool[i]['text'];path=feature_path(cache,text,'-complete')
        before=time.monotonic()
        a,x=encode(enc,text)
        ms=(time.monotonic()-before)*1000
        expected=offsets(text)
        publish(path,lambda f:np.savez(f,offsets=a,features=x,ms=ms),lambda tmp:validate(tmp,expected))
        done+=n;totals['created']+=1
        totals['new_bytes']+=path.stat().st_size
        elapsed=time.monotonic()-start
        if j==1 or j%5==0 or j==len(pending):
            print(f'{j}/{len(pending)} new | {done}/{target} tokens | elapsed {elapsed/60:.1f} min | estimated remaining {elapsed*(target-done)/done/60:.1f} min',flush=True)
    if totals['created']+totals['reused']!=520:raise RuntimeError('Incomplete')
    report.update(totals=totals,tokens_by_stage=by_stage,encoding_wall_seconds=time.monotonic()-start)
    fd,path=tempfile.mkstemp(prefix='veil-74c2-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as out:json.dump(report,out,indent=2)
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
