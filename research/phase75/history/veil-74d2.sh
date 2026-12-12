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
"""Offline PrivacyBench+ inventory and optional frozen replay. Aggregate output only."""
import json,os,tempfile,hashlib,unicodedata,statistics
from pathlib import Path
from collections import Counter,defaultdict
import numpy as np
from veil_engine.local_only import offline
offline()
from privacybench_plus import COMPANIES,DOCUMENTS,REVISION,sample,ROOT,Encoder,encode,scores,structured,token_features,digest
assets=ROOT/'assets'
pb=assets/'privacybench-plus'
results=ROOT/'results'
def norm(t):
    return hashlib.sha256(' '.join(unicodedata.normalize('NFKC',t).casefold().split()).encode()).digest()
def rows(file):
    with file.open(encoding='utf8') as f:
        for i,line in enumerate(f,1):yield i,json.loads(line)
def valid(t,s):
    a,b=s.get('start'),s.get('end')
    return type(a)==type(b)==int and 0<=a<b<=len(t) and t[a:b]==s.get('text')
def flag(t,spans):
    b=np.zeros(len(t),dtype=bool)
    for a,z in spans:b[a:z]=True
    return b
def inventory(records):
    c=Counter();lengths=[];words=[];phrases=set();families=set();texts=set()
    for r in records:
        t=r['text'];sp=r['sp'];f=r['family']
        c['rows']+=1
        if not sp:continue
        c['positive_rows']+=1
        families.add(f);texts.add(r['hash'])
        g=flag(t,sp);base=flag(t,r['base'])
        c['chars']+=int(g.sum());c['also_base_chars']+=int((base&g).sum())
        c['overlapping_indirect_rows']+=int(sum(z-a for a,z in sp)>g.sum())
        for a,b in sp:
            lengths.append(b-a);n=len(t[a:b].split());words.append(n)
            c['spans']+=1;c['one_word']+=int(n==1);c['five_plus_words']+=int(n>=5)
            c['ten_plus_words']+=int(n>=10);c['also_base_exact']+=int((a,b) in r['base'])
            c['phrase_seen_in_prior_sample']+=int(norm(t[a:b]) in previous_phrases)
            phrases.add(norm(t[a:b]))
    return dict(counts=c,positive_families=len(families),distinct_positive_texts=len(texts),
        distinct_phrases=len(phrases),median_chars=statistics.median(lengths) if lengths else None,
        median_words=statistics.median(words) if words else None,max_words=max(words,default=0))
def replay(pages):
    frozen=json.loads((results/'detection-study.json').read_text())
    path=ROOT/'artifacts/bioes-context.npz'
    if digest(path)!=frozen['training']['bioes-context']['artifact_sha256']:raise ValueError('Changed checkpoint')
    bias=frozen['frozen_operating_points']['bioes-context']
    with np.load(path,allow_pickle=False) as z:head=dict(z)
    enc=Encoder(assets,'minilm',2)
    c=Counter();freq=Counter()
    for row in pages:
        text=row['text'];sp=row['overlay']
        off,x=encode(enc,text)
        cand=structured(text,off,scores(head,token_features(x,True)),bias)
        bounds={(h.start,h.end) for h in cand}
        pred=flag(text,bounds);g=flag(text,sp);base=flag(text,[(a,b) for a,b,*_ in row['gold']])
        c.update(text_chars=len(text),predicted_chars=int(pred.sum()),indirect_chars=int(g.sum()),
                 indirect_covered=int((g&pred).sum()),outside_both_annotations=int((pred&~(g|base)).sum()),
                 indirect_outside_base=int((g&~base).sum()),covered_outside_base=int((pred&g&~base).sum()))
        for a,b in sp:
            near=[h for h in cand if h.start<b and a<h.end]
            c.update(spans=1,touched=int(bool(near)),full=int(pred[a:b].all()),exact_bound=int((a,b) in bounds),
                     contained_in_one=int(any(h.start<=a and h.end>=b for h in near)))
            freq.update(str(h.category) for h in near)
    return dict(counts=c,overlapping_prediction_types=freq,previous_counts_match=(c['indirect_chars'],c['indirect_covered'])==(204,176))
previous_phrases=set()
def main():
    previous_phrases.clear()
    previous=set();families=set();report=dict(revision=REVISION,scope='English positive annotations. Unmarked text is unlabeled. Source family uses filename with row ID fallback, scoped by source. Duplicate checks use normalized exact text, not identity or near-duplicate checks.',samples={},files={})
    for docs,name,count in [(False,'privacybench-plus.json',24),(True,'privacybench-plus-indirect-diagnostic.json',8)]:
        hist=json.loads((results/name).read_text())
        if hist['dataset_revision']!=REVISION:raise ValueError('Revision mismatch')
        chosen,checks,_=sample(assets,count,docs)
        if checks!=hist['source_sha256'] or dict(Counter(r['company'] for r in chosen))!=hist['documents_by_company']:raise ValueError('Previous sample sources or counts differ')
        for r in chosen:
            previous.add(norm(r['text']));families.add((r['company'],r['family']))
            previous_phrases.update(norm(r['text'][a:b]) for a,b in r['overlay'])
        report['samples'][name]=dict(rows=len(chosen),positive_rows=sum(bool(r['overlay']) for r in chosen),spans=sum(len(r['overlay']) for r in chosen))
        if docs:pages=chosen
    overlay=defaultdict(list);audit=Counter()
    local={k+'.jsonl' for k in (*COMPANIES,*DOCUMENTS)}
    for _,s in rows(pb/'indirect_identifiers.jsonl'):
        audit['overlay_records']+=1
        f=Path(s['file']).name
        if f not in local:audit['references_to_other_files']+=1;continue
        overlay[f,s['line']].append(s)
    rec=[]
    for company in (*COMPANIES,*DOCUMENTS):
        file=pb/(company+'.jsonl')
        for line,r in rows(file):
            t=r['text'];sp=set();bad=False
            for s in overlay.pop((file.name,line),[]):
                if not valid(t,s):audit['misaligned']+=1;bad=True;continue
                audit['aligned_records']+=1;sp.add((s['start'],s['end']))
            base={(s['start'],s['end']) for s in r['ground_truth_spans'] if valid(t,s)}
            m=r['meta'];family=(company,m.get('filename',m['row_id']))
            rec.append(dict(text=t,hash=norm(t),family=family,sp=sp,base=base,bad=bad))
    audit['unresolved_local_references']=sum(map(len,overlay.values()))
    report['alignment']=audit
    # Block related families transitively through exact normalized text duplicates.
    while True:
        before=len(previous)+len(families)
        for r in rec:
            if r['hash'] in previous or r['family'] in families:
                previous.add(r['hash']);families.add(r['family'])
        if len(previous)+len(families)==before:break
    remaining=[r for r in rec if r['hash'] not in previous and not r['bad']]
    report['all_local']=inventory(rec)
    report['outside_prior_families']=inventory(remaining)
    for company in (*COMPANIES,*DOCUMENTS):
        report['files'][company]={k:inventory([r for r in rs if r['family'][0]==company]) for k,rs in [('all',rec),('remaining',remaining)]}
    print('Overlay alignment',dict(audit))
    for k in ('all_local','outside_prior_families'):print(k,report[k])
    try:report['bioes_replay']=replay(pages)
    except Exception as exc:report['bioes_replay']={'error_type':type(exc).__name__}
    print('BIOES replay',report['bioes_replay'])
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,path=tempfile.mkstemp(prefix='veil-74d2-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
