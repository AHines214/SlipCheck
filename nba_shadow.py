"""Offline NBA shadow evaluation. Run beside moneyline.py with NumPy installed.
Hypothesis: nonlinear adjustment of team strength and form improves both Brier
score and log loss over raw probabilities and simple logistic calibration.
"""
import csv, sqlite3
from pathlib import Path
from unittest.mock import patch
import numpy as np
import moneyline as ml


def samples():
    db = sqlite3.connect(":memory:")
    db.executescript("""
    create table results(league,day,away,home,away_pts,home_pts);
    create index by_day on results(day);
    create index by_home on results(home,day);
    create index by_away on results(away,day);
    create table schedule(lg,day,away,home);
    """)
    with Path(ml.__file__).with_name("scores.csv").open() as f:
        games = sorted((r["day"],r["away"],r["home"],int(r["away_pts"]),
                        int(r["home_pts"]),int(r["season"])) for r in csv.DictReader(f)
                       if r["league"]=="NBA" and int(r["season"])<=2026)
    ml._SRS_CACHE.clear()
    # Scores have no historical injury snapshots. Disable for every arm.
    with patch.object(ml,"injury_impact",return_value=(0,[],'')):
        for day,a,h,ap,hp,year in games:
            db.execute("insert into schedule values('NBA',?,?,?)",(day,a,h))
            t,u = [ml._team_profile(db,"NBA",team,day) for team in (h,a)]
            if t and u and min(t["games"],u["games"])>=10:
                info=dict(league="NBA",team=h,name=h,opponent=a,side="over")
                report,_=ml.analyze_moneyline(db,info,day)
                yield [year,int(hp>ap),report["model"]["prob"],
                       *(t[k]-u[k] for k in ("w_margin","w_wr","l10_wr","rest"))]
            db.execute("insert into results values('NBA',?,?,?,?,?)",(day,a,h,ap,hp))
    db.close()
    ml._SRS_CACHE.clear()


def sigmoid(z):
    return 1/(1+np.exp(-np.clip(z,-30,30)))


def fit(x,y):
    # Full batch cross entropy, fixed seed and training schedule.
    w=np.random.default_rng(42).normal(0,.25,(x.shape[1],8))
    v=np.zeros(8)
    b=np.zeros(8)
    c=0.
    for _ in range(500):
        hidden=np.tanh(x@w+b)
        e=(sigmoid(hidden@v+c)-y)/len(y)
        g=np.outer(e,v)*(1-hidden**2)
        w-=.08*(x.T@g+.002*w)
        b-=.08*g.sum(0)
        v-=.08*(hidden.T@e+.002*v)
        c-=.08*e.sum()
    return w,v,b,c


def evaluate(data):
    year,y,p=data[:,:3].T
    train=year<=2023
    z=np.log(p/(1-p))
    x=np.column_stack((z,data[:,3:]))
    mean,std=x[train].mean(0),x[train].std(0)
    x=(x-mean)/std
    w,v,b,c=fit(x[train],y[train])
    design=np.column_stack((np.ones(len(y)),z))
    beta=np.zeros(2)
    for _ in range(500):
        beta-=.08*design[train].T@(sigmoid(design[train]@beta)-y[train])/train.sum()
    print("Training games",train.sum())
    # Fixed before inspecting 2026. Favor the simpler development winner.
    logistic = sigmoid(design@beta)
    neural = sigmoid(np.tanh(x@w+b)@v+c)
    blend = 0.75 * logistic + 0.25 * neural
    for season in [2024,2025,2026]:
        idx=year==season
        if not idx.any():
            continue
        print(season,idx.sum(),"Brier / log loss")
        for name,q in [("SlipCheck",p),("Logistic",logistic),
                       ("MLP",neural), ("Blend",blend)]:
            print(name,round(((q-y)**2)[idx].mean(),6),
                  round(-np.where(y,np.log(q),np.log1p(-q))[idx].mean(),6))


if __name__=="__main__":
    evaluate(np.array(list(samples())))
