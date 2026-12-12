"""Research candidate for cached MiniLM offsets and embeddings. No network or model downloads."""
import numpy as np
from sklearn.linear_model import SGDClassifier

def checked(offsets,n):
    a=np.asarray(offsets)
    if a.ndim!=2 or a.shape[1]!=2 or a.dtype.kind not in 'iu' or len(a)==0:
        raise ValueError('Expected nonempty integer token offsets')
    start,end=a.T
    if (np.any(start<0) or np.any(end>n) or np.any(end<=start)
            or np.any(start[1:]<start[:-1]) or np.any(end[1:]<end[:-1])):
        raise ValueError('Invalid or unsorted token offsets')
    return start,end

def votes(offsets,n,layers):
    """Fraction of annotators masking any part of a token. Include empty annotator layers."""
    start,end=checked(offsets,n)
    if not layers:
        raise ValueError('No annotation layers')
    y=np.zeros(len(start))
    for layer in layers:
        m=np.zeros(n+1,dtype=np.int64)
        for a,b,*_ in layer:
            if not 0<=a<b<=n:
                raise ValueError('Invalid gold')
            m[a:b]=1
        c=np.cumsum(np.r_[0,m[:-1]])
        y+=c[end]>c[start]
    return y/len(layers)

def design(x):
    x=np.asarray(x,dtype=np.float32)
    if x.ndim!=2 or not len(x) or not np.isfinite(x).all():
        raise ValueError('Invalid representation')
    z=x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8)
    # Local context without wrapping across document boundaries.
    p=np.pad(z,((1,1),(0,0)))
    return np.concatenate((z,(p[:-2]+p[2:])*0.5),axis=1)

def fit(ids,read,weight=5,seed=7302026,epochs=5):
    """read(id) returns embeddings, offsets, text length, list of annotator span lists."""
    ids=list(ids)
    if weight<=0 or not ids or epochs<1:
        raise ValueError('Invalid training recipe')
    rng=np.random.default_rng(seed)
    clf=SGDClassifier(loss='log_loss',alpha=1e-5,average=True,random_state=seed,
                      learning_rate='constant',eta0=0.05,shuffle=False)
    for epoch in range(epochs):
        for i in rng.permutation(len(ids)):
            x,off,n,layers=read(ids[i])
            X=design(x)
            v=votes(off,n,layers)
            if len(v)!=len(X):
                raise ValueError('Offset count mismatch')
            # Split disagreement into weighted positive and negative examples.
            ix=np.r_[np.flatnonzero(v>0),np.flatnonzero(v<1)]
            y=np.r_[np.ones((v>0).sum(),int),np.zeros((v<1).sum(),int)]
            w=np.where(y,weight*v[ix],1-v[ix]).astype(X.dtype)
            j=rng.permutation(len(ix))
            clf.partial_fit(X[ix[j]],y[j],classes=np.array([0,1]),sample_weight=w[j])
    return clf.coef_[0].copy(),float(clf.intercept_[0])

def predict(head,x,off,text,threshold):
    start,end=checked(off,len(text))
    w,b=head
    logits=design(x)@w+b
    if len(start)!=len(logits) or not np.isfinite(logits).all() or not np.isfinite(threshold):
        raise ValueError('Invalid scores')
    out=[]
    for i in np.flatnonzero(logits>=threshold):
        a,b=int(start[i]),int(end[i])
        if out and a<=out[-1][1]:
            out[-1]=(out[-1][0],max(b,out[-1][1]))
        else:
            out.append((a,b))
    return out
