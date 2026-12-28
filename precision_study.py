"""Offline only. No user inputs. Run in a fresh process with the public SlipCheck snapshot."""
from collections import defaultdict, deque
from statistics import fmean as avg
import json, sqlite3, sys, random
from pathlib import Path
from unittest.mock import patch

import forecast_lab as lab
import model

OUT = Path("precision-results")
START = "2026-09-01"


def features(h, line):
    values, loads, usage, starts = [[r[i] for r in h] for i in (2,3,4,5)]
    projected = .55*avg(loads[-4:])+.45*avg(loads)
    return [line, projected, lab.pstdev(loads), loads[-1], avg(usage[-5:]),
            avg(usage), avg(starts[-4:]), avg(starts),
            projected*sum(values)/sum(loads)-line, lab.pstdev(values),
            avg(v>line for v in values[-5:]), avg(values[-5:])-avg(values)]


def replay(db, lg, stat, through="2026-12-27"):
    assert stat in lab.MARKETS[lg]
    usage = "targets" if lg=="NFL" else ("tpa" if stat=="triples" else "fga")
    fixtures = {}
    for day,a,b in db.execute("select day,away,home from schedule where lg=?",(lg,)):
        fixtures[day,a]=(b,False)
        fixtures[day,b]=(a,True)
    rows = db.execute(f"""SELECT day,club,opponent,pid,{stat},load,{usage},starter
        FROM box WHERE lg=? AND day<? AND load>0 AND {stat} IS NOT NULL
        ORDER BY day,club,pid""",(lg,through))
    history=defaultdict(lambda: deque(maxlen=20))
    defense=defaultdict(lambda: deque(maxlen=160))
    prior,latest={},{}
    for day, group in lab.itertools.groupby(rows,lambda r:r[0]):
        lineups=defaultdict(dict)
        residuals=[]
        for _,club,opp,pid,value,load,volume,starter in group:
            h=history[pid]
            if h and h[-1][0]>=day:
                continue
            fixture=fixtures.get((day,club))
            if (day>="2023-09-01" and fixture and fixture[0]==opp and
                    pid in latest.get(club,{})):
                item=lab.vector(h,defense,day,club,opp,fixture[1],prior.get(club,{}),latest[club])
                if item:
                    line,x=item
                    yield day,pid,opp,line,x+features(h,line),int(value>line)
            if len(h)>=8:
                vals=[r[2] for r in h]
                z=(value-avg(vals))/max(1,lab.pstdev(vals))
                residuals.append((opp,max(-3,min(3,z))))
            h.append((day,club,value,load,volume or 0,starter or 0))
            lineups[club][pid]=load
        for opp,z in residuals:
            defense[opp].append(z)
        for club,lineup in lineups.items():
            prior[club],latest[club]=latest.get(club,{}),lineup


def prepare(db):
    OUT.mkdir(exist_ok=True)
    for lg,stats in lab.MARKETS.items():
        for stat in stats:
            rows=list(replay(db,lg,stat))
            path=OUT/(stat+".json")
            path.write_text(json.dumps(rows))
            print(stat,len(rows),flush=True)


def benchmark(db):
    # Published parameters may have been tuned on these dates. No live weather calls.
    with patch.object(model,"_live_weather",return_value=None):
        for lg,stats in lab.MARKETS.items():
            for stat in stats:
                rows=json.loads((OUT/(stat+".json")).read_text())
                indices=[i for i,r in enumerate(rows) if r[0]>=START]
                chosen=sorted(random.Random(42).sample(indices,300))
                baseline={}
                for i in chosen:
                    day,pid,opp,line,_,_=rows[i]
                    baseline[i]=model.fit_leg(db,lg,pid,stat,"over",line,day,opponent=opp)["model_prob"]
                (OUT/(stat+"-baseline.json")).write_text(json.dumps(baseline))
                print(stat,len(baseline),flush=True)


if __name__=="__main__":
    db=sqlite3.connect("file:history.sqlite?mode=ro",uri=True)
    if sys.argv[1]=="prepare":
        prepare(db)
    elif sys.argv[1]=="baseline":
        benchmark(db)
    else:
        from precision_fit import compare
        compare(db,OUT,START)
