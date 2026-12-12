"""C2-compatible development ablation. Uses existing projected gold, not the official scorer."""
import json, tempfile, os
from pathlib import Path
import numpy as np
from c3_reference import read_inputs, representations, cache, mask, frozen
from mask_head import fit, predict

def main():
    tab_spia,dev,_,digest=read_inputs()
    folder=Path(tempfile.mkdtemp(prefix='phase75-',dir=cache))
    print('Private work directory',folder)
    def read(d):
        off,x,_=representations(cache,d)
        return x,off,len(d['text']),[d['gold']]
    results=[]
    for which,docs in [('tab',tab_spia[0]),('mixed',tab_spia[0]+tab_spia[1])]:
        for weight in [1,5,10]:
            print('Fitting',which,weight,flush=True)
            head=fit(docs,read,weight=weight)
            np.savez(folder/f'{which}-{weight}.npz',coef=head[0],intercept=head[1])
            for name,rows in dev.items():
                for t in [-2,-1,0,1,2]:
                    tp=fp=fn=full=total=0
                    for row,off,x in rows:
                        text=row['text']
                        g=mask(len(text),row['gold'])
                        p=mask(len(text),predict(head,x,off,text,t))
                        tp+=int((p&g).sum())
                        fp+=int((p&~g).sum())
                        fn+=int((~p&g).sum())
                        for a,b,_,policy in row['gold']:
                            if policy=='DIRECT':
                                total+=1
                                full+=int(p[a:b].all())
                    results.append(dict(training=which,weight=weight,cohort=name,logit_cutoff=t,
                        tp=tp,fp=fp,fn=fn,character_f1=2*tp/max(1,2*tp+fp+fn),
                        direct_full_mentions=full,direct_mentions=total))
            tmp=folder/'report.tmp'
            tmp.write_text(json.dumps(dict(scope='projected development only',split=frozen,
                inputs=digest,results=results),indent=2))
            os.replace(tmp,folder/'report.json')
    print('Development only',folder/'report.json')
if __name__=='__main__':
    main()
