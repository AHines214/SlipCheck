"""Scheduled research only. No serving code imports NumPy or XGBoost."""
import datetime as dt
import json
import sqlite3
import numpy as np
import xgboost as xgb
import forecast_lab as lab
from precision_study import replay, features
from precision_fit import logistic

VERSION = "blend-v1"
# Fixed on 2025-09 through 2026-06. Columns: form-v1, ridge logistic, boosted.
WEIGHTS = {"pts": (0,.75,.25), "reb": (0,.6,.4), "ast": (0,.8,.2),
           "triples": (.1,.7,.2), "recyd": (.4,.2,.4)}


def extra(db,lg,stat,pid,day,line):
    assert stat in lab.MARKETS[lg]
    col="targets" if lg=="NFL" else ("tpa" if stat=="triples" else "fga")
    rows=db.execute(f"""SELECT day,club,{stat},load,coalesce({col},0),coalesce(starter,0)
            FROM box WHERE lg=? AND pid=? AND day<? AND load>0 AND {stat} IS NOT NULL
            ORDER BY day DESC LIMIT 20""",(lg,pid,day)).fetchall()
    if len(rows)<12 or lab.math.floor(lab.median([r[2] for r in rows]))+.5!=line:
        return None
    return features(rows[::-1],line)


def run(db):
    db.execute("""CREATE TABLE IF NOT EXISTS shadow_scores(
        lg,stat,day,pid,version,issued,prob,extra,PRIMARY KEY(lg,stat,day,pid,version))""")
    for lg,stats in lab.MARKETS.items():
        for stat in stats:
            pending=[]
            for day,pid,line,start,issued,net,inputs in db.execute("""SELECT day,pid,line,start,issued,candidate,inputs
                  FROM lab_forecasts f WHERE lg=? AND stat=? AND settled IS NULL AND version='form-v1'
                  AND NOT EXISTS(SELECT 1 FROM shadow_scores s WHERE s.lg=f.lg AND s.stat=f.stat
                  AND s.day=f.day AND s.pid=f.pid AND s.version=?)""",(lg,stat,VERSION)):
                now=lab.utc()
                if not dt.timedelta(0)<=now-lab.stamp(issued)<dt.timedelta(minutes=30):
                    continue
                more=extra(db,lg,stat,pid,day,line)
                if more:
                    pending.append((day,pid,start,net,[json.loads(inputs)[k] for k in lab.FEATURES]+more))
            if not pending:
                continue
            rows=list(replay(db,lg,stat,through="2025-09-01"))
            x=np.asarray([r[4] for r in rows]+[r[4] for r in pending])
            y=np.asarray([r[5] for r in rows]+[0]*len(pending))
            train=np.arange(len(x))<len(rows)
            linear=logistic(x,y,train)[~train]
            tree=xgb.train(dict(objective="binary:logistic",max_depth=3,eta=.06,
                min_child_weight=40,reg_lambda=8,nthread=2,seed=42),
                xgb.DMatrix(x[train],label=y[train],nthread=2),num_boost_round=90)
            boosted=tree.predict(xgb.DMatrix(x[~train],nthread=2))
            a,b,c=WEIGHTS[stat]
            for (day,pid,start,net,values),p,q in zip(pending,linear,boosted):
                now=lab.utc()
                if now+dt.timedelta(minutes=15)>=lab.stamp(start):
                    continue
                db.execute("INSERT OR IGNORE INTO shadow_scores VALUES(?,?,?,?,?,?,?,?)",
                           (lg,stat,day,pid,VERSION,now.isoformat(),float(a*net+b*p+c*q),json.dumps(values[9:])))
    print("Shadow scores",db.execute("SELECT count(*) FROM shadow_scores").fetchone()[0])


if __name__=="__main__":
    with sqlite3.connect("history.sqlite") as db:
        run(db)
