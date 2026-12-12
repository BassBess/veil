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
from itertools import combinations
from time import perf_counter
from statistics import median
import hashlib
import json
from pathlib import Path
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import replace
from tempfile import mkstemp
import os
import numpy as np

def optimize(docs, allow_overlap):
    # Maximize pooled 2*TP/(G+P) with integer fractional programming.
    # Each interval extends a previous union to a strictly greater right edge.
    # A nested interval adds nothing, so such a representation always exists.
    G = sum(int(pref[-1]) for pref, spans in docs)
    if not G:
        return None
    num, den = 0, 1
    while True:
        T = P = 0
        for pref, spans in docs:
            ends, states, best = [], [], (0,0,0)
            for a,b in sorted(spans):
                i = bisect_right(ends,a)
                if i:
                    best = max(best, max(states[:i]))
                    del ends[:i], states[:i]
                def extend(old, start):
                    t = old[1] + int(pref[b]-pref[start])
                    n = old[2] + b-start
                    return (2*t*den-num*n,t,n)
                cur = extend(best,a)
                if allow_overlap:
                    for j in range(bisect_left(ends,b)):
                        cur = max(cur, extend(states[j],ends[j]))
                j = bisect_left(ends,b)
                ends.insert(j,b)
                states.insert(j,cur)
            best = max([best]+states)
            T += best[1]
            P += best[2]
        if 2*T*den == num*(G+P):
            return dict(tp=T,predicted=P,gold=G,precision=T/P if P else None,
                        recall=T/G,f1=2*T/(G+P))
        num,den = 2*T,G+P

def mask(n, spans):
    m = np.zeros(n,dtype=bool)
    for a,b,*_ in spans:
        if not 0 <= a < b <= n:
            raise ValueError("Unexpected span bounds")
        m[a:b] = True
    return m

def analyze(rows, names):
    docs, stat, policies = [], Counter(), {}
    for row,streams in rows:
        gold = row["gold"]
        n = len(row["text"])
        g = mask(n,gold)
        pool = {(int(c.start),int(c.end),c.category or "UNKNOWN")
                for name in names for c in streams[name]}
        spans = sorted({(a,b) for a,b,k in pool},key=lambda x:(x[1],x[0]))
        pred = mask(n,spans)
        docs.append((np.cumsum(np.r_[False,g]),spans))
        stat.update(gold=int(g.sum()),covered=int((pred & g).sum()),
                    predicted=int(pred.sum()),typed_candidates=len(pool))
        for policy in {z[3] for z in gold}:
            items = [z for z in gold if z[3]==policy]
            m = mask(n,items)
            s = policies.setdefault(str(policy),Counter())
            s.update(chars=int(m.sum()),covered=int((m & pred).sum()))
            for a,b,k,_ in items:
                s.update(mentions=1,exact=int((a,b,k) in pool),
                         relabel_only=int((a,b) in spans),
                         boundary_only=int(any(x<b and a<y and t==k for x,y,t in pool)),
                         both=int(pred[a:b].any()))
    t,p,g = stat['covered'],stat['predicted'],stat['gold']
    stat['f1'] = 2*t/(p+g) if p+g else None
    stat['precision'] = t/p if p else None
    stat['recall'] = t/g if g else None
    return dict(union=stat,mentions_by_policy=policies,
                best_subset=optimize(docs,True),best_disjoint=optimize(docs,False))

def main():
    from veil_engine.local_only import offline
    offline()
    from evaluation.semantic_cohorts import load
    from evaluation.semantic_bench import summarize
    from learning import scores, token_features, structured, joint_scores, merge_candidates
    from study import representations, detector, category_projection, metrics
    root = Path("research/phase7")
    cache = root/"private-cache"
    prior = json.loads((root/"results/detection-study.json").read_text())
    points = prior["frozen_operating_points"]
    names = ["v1","opf","yalen","joint","bioes-context"]
    heads = {}
    for k in names[3:]:
        with np.load(root/"artifacts"/(k+".npz"),allow_pickle=False) as z:
            heads[k] = dict(z)
    report = dict(scope="Exploratory, complete cases only. Gold used for diagnostics only.",
        units="Local counts use all Python character positions in half-open spans. F1 is micro. Native replay uses Veil metrics.",
        ceilings="best_subset allows overlapping unchanged candidates. best_disjoint forbids overlap. Neither optimizes typed F1.",
        mentions="Counts by policy. exact = typed. relabel_only requires exact bounds. boundary_only requires typed overlap. both requires any overlap. A candidate can support multiple mentions.",
        omissions="Cost estimates sum historical detector ms and shared encoder ms once plus current head replay ms. Excludes loading, fusion and app overhead. No live end-to-end benchmark.",
        operating_points={k:points[k] for k in heads},cohorts={})
    for cohort,count in [('tab-test',32),('spia-test',24),('challenge',16)]:
        rows,checksum = load(root/'assets',cohort,count)
        rows = list(rows)
        missing = Counter()
        complete = []
        times = []
        for row in rows:
            streams = {}
            t = {}
            for k in names[:3]:
                hits,t[k],_,ok = detector(cache,k,row)
                if not ok:
                    missing[k]+=1
                else:
                    streams[k]=hits
            try:
                offsets,x,t["encoder"] = representations(cache,row)
            except FileNotFoundError:
                missing["complete_embeddings"]+=1
                continue
            if len(streams)!=3:
                continue
            for k in heads:
                start=perf_counter()
                logits = (joint_scores(heads[k],x)[0] if k=="joint" else
                          scores(heads[k],token_features(x,True)))
                streams[k]=structured(row["text"],offsets,logits,points[k])
                t[k]=(perf_counter()-start)*1000
            times.append(t)
            for k,hits in streams.items():
                streams[k]=[replace(c,category=category_projection(c.category,cohort,k in heads)) for c in hits]
            complete.append((row,streams))
        out = dict(requested=count,loaded=len(rows),complete=len(complete),missing=missing,source=checksum)
        report["cohorts"][cohort]=out
        print(cohort,len(complete),"/",len(rows),"complete",dict(missing),flush=True)
        if len(complete)!=count or len(rows)!=count:
            raise RuntimeError("Incomplete cohort. No matched comparison available.")
        groups = {"+".join(v):v for size in range(1,6) for v in combinations(names,size)}
        out["groups"]={}
        baseline={"v1":"v1","four":"+".join(names[:4]),"five":"+".join(names)}
        baseline.update({"without_"+k:"+".join(n for n in names if n!=k) for k in names[:4]})
        for key,v in groups.items():
            out["groups"][key]=analyze(complete,v)
        check=[checksum,report["operating_points"],{k:out["groups"][key] for k,key in baseline.items()}]
        digest=hashlib.sha256(json.dumps(check,sort_keys=True).encode()).hexdigest()
        out["matches_previous_seven"]=digest==reference[cohort]
        print("Previous seven groups match:",out["matches_previous_seven"])
        full=out["groups"]["+".join(names)]
        print("Streams | union F1 | oracle F1 | disjoint F1 | direct chars | estimated median ms")
        for key,v in groups.items():
            result=out["groups"][key]
            records=[metrics(row,merge_candidates(*(streams[k] for k in v)),cohort,0.,0,True)
                     for row,streams in complete]
            summary=summarize(records)
            result["native"]={k:summary[k] for k in ("character","typed_exact") if k in summary}
            costs=[sum(float(t[k]) for k in v)+(float(t["encoder"]) if any(k in heads for k in v) else 0.) for t in times]
            result["estimated_ms"]={"median":median(costs),"mean":sum(costs)/len(costs)}
            result["loss_vs_five_pp"]={m:100*(full[m]["f1"]-result[m]["f1"]) for m in ("best_subset","best_disjoint")}
            result["lost_coverage_vs_five"]={pol:{field:full["mentions_by_policy"][pol][field]-a[field] for field in ("covered","exact")} for pol,a in result["mentions_by_policy"].items()}
            direct=result["mentions_by_policy"]["DIRECT"]
            if key in ("v1","v1+joint+bioes-context","+".join(names)):
                print(key,*(f"{result[m]['f1']:.2%}" for m in ("union","best_subset","best_disjoint")),f"{direct['covered']}/{direct['chars']}",round(median(costs),2))
        if not out["matches_previous_seven"]:
            print("WARNING: previous report differs. Investigate before comparing across runs.")
    payload=json.dumps(report,indent=2,default=lambda x:x.item() if isinstance(x,np.generic) else str(x),allow_nan=False)
    fd,path=mkstemp(prefix="veil-74a-",suffix=".json",dir=Path.home()/"Downloads")
    with os.fdopen(fd,"w") as f:
        f.write(payload+"\n")
    print("Report",path)
reference={'tab-test': '65a82bc08e3e61b8bafb719f89168fa384e5d47c42d34a113763e6935e66e356', 'spia-test': 'ae2ebe70b09756aabbf5a717933786d5c0bc417b459290b452e594e9ffb529be', 'challenge': 'c8af7f4b25eecf51c6cd215e0a40cca0fe1ef48ecb1523571f2cac320ce44cda'}
if __name__=="__main__":
    main()
PY
