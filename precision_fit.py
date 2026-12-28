"""Choose convex weights on earlier validation games. Report paired day bootstrap."""
import json
import numpy as np
import xgboost as xgb


def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-32,32)))


def logistic(x,y,train):
    z=(x-x[train].mean(0))/x[train].std(0).clip(.001)
    design=np.c_[np.ones(len(x)),z.clip(-4,4)]
    a=design[train]
    b=np.zeros(a.shape[1])
    penalty=np.eye(len(b))*10
    penalty[0,0]=0
    for _ in range(12):
        p=sigmoid(a@b)
        b-=np.linalg.solve(a.T@(a*(p*(1-p))[:,None])+penalty,a.T@(p-y[train])+penalty@b)
    return sigmoid(design@b)


def blend(p,y):
    weights=np.array([[a,b,20-a-b] for a in range(21) for b in range(21-a)])/20
    residual=p-y[:,None]
    gram=residual.T@residual/len(y)
    return weights[np.argmin(np.sum((weights@gram)*weights,axis=1))]


def paired(day,delta):
    _,idx=np.unique(day,return_inverse=True)
    counts=np.bincount(idx)
    totals=np.bincount(idx,weights=delta)
    draws=np.random.default_rng(42).integers(0,len(counts),(3000,len(counts)))
    estimates=totals[draws].sum(1)/counts[draws].sum(1)
    return np.quantile(estimates,[.025,.975]).round(6).tolist()


def compare(db,out,start):
    groups=[]; sample=[]
    summary={}
    for stat,params in db.execute("SELECT stat,weights FROM lab_models WHERE version='form-v1'"):
        m=json.loads(params)
        records=json.loads((out/(stat+".json")).read_text())
        days=np.array([r[0] for r in records])
        x=np.array([r[4] for r in records])
        y=np.array([r[5] for r in records])
        train=days<'2025-09-01'
        val=(days>='2025-09-01')&(days<'2026-07-01')
        test=days>=start
        z=((x[:,:9]-m['center'])/m['scale']).clip(-4,4)
        net=sigmoid(np.tanh(z@m['w']+m['b'])@m['v']+m['c'])
        linear=logistic(x,y,train)
        tree=xgb.train(dict(objective="binary:logistic",max_depth=3,eta=.06,
            min_child_weight=40,reg_lambda=8,nthread=2,seed=42),
            xgb.DMatrix(x[train],label=y[train],nthread=2),num_boost_round=90)
        boosted=tree.predict(xgb.DMatrix(x,nthread=2))
        p=np.c_[net,linear,boosted]
        w=blend(p[val],y[val])
        pred=p@w
        losses=lambda v:(v-y)**2
        diff=losses(pred)-losses(net)
        stats={k:round(float(losses(v)[test].mean()),6) for k,v in
               [('neural',net),('linear',linear),('tree',boosted),('blend',pred)]}
        stats.update(n=int(test.sum()),weights=w.tolist(),ci=paired(days[test],diff[test]))
        basepath=out/(stat+'-baseline.json')
        if basepath.exists():
            baseline=json.loads(basepath.read_text())
            ix=np.array(list(map(int,baseline.keys())))
            ref=np.array(list(baseline.values()))
            err=(ref-y[ix])**2
            sample.append((days[ix],losses(pred)[ix],err))
            stats.update(ref=round(float(err.mean()),6),sample_blend=round(float(losses(pred)[ix].mean()),6))
        print(stat,stats,flush=True)
        summary[stat]=stats
        groups.append((days[test],diff[test]))
    all_days,all_diff=map(np.concatenate,zip(*groups))
    summary["all"]=dict(n=len(all_days),delta=round(float(all_diff.mean()),6),ci=paired(all_days,all_diff))
    if len(sample)==5:
        dates,alt,base=map(np.concatenate,zip(*sample))
        summary["paired"]=dict(n=len(base),reference=float(base.mean()),ensemble=float(alt.mean()),ci=paired(dates,alt-base))
        print(summary["paired"])
    print(summary["all"])
    (out/"study.json").write_text(json.dumps(summary,indent=2))
