"""Paired team features for pregame inspection. Only dated prior results are used."""
from collections import defaultdict,Counter
from statistics import mean
from datetime import datetime,date,timedelta,timezone
import math,history,players,venues,json

GROUPS=['Recovery','Travel','Availability','Circumstances','Defense','Offense','Venue','Competition']
LABELS="""Games in 3 days|Games in 7 days|Games in 14 days|Core workload in 14 days|Time since last final|Back-to-back run|Overtime workload|Workload per game|Workload vs season|Rest difference
Last venue distance|Distance in 14 days|Time shift|Travel direction|Arrival to start|Layovers|Travel delays|Away streak|Days away|Start on home clock
Reported availability|Time since injury|Injury recurrence|Games since return|Minutes limits|Reported illness|Games missed|Performance after injury|Age-adjusted workload|Replacement availability
Public leave|Return from leave|Recent trade|Coaching change|Contract year|Playoff implications|Elimination game|Rivalry|Starting role change|Suspension or return
Defensive formations|Man vs zone|Pressure rate|Double coverage|Archetype defense|Play-type defense|Forced turnovers|Transition defense|Defensive personnel|Similar offenses
Offensive formations|Pace|Scoring or yardage share|Against opposing scheme|Playmaker availability|Offensive dependency|Scoring by region|Personnel continuity|Opponent weakness|Similar defenses
Enclosure|Roof position|Temperature|Humidity|Wind speed|Field-relative wind|Precipitation|Elevation|Surface|Player at venue
Conference strength|Strength of schedule|Recent opposition|Adjusted offense|Adjusted defense|Home advantage|Against peers|Upcoming schedule|Depth differential|Opponent strength gap""".replace('\n','|').split('|')
assert len(LABELS)==80
def ratio(a,b):
    return round(100*a/b,1) if b else None
def stamp(text):
    return datetime.fromisoformat(text.replace('Z','+00:00'))
def rollups(db,lg,season,cut):
    table=defaultdict(list)
    for day,a,h,x,y,n,start,extra,venue,temperature,wind in db.execute("""SELECT r.day,r.away,r.home,r.away_pts,r.home_pts,r.neutral,s.start,s.extra,s.venue,s.temperature,s.wind
        FROM results r LEFT JOIN schedule s ON s.day=r.day AND s.lg=r.league AND s.home=r.home AND s.away=r.away
        WHERE r.league=? AND r.season=? AND r.day<? ORDER BY r.day DESC""",(lg,season,cut)):
        for t,o,p,q in [(a,h,x,y),(h,a,y,x)]:
            table[t].append(dict(day=date.fromisoformat(day),opp=o,p=p,q=q,home=h,neutral=n,start=start,extra=extra,arena=venue,temp=temperature,wind=wind))
    return table

def analyze(db,ticker,today=None):
    lg,game,away,home,selected=history.matchup(ticker)
    other=home if selected==away else away
    cut=min(game,today or datetime.now(timezone.utc).date())
    year=game.year-int(game.month<8)
    season_start=str(date(year,8,1))
    rows=rollups(db,lg,year,str(cut))
    info=db.execute('SELECT start,venue,roof,surface,neutral FROM schedule WHERE lg=? AND day=? AND away=? AND home=?',(lg,str(game),away,home)).fetchone()
    start,venue,roof,surface,neutral=info or (None,None,None,None,None)
    def score(g):return (g['p']>g['q'])+.5*(g['p']==g['q'])
    def strength(team):
        return (sum(map(score,rows[team]))+1)/(len(rows[team])+2)
    def one(t,o):
        g=rows[t]
        tv=rows[o]
        prior=[r for r in g if 0<(game-r['day']).days<=14]
        values={}
        def put(i,v,note,kind='computed'):
            if v is not None:values[i]=dict(value=str(v),note=note,state=kind)
        def est(i,v,note):put(i,v,note,'estimated')
        def na(i,reason):values[i]=dict(value='—',note=reason,state='n/a')
        for i,w in enumerate((3,7,14),1):
            put(i,sum((game-r['day']).days<=w for r in g),f'Regular-season games in the {w} days before {game}, using results known before {cut}.')
        if g:
            run=0
            for j,r in enumerate(g,1):
                if (game-r['day']).days!=j:break
                run+=1
            put(6,run,'Consecutive game days immediately preceding this matchup.')
            if all(r['extra'] is not None for r in prior):
                put(7,sum(r['extra'] for r in prior),'Overtime periods in the prior 14 days.' if lg=='NBA' else 'Overtime games in the prior 14 days.')
            if tv:put(10,f"{(tv[0]['day']-g[0]['day']).days:+} days",'Calendar rest relative to the opponent. Positive means more rest.')
            if start and g[0]['start']:
                span=(stamp(start)-stamp(g[0]['start'])).total_seconds()/3600
                est(5,f'{span:.1f} h between starts','Scheduled start-to-start gap. Final whistle time unavailable.')
        if info and not neutral:
            away_count=int(t==away)
            if away_count:
                for r in g:
                    if r['neutral'] or r['home']==t:break
                    away_count+=1
            put(18,away_count,'Includes the scheduled game. Does not establish days away from home.')
            if start:
                kickoff=stamp(start)
                put(20,kickoff.astimezone(venues.city(lg,t)[2]).strftime('%H:%M %Z'),'Scheduled time in the team’s home time zone.')
            if g and not g[0]['neutral']:
                prev=g[0]['home']
                est(11,f'{venues.distance(lg,prev,home):,.0f} mi','Great-circle distance from previous home market to scheduled market. No actual flight records.')
                dx=venues.city(lg,home)[1]-venues.city(lg,prev)[1]
                est(14,'Same area' if abs(dx)<.2 else 'East' if dx>0 else 'West','Direction by longitude between market centers.')
                if start:
                    offsets=[kickoff.astimezone(venues.city(lg,k)[2]).utcoffset() for k in (home,prev)]
                    est(13,f'{(offsets[0]-offsets[1]).total_seconds()/3600:+g} h','UTC offset difference at game time between the two markets.')
                route=list(reversed(prior))
                if route and not any(r['neutral'] for r in route):
                    places=[r['home'] for r in route]+[home]
                    est(12,f'{sum(venues.distance(lg,a,b) for a,b in zip(places,places[1:])):,.0f} mi','Between known markets in the 14-day window plus the scheduled venue. Does not imply actual routing.')
        report=db.execute('SELECT day,note FROM availability WHERE lg=? AND club=? AND day=?',(lg,t,str(cut-timedelta(days=1)))).fetchone()
        if report:put(21,report[1],f'SportsDataverse / ESPN team snapshot {report[0]}. Not a confirmed lineup.','reported')
        if info:
            if lg=='NBA':
                put(61,'Indoor','Scheduled NBA arena.','reported')
                for i in range(62,68):na(i,'Indoor basketball.')
            else:
                if roof:est(61,'Open air' if roof=='outdoors' else 'Fixed dome' if roof=='dome' else 'Retractable','Venue type from schedule. Actual game-day roof position excluded.')
                if roof=='dome':
                    for i in range(62,68):na(i,'Fixed roof.')
                if roof=='outdoors':na(62,'Open-air venue.')
            if surface:put(69,dict(a_turf='Artificial turf',grass='Grass',court='Court').get(surface,surface),'Scheduled surface only. Condition unknown.','reported')
        # Statistics available to both sides at this same cutoff.
        if g:
            def sos(gs):return mean(strength(r['opp']) for r in gs)
            put(72,f'{sos(g):.1%}','Mean season win fraction of opponents, with one win and one loss added per team. Ties count half.')
            if prior:put(73,f'{sos(prior):.1%}','Opponent strength over the prior 14 days, with the same smoothing.')
            if tv:put(80,f'{100*(strength(o)-sos(g)):+.1f} pp','Current opponent strength minus season schedule strength.')
            adjusted=[(r['p']-mean(k['q'] for k in rows[r['opp']]),mean(k['p'] for k in rows[r['opp']])-r['q']) for r in g]
            for i,j in [(74,0),(75,1)]:
                est(i,f'{mean(r[j] for r in adjusted):+.1f} pts',('Scored above opponent allowance' if j==0 else 'Held opponents below their scoring average')+' per game this season. Includes mutual games. Not pace adjusted.')
            here=[score(r) for r in g if not r['neutral'] and r['home']==t]
            road=[score(r) for r in g if not r['neutral'] and r['home']!=t]
            if here and road:put(76,f'{100*(mean(here)-mean(road)):+.1f} pp',f'Home minus away win fraction across {len(here)} home and {len(road)} road games.')
            peers=[score(r) for r in g if abs(strength(r['opp'])-strength(o))<=.1 and r['opp']!=o]
            if len(peers)>=3:est(77,f'{mean(peers):.0%} · {len(peers)} games','Season results against other teams within 10 percentage points of opponent win strength.')
            for i,attr in [(50,'p'),(60,'q')]:
                def avg(team):return mean(r[attr] for r in rows[team])
                if len(tv)<3:continue
                games=[r for r in g if r['opp']!=o and abs(avg(r['opp'])-avg(o))<= (4 if lg=='NBA' else 3)]
                if len(games)>=3:
                    measure='q' if i==50 else 'p'
                    est(i,f'{mean(r[measure] for r in games):.1f} pts · {len(games)} g',('Points allowed against similarly scoring offenses.' if i==50 else 'Points scored against defenses allowing similar points.')+' Season scoring bands, not tactical scheme labels.')
        # Workload reflects actual recorded appearances rather than a current roster prediction.
        people=defaultdict(list)
        for x in db.execute("""SELECT day,pid,name,pos,load,pts,triples,tpa,passyd,rushyd,recyd,starter,offensive,defensive FROM box
            WHERE lg=? AND club=? AND day>=? AND day<? ORDER BY day DESC""",(lg,t,season_start,str(cut))):
            people[x[1]].append(x)
        dates=[str(r['day']) for r in g[:5]]
        leaders=[]
        for pid,items in people.items():
            recent=[r for r in items if r[0] in dates]
            if not recent:continue
            last14=[r for r in items if (game-date.fromisoformat(r[0])).days<=14]
            stat=lambda k:round(mean(x[k] for x in recent if x[k]!=None),1) if any(x[k]!=None for x in recent) else None
            leaders.append(dict(id=pid,name=items[0][2],pos=items[0][3],games=len(recent),played14=len(last14),work14=sum(r[4] for r in last14),load=stat(4),
                points=stat(5),threes=stat(6),attempts=stat(7),passing=stat(8),rushing=stat(9),receiving=stat(10),total=sum(x[4] for x in recent)))
        leaders.sort(key=lambda p:-p['total'])
        core=leaders[:5 if lg=='NBA' else 11]
        unit='min' if lg=='NBA' else 'snaps'
        if core:
            size=len(core)
            put(4,f"{sum(p['work14'] for p in core)} {unit}",f'Combined 14-day workload of {size} busiest players from last five team games. Team-specific.')
            put(8,f"{mean(p['load'] for p in core):.1f} {unit}",'Mean of core players’ per-appearance workload over the last five team games.')
            baseline=mean(mean(x[4] for x in people[p['id']]) for p in core)
            if baseline:put(9,f"{mean(p['load'] for p in core)/baseline:.2f}×",'Recent core workload divided by same players’ season average workload.')
            if lg=='NBA':
                swaps=sum(len(items)>1 and items[0][11]!=items[1][11] and items[0][0]==dates[0] and items[1][0]==dates[1] for items in people.values())
                if len(dates)>1:put(39,swaps,'Starter changes among players appearing in both latest games.')
            groups=[{pid for pid,items in people.items() if any(r[0]==d for r in items)} for d in dates]
            overlaps=[len(a&b)/len(a|b) for a,b in zip(groups,groups[1:]) if a and b]
            if overlaps:put(58,f'{mean(overlaps):.0%}','Average overlap of participants in consecutive games, last five team games.')
            latest=[(pid,r) for pid,items in people.items() for r in items if r[0] in dates]
            shares=Counter()
            for pid,r in latest:
                shares[pid]+=r[5] if lg=='NBA' else max(0,r[9] or 0)+max(0,r[10] or 0)
            if sum(shares.values()):
                highest,qty=shares.most_common(1)[0]
                put(53,f"{people[highest][0][2]} · {qty/sum(shares.values()):.0%}",'Top share of points in last five team games.' if lg=='NBA' else 'Top share of positive rush and receiving yards in last five team games.')
                est(56,f"{sum(v for _,v in shares.most_common(3))/sum(shares.values()):.0%}",'Combined share of the three leaders on the same measure.')
        if dates:
            stats=db.execute("""SELECT day,SUM(fga+0.44*fta-oreb+tov),SUM(tov),SUM(att+rush) FROM box
                  WHERE lg=? AND club=? AND day>=? AND day<? GROUP BY day""",(lg,t,dates[-1],str(cut))).fetchall()
            pace=[x[1 if lg=='NBA' else 3] for x in stats if x[1 if lg=='NBA' else 3]!=None]
            if pace:est(52,f'{mean(pace):.1f} '+('poss.' if lg=='NBA' else 'plays'),'Last five games. FGA + 0.44 FTA − offensive rebounds + turnovers.' if lg=='NBA' else 'Pass attempts plus rushes in last five games, excluding sacks.')
            if lg=='NBA':
                forced=db.execute("SELECT SUM(tov),COUNT(DISTINCT day) FROM box WHERE lg=? AND opponent=? AND day>=? AND day<?",(lg,t,dates[-1],str(cut))).fetchone()
                if forced[1]:est(47,f'{forced[0]/forced[1]:.1f} / game','Opponent player turnovers in last five games, including unforced errors.')
        values_list=[dict(id=i,group=GROUPS[(i-1)//10],label=label,**values.get(i,dict(value='—',note='No qualifying dated source or insufficient games.',state='missing'))) for i,label in enumerate(LABELS,1)]
        return dict(team=t,latest_box=max((v[0][0] for v in people.values()),default=None),features=values_list,players=leaders,
            past=[dict(day=str(r['day']),opponent=r['opp'],points=r['p'],allowed=r['q'],venue=r['arena'],temp=r['temp'],wind=r['wind']) for r in g[:10]])
    return dict(league=lg,day=str(game),venue=venue,start=start,cutoff=str(cut),teams=[one(selected,other),one(other,selected)])

def forecast(db,ticker):
    """Optional public forecast. Only city coordinates and time go to Open-Meteo."""
    import urllib.request,urllib.parse
    parts=history.matchup(ticker)
    if not parts or parts[0]!='NFL':return None
    l,d,a,h,_=parts
    s=db.execute("SELECT start,roof,neutral FROM schedule WHERE lg='NFL' AND day=? AND away=? AND home=?",(str(d),a,h)).fetchone()
    if not s or s[1]!='outdoors' or s[2]:return None
    now=datetime.now(timezone.utc)
    start=stamp(s[0])
    if not now<start<now+timedelta(days=7):return None
    lat,lon,_=venues.city(l,h)
    fields=['temperature_2m','relative_humidity_2m','wind_speed_10m','precipitation']
    params=urllib.parse.urlencode(dict(latitude=lat,longitude=lon,hourly=','.join(fields),timezone='UTC',temperature_unit='fahrenheit',wind_speed_unit='mph',precipitation_unit='inch',forecast_days=8))
    with urllib.request.urlopen('https://api.open-meteo.com/v1/forecast?'+params,timeout=9) as res:
        raw=json.loads(res.read(500000))
    hour=(start+timedelta(minutes=30)).strftime('%Y-%m-%dT%H:00')
    ix=raw['hourly']['time'].index(hour)
    return dict(hour=hour,fetched=now.isoformat(),values={k:str(raw['hourly'][field][ix])+' '+unit for field,k,unit in zip(fields,[63,64,65,67],['°F','%','mph','in']) if raw['hourly'][field][ix]!=None})
