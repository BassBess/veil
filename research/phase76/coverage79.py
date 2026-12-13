"""Aggregate-only accounting of cached Tracer coverage under the language-pack pipeline."""
import sys,json,hashlib
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path.cwd()/'engines/python'))
from veil_engine.components import algorithms,Capability
from veil_engine.pipeline import run_detection
from veil_engine.preview_profiles import LocalDetector,review_business_numbers
from veil_engine.local_only import offline
from veil_engine.default_recipe import profile_template
from veil_engine.language_pack import KEY

def mask(items):
    return {j for item in items for j in range(item['start'],item['end'])}

def run():
    offline()
    base=Path.home()/'.cache/veil-76-screen/multilingual78/3dc37a994a86af6b/040d8a3b7d285a4d'
    payload=(base/'docs.json').read_bytes()
    if hashlib.sha256(payload).hexdigest()!='040d8a3b7d285a4d07dc0aee6ab84e93f86db169e86babe5ac2fd0bf068562d3':
        raise ValueError('Unexpected benchmark cache')
    docs=json.loads(payload)
    cached=json.loads((base/'tracer.json').read_bytes())
    assert cached['complete']
    for lang in ('en','fr','es'):
        counts=Counter()
        reg=algorithms()
        model=LocalDetector('accurate',lambda text,check:rows)
        model.source=KEY
        reg.register(KEY,'Tracer',model,Capability.DETECT,languages=(lang,))
        profile=profile_template([])
        profile.update(name='Tracer',languages=[lang],steps=[dict(component=k,capability=c) for k,c in [
            (KEY,'span_detection'),('contextual-regions','candidate_generation'),
            ('contextual-linear','contextual_classification'),('taxonomy-aware','detection_fusion'),
            ('veil-ranking','entity_ranking')]])
        for i,d in enumerate(docs):
            if d['split']!='test' or d['l']!=lang:continue
            rows=cached['rows'][str(i)]['spans']
            raw={j for a,b,_ in rows for j in range(a,b)}
            text=d['t']
            hits=run_detection(text,None,lang,registry=reg,profile=profile)['detections']
            if lang=='en':hits=review_business_numbers(text,hits)
            auto=mask([x for x in hits if not x.get('requires_review')])
            all_hits=mask(hits)
            counts['docs']+=1
            for a,b,k in d['g']:
                full=set(range(a,b))
                if full<=raw and not full<=auto:
                    counts['review_covers' if full<=all_hits else 'still_incomplete']+=1
                    counts['loss_'+k]+=1
                if full<=auto and not full<=raw:counts['gained']+=1
        assert counts['docs']==80
        print('Tracer coverage audit',lang,dict(counts),flush=True)
if __name__=='__main__':
    run()
