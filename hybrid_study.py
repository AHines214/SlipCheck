"""Offline pregame study. Run prepare, components, and evaluate in order."""
import json
import sqlite3
import sys
import datetime as dt
from collections import defaultdict, deque
from pathlib import Path
import numpy as np

import forecast_lab as lab
from precision_fit import logistic, sigmoid, paired
from precision_shadow import WEIGHTS
from precision_study import OUT, replay

END="2026-12-27"
META="2026-09-01"
TEST="2026-11-22"


def prepare(db,lg,stat):
    import xgboost as xgb
    path=OUT/(stat+".json")
    if not path.exists() or "--rebuild" in sys.argv:
        path.write_text(json.dumps(list(replay(db,lg,stat,END))))
    rows=json.loads(path.read_text())
    days=np.array([r[0] for r in rows])
    x=np.array([r[4] for r in rows])
    y=np.array([r[5] for r in rows])
    train=days<'2025-09-01'
    m=json.loads(db.execute("SELECT weights FROM lab_models WHERE version='form-v1' AND lg=? AND stat=?",(lg,stat)).fetchone()[0])
    z=((x[:,:9]-m['center'])/m['scale']).clip(-4,4)
    net=sigmoid(np.tanh(z@m['w']+m['b'])@m['v']+m['c'])
    linear=logistic(x,y,train)
    tree=xgb.train(dict(objective="binary:logistic",max_depth=3,eta=.06,min_child_weight=40,reg_lambda=8,nthread=2,seed=42),
                   xgb.DMatrix(x[train],label=y[train],nthread=2),num_boost_round=90)
    boosted=tree.predict(xgb.DMatrix(x,nthread=2))
    names=list(lab.FEATURES)+["line","projected_load","load_sd","last_load","recent_usage",
        "avg_usage","recent_start","avg_start","load_adjusted_gap","stat_sd","last5_hit","trend"]
    attribution=tree.predict(xgb.DMatrix(x[days>=TEST],nthread=2),pred_contribs=True)
    importance=np.abs(attribution[:,:-1]).mean(0)
    (OUT/(stat+"-shap.json")).write_text(json.dumps(dict(zip(names,importance.tolist()))))
    p=np.c_[net,linear,boosted]
    # Freeze all three base estimates before the second-stage fit.
    np.savez(OUT/(stat+"-base.npz"),p=p,days=days,y=y,x=x)
    print(stat,"base ready",flush=True)


def markets():
    for lg,stats in lab.MARKETS.items():
        for stat in stats:
            yield lg,stat


if __name__=="__main__" and sys.argv[1]=="prepare":
    OUT.mkdir(exist_ok=True)
    db=sqlite3.connect("file:history.sqlite?mode=ro",uri=True)
    for lg,stat in markets():
        prepare(db,lg,stat)


def graph_predictions(db,lg,stat):
    import hybrid_graph as graph
    index=graph.build(db,lg,stat,END)
    rows=json.loads((OUT/(stat+'.json')).read_text())
    g=np.array([index.get((day,pid),(0.,)*len(graph.NAMES)) for day,pid,*_ in rows])
    base=np.load(OUT/(stat+"-base.npz"))
    x=np.column_stack((base["x"],g))
    days=base['days']
    net=lab.train(list(zip(days,x,base['y'])))
    z=((x-net['center'])/net['scale']).clip(-4,4)
    prob=sigmoid(np.tanh(z@net['w']+net['b'])@net['v']+net['c'])
    np.savez(OUT/(stat+"-graph.npz"),prob=prob,features=g)
    print(stat,"graph",g.shape,flush=True)


def prior_rows(db,lg,stat):
    """Snapshot the same player histories used to compute each line."""
    assert stat in lab.MARKETS[lg]
    col="targets" if lg=="NFL" else ("tpa" if stat=="triples" else "fga")
    schedule={}
    for day,a,h,start in db.execute("SELECT day,away,home,start FROM schedule WHERE lg=?",(lg,)):
        if start:
            schedule[day,a,h]=schedule[day,h,a]=(lab.stamp(start)-dt.timedelta(hours=1)).isoformat()
    observed=defaultdict(lambda:deque(maxlen=20))
    for day,club,opp,pid,name,v,load,usage,starter in db.execute(f"""SELECT day,club,opponent,pid,name,{stat},load,{col},starter
          FROM box WHERE lg=? AND day<? AND load>0 AND {stat} IS NOT NULL ORDER BY day,club,pid""",(lg,END)):
        h=observed[pid]
        if h and h[-1][0]>=day:
            continue
        if day>=META:
            yield (day,pid),club,opp,name,schedule.get((day,club,opp)),list(h)
        h.append((day,club,v,load,usage or 0,starter or 0))


def contextual(db,lg,stat):
    import context_feed
    from hybrid_sim import simulate
    rows=json.loads((OUT/(stat+'.json')).read_text())
    items={(r[0],r[1]):r for r in rows if r[0]>=META}
    data={}
    for key,club,opp,name,cut,hist in prior_rows(db,lg,stat):
        if key not in items:
            continue
        day,pid=key
        assert len(hist)>=12 and hist[-1][0]<day and opp==items[key][2]
        ctx=context_feed.lookup(db,day,club,opp,pid,name,cut) if cut and lg=="NBA" else {}
        if lg=="NFL":
            info=db.execute("SELECT day,note FROM availability WHERE lg=? AND club=? AND day<? ORDER BY day DESC LIMIT 1",
                            (lg,club,day)).fetchone()
            if info and (dt.date.fromisoformat(day)-dt.date.fromisoformat(info[0])).days<=2:
                ctx=dict(injury_known=1,injury_out=sum(map(int,lab.re.findall(r"(\d+) (?:out|doubtful|injured reserve)",info[1].lower()))))
        sims={}
        for label,prefixes in [('none',()),('inj',('injury_',)),('ref',('ref_',)),('both',('ref_','injury_'))]:
            sub={k:v for k,v in ctx.items() if k.startswith(prefixes)}
            sims[label]=simulate(hist,items[key][3],lg,stat,sub,42)
        data[key]=(ctx,sims)
    aligned=[data[k] for k in items]
    (OUT/(stat+"-context.json")).write_text(json.dumps(aligned))
    print(stat,"context",len(aligned),flush=True)


if __name__=="__main__" and sys.argv[1] in ("graph","context"):
    db=sqlite3.connect("file:history.sqlite?mode=ro",uri=True)
    for lg,stat in markets():
        (graph_predictions if sys.argv[1]=="graph" else contextual)(db,lg,stat)


# Fixed before examining the results. All adjustments shrink toward the
# established blend. Refit on the early window after removing each group.
VARIANTS=("reference","full","no_injuries","no_refs","no_context","no_interactions",
          "no_graph","no_scenarios","no_neural","no_trees","no_linear")


def logit(p):
    p=np.clip(p,.01,.99)
    return np.log(p/(1-p))


def adjust(p,x,y,fit):
    """Offset regression, ridge prior on standardized deviations from blend-v1."""
    scale=x[fit].std(axis=0)
    valid=scale>1e-6
    z=((x[:,valid]-x[fit][:,valid].mean(0))/scale[valid]).clip(-3,3)
    z=np.c_[np.ones(len(p)),z]
    a=z[fit]
    offset=logit(p)
    b=np.zeros(z.shape[1])
    reg=np.eye(len(b))*600
    for _ in range(8):
        q=sigmoid(offset[fit]+a@b)
        b-=np.linalg.solve(a.T@(a*(q*(1-q))[:,None])+reg,a.T@(q-y[fit])+reg@b)
    return sigmoid(offset+z@b)


def variants(stat,base,y,x,g,graph,context,sim,fit):
    result={}
    for variant in VARIANTS:
        w=np.array(WEIGHTS[stat],float)
        for k,drop in enumerate(("no_neural","no_linear","no_trees")):
            if variant==drop:
                w[k]=0
        ref=base@(w/w.sum())
        if variant=="reference":
            result[variant]=ref
            continue
        inj=variant not in ("no_injuries","no_context")
        refs=variant not in ("no_refs","no_context")
        cols=[]
        if variant!="no_graph":
            cols.extend(g.T)
            if variant!="no_neural":
                cols.append(graph-ref)
        if variant!="no_scenarios":
            key=("both" if refs else "inj") if inj else ("ref" if refs else "none")
            cols.append(sim[key]-ref)
        if inj:
            cols.extend(v for k,v in sorted(context.items()) if k.startswith("injury_"))
        if refs:
            cols.extend(v for k,v in sorted(context.items()) if k.startswith("ref_"))
        if variant!="no_interactions":
            out=context.get("injury_out",np.zeros(len(y)))
            foul=context.get("ref_foul_z",np.zeros(len(y)))
            if inj:
                cols.extend([out*x[:,3],out*x[:,8]])
            if refs:
                cols.append(foul*x[:,13])
            if inj and refs:
                cols.append(out*foul)
        result[variant]=adjust(ref,np.column_stack(cols),y,fit)
    return result


def summarize(day,y,variants):
    report={}
    for k,p in variants.items():
        err=(p-y)**2
        diff=err-(variants["reference"]-y)**2
        report[k]=dict(brier=round(float(err.mean()),6),
            delta=round(float(diff.mean()),6),ci=paired(day,diff),
            logloss=round(float(-np.where(y,np.log(p),np.log1p(-p)).mean()),6),
            accuracy=round(float(np.mean((p>=.5)==y)),5))
    # Brier loss contrast. Negative means the pair helped more than the sum
    # of the individual gains when added to the same no-context stack.
    both,inj,ref,neither=[(variants[k]-y)**2 for k in ("full","no_refs","no_injuries","no_context")]
    for label,diff in (("joint_vs_none",both-neither),
                       ("interaction_contrast",both-inj-ref+neither)):
        report[label]=dict(delta=round(float(diff.mean()),6),ci=paired(day,diff))
    return report


def evaluate():
    combined=[]
    report={}
    for lg,stat in markets():
        a=np.load(OUT/(stat+"-base.npz"))
        graph=np.load(OUT/(stat+"-graph.npz"))
        rows=json.loads((OUT/(stat+"-context.json")).read_text())
        ctx={k:np.array([r[0].get(k,0.) for r in rows],float) for k in set().union(*(r[0] for r in rows))}
        sims={k:np.array([r[1][k] for r in rows]) for k in rows[0][1]}
        recent=a['days']>=META
        days=a['days'][recent]
        y=a['y'][recent]
        fit=days<TEST
        assert len(rows)==len(y)
        pred=variants(stat,a["p"][recent],y,a["x"][recent],graph['features'][recent],
                      graph['prob'][recent],ctx,sims,fit)
        test=~fit
        preds={k:v[test] for k,v in pred.items()}
        combined.append((days[test],y[test],preds))
        importance=json.loads((OUT/(stat+"-shap.json")).read_text())
        report[stat]=dict(top_tree_shap=sorted(importance,key=importance.get,reverse=True)[:4],fit=int(fit.sum()),n=int(test.sum()),dates=len(set(days[test])),
            coverage={k:[int(v[fit].sum()),int(v[test].sum())] for k,v in ctx.items() if k.endswith("_known")},
            metrics=summarize(days[test],y[test],preds))
        print(stat,report[stat]["coverage"],report[stat]["metrics"]["full"])
    nba=[r for (lg,_),r in zip(markets(),combined) if lg=="NBA"]
    nd,ny=[np.concatenate([r[i] for r in nba]) for i in (0,1)]
    report["NBA"]=dict(n=len(nd),dates=len(set(nd)),metrics=summarize(nd,ny,
        {k:np.concatenate([r[2][k] for r in nba]) for k in VARIANTS}))
    day=np.concatenate([r[0] for r in combined])
    y=np.concatenate([r[1] for r in combined])
    pooled={k:np.concatenate([r[2][k] for r in combined]) for k in VARIANTS}
    report["overall"]=dict(n=len(day),dates=len(set(day)),metrics=summarize(day,y,pooled))
    print(report["overall"]["metrics"]["full"])
    (OUT/"ablation.json").write_text(json.dumps(report,indent=2,sort_keys=True))


if __name__=="__main__" and sys.argv[1]=="evaluate":
    evaluate()
