"""Pregame evidence adapters. See CONTEXT.md for archival limitations."""
from datetime import datetime, timezone
from pathlib import Path
import csv
import functools
import json
import re
import sqlite3

CACHE=Path(__file__).with_name("context-cache.sqlite")
OFFICIAL="https://official.nba.com/wp-json/api/v1/get-game-officials?date="
INJURIES="https://github.com/sportsdataverse/sportsdataverse-data/releases/download/nba_stats_injury_report/injury_report_"
SCHEMA="""
CREATE TABLE IF NOT EXISTS crews(day,home,away,ids,observed,PRIMARY KEY(day,home,away));
CREATE TABLE IF NOT EXISTS injuries(day,team,opp,stamp,summary,url,PRIMARY KEY(day,team,opp,stamp));
"""



from zoneinfo import ZoneInfo
from collections import defaultdict
from statistics import fmean
import unicodedata

ROOT = CACHE.parent
ET=ZoneInfo("America/New_York")
KEYS=("ref_known","ref_foul_delta","ref_fta_delta","ref_team_foul_delta",
      "ref_player_foul_delta","ref_foul_z","injury_known","injury_out",
      "injury_questionable","injury_opp_out","injury_self_out","injury_self_questionable")


def norm(name):
    if "," in name:
        surname,given=name.split(",",1)
        name=given+" "+surname
    return re.sub(r"[^a-z]","",unicodedata.normalize("NFKD",name).lower())


def build():
    reports=defaultdict(dict)
    clubs=json.loads((ROOT/"teams.json").read_text())["NBA"]
    with (ROOT/"context-injury.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            team=clubs.get(r["team"])
            if not team or not r["current_status"]:continue
            opp=r["away_team_abbr"] if team==r["home_team_abbr"] else r["home_team_abbr"]
            time_et=datetime.fromisoformat(r["report_datetime"]).replace(tzinfo=ET)
            stamp=time_et.astimezone(timezone.utc).isoformat()
            key=(r["game_date"],team,opp,stamp)
            reports[key][norm(r["report_player_name"])]=r["current_status"]
    with sqlite3.connect(CACHE) as c:
        c.executescript(SCHEMA)
        for row in (ROOT/"context-crews.txt").read_text(encoding="utf-8-sig").splitlines():
            if row.count("|")!=4:continue
            day,h,a,ids,observed=row.split("|")
            if re.fullmatch(r"\d+,\d+,\d+",ids):
                c.execute("INSERT OR REPLACE INTO crews VALUES(?,?,?,?,?)",(day,h,a,json.dumps(ids.split(",")),observed))
        c.executemany("INSERT OR REPLACE INTO injuries VALUES(?,?,?,?,?,?)",
            ((*key,json.dumps(report),INJURIES+"2027.csv") for key,report in reports.items()))
        print("reports",len(reports),"crews",c.execute("select min(day),max(day),count(*) from crews").fetchone())
    snapshots.cache_clear()
    officials.cache_clear()


@functools.lru_cache(maxsize=1)
def snapshots():
    if not CACHE.exists():return {},{}
    from contextlib import closing
    reports=defaultdict(list)
    crews={}
    with closing(sqlite3.connect(CACHE)) as c:
        for d,h,a,ids,observed in c.execute("SELECT * FROM crews ORDER BY day"):
            crews[d,h,a]=(json.loads(ids),observed)
        for d,t,o,s,r,url in c.execute("SELECT * FROM injuries ORDER BY stamp DESC"):
            reports[d,t,o].append((s,json.loads(r),url))
    return crews,reports


@functools.lru_cache(maxsize=2)
def officials(db):
    crews,_=snapshots()
    if not crews:return {}
    boxes=defaultdict(list)
    for d,t,p,pf,fta in db.execute("""SELECT day,club,pid,pf,fta FROM box
             WHERE lg='NBA' AND day>=? AND pf IS NOT NULL AND fta IS NOT NULL""",(min(k[0] for k in crews),)):
        boxes[d,t].append((str(p),pf,fta))
    roster=defaultdict(set)
    info={}
    # Posterior means shrink official effects toward league historical rates.
    totals=defaultdict(lambda:[0,0,0])
    def effect(key,base,i,pseudo):
        x,b=totals[key],totals[base]
        return (x[i]-x[0]*b[i]/max(1,b[0]))/(pseudo+x[0])
    def add(key,pf,fta):
        x=totals[key]
        x[0]+=1;x[1]+=pf;x[2]+=fta
    from itertools import groupby
    for d,group in groupby(sorted(crews),key=lambda k:k[0]):
        batch=list(group)
        for _,home,away in batch:
            ids,obs=crews[d,home,away]
            for t,o in [(home,away),(away,home)]:
                info[d,t,o]=(ids,obs,
                    fmean(effect(i,"all",1,25) for i in ids),
                    fmean(effect(i,"all",2,25) for i in ids),
                    fmean(effect((i,t),t,1,15) for i in ids),
                    {p:fmean(effect((i,"p",p),("p",p),1,12) for i in ids)
                     for p in roster[t]})
        for _,home,away in batch:
            if not boxes[d,home] or not boxes[d,away]:continue
            ids,_=crews[d,home,away]
            for t in [home,away]:
                data=boxes[d,t]
                pf,fta=sum(x[1] for x in data),sum(x[2] for x in data)
                for k in ["all",t,*ids,*[(i,t) for i in ids]]:add(k,pf,fta)
                for p,f,a in data:
                    roster[t].add(p)
                    add(("p",p),f,a)
                    for i in ids:add((i,"p",p),f,a)
    return info


def evidence(db,day,team,opp,pid,name,cutoff):
    at=datetime.fromisoformat(str(cutoff).replace("Z","+00:00"))
    if at.tzinfo is None:raise ValueError("UTC offset required")
    at=at.astimezone(timezone.utc)
    day=str(day)
    data=dict.fromkeys(KEYS,0.)
    sources=[]
    _,reports=snapshots()
    for t,o in [(team,opp),(opp,team)]:
        for stamp,report,url in reports.get((day,t,o),()):
            if stamp>=at.isoformat():continue
            out=sum(s in ("Out","Doubtful") for s in report.values())
            if t==team:
                status=report.get(norm(name))
                data.update(injury_known=1.,injury_out=out,
                    injury_questionable=sum(v=="Questionable" for v in report.values()),
                    injury_self_out=int(status in ("Out","Doubtful")),
                    injury_self_questionable=int(status=="Questionable"))
            else:data["injury_opp_out"]=out
            sources.append(dict(team=t,stamp=stamp,url=url))
            break
    assigned=officials(db).get((day,team,opp))
    assumed=datetime.fromisoformat(day+"T09:00").replace(tzinfo=ET)
    if assigned and at>assumed:
        ids,observed,pf,fta,tf,personal=assigned
        data.update(ref_known=1.,ref_foul_delta=pf,ref_fta_delta=fta,
            ref_team_foul_delta=tf,ref_player_foul_delta=personal.get(str(pid),0.),
            ref_foul_z=max(-3,min(3,pf/4)))
        sources.append(dict(url=OFFICIAL+day,ids=ids,retrieved=observed,
                            assumed_publish_time=assumed.isoformat(),archival_proxy=True))
    return dict(features=data,sources=sources)


def lookup(db,day,team,opp,pid,name,cutoff):
    return evidence(db,day,team,opp,pid,name,cutoff)["features"]


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["build"]:
        build()
    elif sys.argv[1:]==["mcp"]:
        from mcp.server.fastmcp import FastMCP
        server=FastMCP("SlipCheck archival evidence")

        @server.tool()
        def nba_evidence(day:str,team:str,opp:str,pid:str,name:str,cutoff:str)->dict:
            """Research only. Crew publication times are estimates. Provide an ISO cutoff with offset."""
            from contextlib import closing
            with closing(sqlite3.connect((ROOT/"history.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
                return evidence(db,day,team,opp,pid,name,cutoff)
        server.run(transport="stdio")
    else:
        raise SystemExit("usage: python context_feed.py build|mcp")
