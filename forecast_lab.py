"""Pregame public benchmarks. No request payloads or user IDs enter this module."""
import datetime as dt
import hashlib
import itertools
import json
import math
import os
import re
import sqlite3
from collections import defaultdict, deque
from statistics import fmean as mean, median
from pathlib import Path

import model

def pstdev(values):
    avg = mean(values)
    return math.sqrt(mean((v-avg)**2 for v in values))

MARKETS = {"NBA": ("pts", "reb", "ast", "triples"), "NFL": ("recyd",)}
VERSION = "form-v1"
FEATURES = ("form", "recent", "hit_rate", "workload", "rest_days", "home",
            "matchup", "teammate_minutes_missing", "opportunity_trend")
SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_models(
 lg TEXT, stat TEXT, version TEXT, weights TEXT, active INTEGER DEFAULT 0,
 decision TEXT DEFAULT 'Collecting outcomes', PRIMARY KEY(lg,stat,version));
CREATE TABLE IF NOT EXISTS lab_forecasts(
 lg TEXT, stat TEXT, day TEXT, pid TEXT, name TEXT, team TEXT, opp TEXT,
 start TEXT, issued TEXT, line REAL, baseline REAL, candidate REAL,
 version TEXT, baseline_id TEXT, inputs TEXT, actual REAL, outcome INT, settled TEXT,
 PRIMARY KEY(lg,stat,day,pid));
CREATE TABLE IF NOT EXISTS lab_changes(at TEXT, lg TEXT, stat TEXT, version TEXT, active INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS lab_meta(k TEXT PRIMARY KEY, value TEXT);
"""


def utc():
    return dt.datetime.now(dt.timezone.utc)


def stamp(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def vector(hist, defense, day, team, opp, home, previous, lineup):
    # hist is oldest first, one player and stat. Only completed earlier dates.
    if len(hist) < 12 or hist[-1][1] != team:
        return None
    values = [r[2] for r in hist]
    loads = [r[3] for r in hist]
    opportunities = [r[4] for r in hist]
    if median(values) <= 0 or mean(loads[-5:]) < 10:
        return None
    line = math.floor(median(values)) + .5
    scale = max(1., pstdev(values))
    gap = (dt.date.fromisoformat(day)-dt.date.fromisoformat(hist[-1][0])).days
    if gap <= 0 or gap > 30:
        return None
    missing = sum(v for k,v in previous.items() if k not in lineup)
    return line, [(mean(values)-line)/scale, (mean(values[-3:])-line)/scale,
                  sum(v>line for v in values)/len(values),
                  mean(loads[-3:])/max(1,mean(loads)), min(gap,14), int(home),
                  mean(defense[opp]) if defense[opp] else 0.,
                  missing/max(1,sum(previous.values())),
                  mean(opportunities[-3:])/max(1,mean(opportunities))]


def examples(db, lg, stat, through, fixtures, training_enabled=True):
    """Advance all players together. Update defense and lineups only after the day."""
    assert stat in MARKETS[lg]
    opp_col = "targets" if lg=="NFL" else ("tpa" if stat=="triples" else "fga")
    history = defaultdict(lambda: deque(maxlen=20))
    defense = defaultdict(lambda: deque(maxlen=160))
    prior, latest, names = {}, {}, {}
    rows = db.execute(f"""SELECT day,club,opponent,pid,name,{stat},load,{opp_col}
         FROM box WHERE lg=? AND day<? AND load>0 AND {stat} IS NOT NULL
         ORDER BY day,club,pid""",(lg,through))
    training = []
    for day, group in itertools.groupby(rows,lambda r:r[0]):
        lineups = defaultdict(dict)
        residuals = []
        for _,club,opp,pid,name,value,load,usage in group:
            h = history[pid]
            if h and h[-1][0] >= day:
                continue
            if training_enabled and day >= "2023-09-01" and day < "2026-07-01":
                home = fixtures.get(day, {}).get(club)
                if home is not None:
                    item = vector(h,defense,day,club,opp,home,prior.get(club,{}),latest.get(club,{}))
                    if item:
                        line,x = item
                        training.append((day,x,int(value>line)))
            if len(h)>=8:
                vals=[r[2] for r in h]
                z=(value-mean(vals))/max(1,pstdev(vals))
                residuals.append((opp,max(-3,min(3,z))))
            h.append((day,club,value,load,usage or 0))
            names[pid]=name
            lineups[club][pid]=load
        for opp,z in residuals:
            defense[opp].append(z)
        for club,lineup in lineups.items():
            prior[club],latest[club]=latest.get(club,{}),lineup
    def upcoming(day,team,opp,home):
        for pid in latest.get(team,{}):
            item=vector(history[pid],defense,day,team,opp,home,prior.get(team,{}),latest[team])
            if item:
                yield pid,names[pid],item
    return training, upcoming


def train(rows):
    import numpy as np
    x=np.asarray([r[1] for r in rows])
    y=np.asarray([r[2] for r in rows])
    mask=np.asarray([r[0] < "2025-09-01" for r in rows])
    if mask.sum()<500 or (~mask).sum()<100:
        raise ValueError("Insufficient chronological training or validation history")
    center=x[mask].mean(0)
    scale=x[mask].std(0).clip(.001)
    z=((x-center)/scale).clip(-4,4)
    a=z[mask]
    rng=np.random.default_rng(2026)
    w=rng.normal(0,.15,(a.shape[1],12))
    b=np.zeros(12)
    v=rng.normal(0,.1,12)
    c=0.
    for _ in range(160):
        h=np.tanh(a@w+b)
        e=(1/(1+np.exp(-(h@v+c)))-y[mask])/len(a)
        g=np.outer(e,v)*(1-h*h)
        w-=.25*(a.T@g+.001*w)
        b-=.25*g.sum(0)
        v-=.25*(h.T@e+.001*v)
        c-=.25*e.sum()
    prob=1/(1+np.exp(-(np.tanh(z[~mask]@w+b)@v+c)))
    return dict(center=center.tolist(),scale=scale.tolist(),w=w.tolist(),b=b.tolist(),
                v=v.tolist(),c=float(c),seed=2026,features=FEATURES,train_n=int(mask.sum()),
                validation_n=int((~mask).sum()),validation_brier=float(np.mean((prob-y[~mask])**2)),
                constant_brier=float(np.mean((y[mask].mean()-y[~mask])**2)))


def infer(m,x):
    z=[max(-4,min(4,(v-a)/b)) for v,a,b in zip(x,m["center"],m["scale"])]
    h=[math.tanh(b+sum(z[i]*r[j] for i,r in enumerate(m["w"]))) for j,b in enumerate(m["b"])]
    return 1/(1+math.exp(-(sum(a*b for a,b in zip(h,m["v"]))+m["c"])))


def baseline_id(lg):
    raw=json.dumps(model.load_params(lg),sort_keys=True).encode()
    return hashlib.sha256(raw+Path(model.__file__).read_text(encoding="utf8").encode()).hexdigest()[:12]


def capture(db,now):
    for lg,stats in MARKETS.items():
        schedule=db.execute("SELECT day,away,home,start FROM schedule WHERE lg=? ORDER BY day",(lg,)).fetchall()
        fixtures=defaultdict(dict)
        slate=[]
        for day,away,home,start in schedule:
            fixtures[day].update({away:False,home:True})
            if start and now+dt.timedelta(minutes=30)<stamp(start)<=now+dt.timedelta(hours=24):
                slate.append((day,away,home,start))
        base=baseline_id(lg)
        for stat in stats:
            saved=db.execute("SELECT weights FROM lab_models WHERE lg=? AND stat=? AND version=?",
                             (lg,stat,VERSION)).fetchone()
            if saved and not slate:
                continue
            cutoff=min([d[0] for d in slate] or [now.date().isoformat()])
            rows,upcoming=examples(db,lg,stat,cutoff,fixtures,not saved)
            if saved:
                net=json.loads(saved[0])
            else:
                net=train(rows)
                db.execute("INSERT INTO lab_models(lg,stat,version,weights) VALUES(?,?,?,?)",
                           (lg,stat,VERSION,json.dumps(net)))
                print(lg,stat,net["train_n"],net["validation_n"],net["validation_brier"],net["constant_brier"],flush=True)
            for day,away,home,start in slate:
                for team,opp in [(away,home),(home,away)]:
                    note=db.execute("SELECT day,note FROM availability WHERE lg=? AND club=? AND day<=? ORDER BY day DESC LIMIT 1",
                                    (lg,team,min(day,now.date().isoformat()))).fetchone()
                    for pid,name,(line,x) in upcoming(day,team,opp,team==home):
                        key=(lg,stat,day,pid)
                        if db.execute("SELECT 1 FROM lab_forecasts WHERE lg=? AND stat=? AND day=? AND pid=?",key).fetchone():
                            continue
                        fit=model.fit_leg(db,lg,pid,stat,"over",line,day,opponent=opp)
                        p=fit["model_prob"]
                        if p is None:
                            continue
                        issued=utc()
                        if issued>=stamp(start)-dt.timedelta(minutes=15):
                            continue
                        inputs=dict(zip(FEATURES,x))
                        inputs.update(availability_day=note[0] if note else None,
                            unavailable=sum(int(n) for n in re.findall(r"(\d+) (?:out|injured reserve|doubtful)",note[1].lower())) if note else None)
                        db.execute("""INSERT OR IGNORE INTO lab_forecasts
                         (lg,stat,day,pid,name,team,opp,start,issued,line,baseline,candidate,version,baseline_id,inputs)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (*key,name,team,opp,start,issued.isoformat(),line,p,round(infer(net,x),6),VERSION,base,json.dumps(inputs)))



def settle(db,now):
    pending=db.execute("""SELECT lg,stat,day,pid,team,opp,start,issued,line
        FROM lab_forecasts WHERE settled IS NULL""").fetchall()
    for lg,stat,day,pid,team,opp,start,issued,line in pending:
        if now < stamp(start)+dt.timedelta(hours=8):
            continue
        assert stat in MARKETS[lg]
        result=db.execute(f"""SELECT {stat},load FROM box WHERE lg=? AND day=? AND pid=?
                              AND club=? AND opponent=?""",(lg,day,pid,team,opp)).fetchone()
        final=db.execute("""SELECT 1 FROM results WHERE league=? AND day=? AND away_pts IS NOT NULL
              AND home_pts IS NOT NULL AND ((home=? AND away=?) OR (away=? AND home=?))""",
              (lg,day,team,opp,team,opp)).fetchone()
        current=db.execute("""SELECT start FROM schedule WHERE lg=? AND day=?
                 AND ((home=? AND away=?) OR (away=? AND home=?))""",(lg,day,team,opp,team,opp)).fetchone()
        actual=outcome=None
        if current and current[0] and stamp(issued)<min(stamp(start),stamp(current[0])):
            if final and result and result[0] is not None and (result[1] or 0)>0:
                actual=result[0]
                if actual!=line:
                    outcome=int(actual>line)
            elif now < stamp(start)+dt.timedelta(days=7):
                continue
        db.execute("""UPDATE lab_forecasts SET actual=?,outcome=?,settled=?
                   WHERE lg=? AND stat=? AND day=? AND pid=? AND settled IS NULL""",
                   (actual,outcome,now.isoformat(),lg,stat,day,pid))


def metrics(rows):
    # rows: date, baseline, challenger, outcome
    def one(i):
        ps=[r[i] for r in rows]
        errors=[p-r[3] for p,r in zip(ps,rows)]
        return dict(brier=round(mean(x*x for x in errors),5),
                    bias=round(mean(errors),4),
                    accuracy=round(mean((p>=.5)==bool(r[3]) for p,r in zip(ps,rows)),4),
                    loss=round(-mean(math.log(max(1e-12,p if r[3] else 1-p)) for p,r in zip(ps,rows)),5))
    return dict(n=len(rows),baseline=one(1),candidate=one(2)) if rows else None


def gate(rows):
    # Require consistent gains on two separate time blocks. Cluster by game day.
    days=sorted({r[0] for r in rows})
    if len(days)<20:
        return False,"Waiting for 20 graded dates"
    split=days[len(days)//2]
    for block in ([r for r in rows if r[0]<split],[r for r in rows if r[0]>=split]):
        if len(block)<100:
            return False,"Need 100 outcomes in each half"
        m=metrics(block)
        a,b=m["baseline"],m["candidate"]
        daily=defaultdict(list)
        for day,p,q,y in block:
            daily[day].append((p-y)**2-(q-y)**2)
        gains=[mean(v) for v in daily.values()]
        if (a["brier"]-b["brier"]<.002 or b["loss"]>=a["loss"]
                or b["accuracy"]<a["accuracy"]-.01 or abs(b["bias"])>abs(a["bias"])+.02
                or mean(gains)<=2*pstdev(gains)/math.sqrt(len(gains)-1)):
            return False,"Gain is not consistent across dates and metrics"
    return True,"Both time blocks passed"


def decide(db,now):
    for lg,stat,v,old in db.execute("SELECT lg,stat,version,active FROM lab_models").fetchall():
        rows=db.execute("""SELECT day,baseline,candidate,outcome FROM lab_forecasts
            WHERE lg=? AND stat=? AND version=? AND baseline_id=? AND outcome IS NOT NULL
            ORDER BY day""",(lg,stat,v,baseline_id(lg))).fetchall()
        active,reason=gate(rows) if v==VERSION else (False,"Retired")
        if active!=old:
            db.execute("INSERT INTO lab_changes VALUES(?,?,?,?,?,?)",(now.isoformat(),lg,stat,v,active,reason))
        db.execute("UPDATE lab_models SET active=?,decision=? WHERE lg=? AND stat=? AND version=?",
                   (active,reason,lg,stat,v))


def promoted(db,lg,stat,day,pid,opponent,club,line,side):
    """Only use the exact prospective over forecast. No extrapolation to other lines."""
    if side!="over" or stat not in MARKETS.get(lg,()) or os.getenv("SLIPCHECK_BASELINE_ONLY")=="1":
        return None
    try:
        row=db.execute("""SELECT candidate,start,baseline_id,issued FROM lab_forecasts
          JOIN lab_models USING(lg,stat,version) WHERE active=1 AND version=? AND lg=? AND stat=?
          AND day=? AND pid=? AND opp=? AND team=? AND line=? AND settled IS NULL""",
          (VERSION,lg,stat,str(day),str(pid),opponent,club,line)).fetchone()
        if row and stamp(row[3])<=utc()<stamp(row[1]) and row[2]==baseline_id(lg):
            return row[0]
    except (sqlite3.Error,ValueError,OSError):
        pass
    return None


def report(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='lab_meta'").fetchone():
        return {"markets":[]}
    result=dict(db.execute("SELECT k,value FROM lab_meta"))
    result["markets"]=[]
    result["last_box"]=dict(db.execute("SELECT lg,max(day) FROM box GROUP BY lg"))
    result["last_injury"]=dict(db.execute("SELECT lg,max(day) FROM availability GROUP BY lg"))
    for lg,stat,v,weights,active,reason in db.execute(
            "SELECT lg,stat,version,weights,active,decision FROM lab_models WHERE version=? ORDER BY lg,stat",(VERSION,)):
        m=json.loads(weights)
        rows=db.execute("""SELECT day,baseline,candidate,outcome,name,pid,settled,inputs,baseline_id
               FROM lab_forecasts WHERE lg=? AND stat=? AND version=? ORDER BY day DESC""",(lg,stat,v)).fetchall()
        valid=[r for r in rows if r[3] is not None]
        players=defaultdict(list)
        for r in valid:
            players[r[5]].append(r)
        drift=[]
        if len(rows)>=30:
            recent=[json.loads(r[7]) for r in rows[:200]]
            for k,avg,sd in zip(FEATURES,m["center"],m["scale"]):
                if abs(mean(r[k] for r in recent)-avg)>.75*sd:
                    drift.append(k)
        result["markets"].append(dict(lg=lg,stat=stat,version=v,active=bool(active) and
            os.getenv("SLIPCHECK_BASELINE_ONLY")!="1",reason=reason,
            pending=sum(not r[6] for r in rows),void=sum(bool(r[6]) and r[3] is None for r in rows),
            history={k:m[k] for k in ("train_n","validation_n","validation_brier","constant_brier")},
            drift=drift,all=metrics(valid),recent=metrics(valid[:100]),
            players=[dict(name=g[0][4],**metrics(g)) for g in sorted(players.values(),key=len,reverse=True)]))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='shadow_scores'").fetchone():
        for market in result["markets"]:
            pairs=db.execute("""SELECT f.day,f.baseline,s.prob,f.outcome,f.settled FROM shadow_scores s
                JOIN lab_forecasts f USING(lg,stat,day,pid)
                WHERE s.version='blend-v1' AND f.version=? AND f.lg=? AND f.stat=?""",
                (VERSION,market["lg"],market["stat"])).fetchall()
            market["blend"]=dict(pending=sum(r[4] is None for r in pairs),
                                 scores=metrics([r[:4] for r in pairs if r[3] is not None]))
    return result


def refresh(db):
    db.executescript(SCHEMA)
    now=utc()
    with db:
        settle(db,now)
        capture(db,now)
        decide(db,now)
        db.execute("INSERT OR REPLACE INTO lab_meta VALUES('updated',?)",(utc().isoformat(),))
        print("Prospective forecasts:",db.execute("SELECT count(*) FROM lab_forecasts").fetchone()[0])


if __name__=="__main__":
    with sqlite3.connect("history.sqlite") as db:
        refresh(db)
