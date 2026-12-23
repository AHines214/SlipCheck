"""Read-only game queries and validated regular-season imports."""
import csv, datetime as dt, io, re, sqlite3, urllib.request
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent
NBA='https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_schedules/nba_schedule_{}.csv'
NFL='https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv'
TEAMS={'NBA':set('ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS'.split()),
       'NFL':set('ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LAC LAR LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS'.split())}
ALIAS={'NBA':dict(GS='GSW',SA='SAS',NO='NOP',NY='NYK',UTAH='UTA',WSH='WAS',BRK='BKN'),
       'NFL':dict(LA='LAR',WSH='WAS',JAC='JAX')}
FIELDS='league season day away home away_pts home_pts neutral'.split()
def team(l,s): return ALIAS[l].get(s,s)
def normalize(rows,league,season):
    for r in rows:
        if league=='NBA':
            if r['season_type']!='2' or r['status_type_name']!='STATUS_FINAL':continue
            if 'championship' in r['notes_headline'].lower():continue
            a,h=[team(league,r[k+'_abbreviation']) for k in ('away','home')]
            if a not in TEAMS[league] or h not in TEAMS[league]:continue
            day=r['game_date']
            neutral=int(r['neutral_site'].lower()=='true')
        else:
            if r['game_type']!='REG' or int(r['season'])!=season or not r['home_score'] or not r['away_score']:continue
            a,h=[team(league,r[k+'_team']) for k in ('away','home')]
            day=r['gameday']
            neutral=int(r['location'].lower()=='neutral')
        yield (league,season,day,a,h,int(r['away_score']),int(r['home_score']),neutral)

def validate(games,league,season):
    seen=set()
    for l,y,d,a,h,x,z,n in games:
        day=dt.date.fromisoformat(d)
        if (l,y)!=(league,season) or not dt.date(y,8,1)<=day<dt.date(y+1,7,1):raise ValueError('Season mismatch')
        if a==h or {a,h}-TEAMS[l] or min(x,z)<0 or (x==z and l=='NBA') or n not in (0,1):raise ValueError('Invalid final')
        for t in (a,h):
            if (d,t) in seen:raise ValueError('Duplicate team day '+d+' '+t)
            seen.add((d,t))
    target=1230 if league=='NBA' else (271 if season==2022 else 272)
    if len(games)>target or (2021<=season<=2025 and len(games)!=target):raise ValueError(f'{league} {season} has {len(games)} of {target} finals')
    return games

def store(db,league,season,games):
    validate(games,league,season)
    with db:
        old=set(db.execute('SELECT day,away,home FROM results WHERE league=? AND season=?',(league,season)))
        if old-{(g[2],g[3],g[4]) for g in games}:raise ValueError('Refresh would remove recorded games')
        db.executemany('INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?)',games)

def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS results(league TEXT,season INT,day TEXT,away TEXT,home TEXT,away_pts INT,home_pts INT,neutral INT,PRIMARY KEY(league,day,away,home))')
    if db.execute('SELECT 1 FROM results LIMIT 1').fetchone():return
    with open(ROOT/'scores.csv',newline='') as f:
        groups={}
        for l,y,d,a,h,x,z,n in list(csv.reader(f))[1:]:
            groups.setdefault((l,int(y)),[]).append((l,int(y),d,a,h,int(x),int(z),int(n)))
    if any((l,y) not in groups for l in TEAMS for y in range(2021,2026)):raise ValueError('Incomplete seed')
    with db:
        for key,g in groups.items(): db.executemany('INSERT INTO results VALUES(?,?,?,?,?,?,?,?)',validate(g,*key))

def coverage(db):
    return [dict(league=l,season=y,games=c,first=f,last=t) for l,y,c,f,t in db.execute('SELECT league,season,count(*),min(day),max(day) FROM results GROUP BY league,season ORDER BY league,season')]

def download(url):
    with urllib.request.urlopen(url,timeout=35) as f:
        raw=f.read(25000001)
    if len(raw)>25000000:raise ValueError('Unexpected feed size')
    return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))

def refresh(db):
    today=dt.date.today()
    for league,url in [('NFL',NFL),('NBA',NBA)]:
        try:
            for season in range(2026,today.year+int(today.month>=8)):
                source=download(url.format(season+1))
                games=list(normalize(source,league,season))
                if not games: raise ValueError('No completed games')
                store(db,league,season,games)
                print(league,season,len(games),'regular-season games',flush=True)
        except Exception as exc:print(league,'update incomplete. Retained saved records.',exc,flush=True)

def matchup(ticker):
    m=re.fullmatch(r'KX(NBA|NFL)GAME-(\d{2}[A-Z]{3}\d{2})([A-Z]{4,8})-([A-Z]{2,4})',ticker)
    if not m:return
    l,d,pick,code=m.groups()
    try:day=dt.datetime.strptime(d,'%y%b%d').date()
    except ValueError:return
    pairs=[(team(l,pick[:i]),team(l,pick[i:])) for i in range(2,len(pick)-1)]
    pairs=[p for p in pairs if set(p)<=TEAMS[l] and len(set(p))==2 and team(l,code) in p]
    if len(pairs)!=1:return
    a,h=pairs[0]
    return l,day,a,h,team(l,code)

def report(db,ticker,today=None):
    parts=matchup(ticker)
    if not parts:return
    l,date,a,h,t=parts
    cutoff=min(date,today or dt.datetime.now(dt.timezone.utc).date())
    opp=h if t==a else a
    rows=db.execute('SELECT day,away,home,away_pts,home_pts,neutral,season FROM results WHERE league=? AND day<? AND (away=? OR home=?) ORDER BY day DESC',(l,str(cutoff),t,t)).fetchall()
    def record(g):
        wins=sum((x>z if v==t else z>x) for _,v,_,x,z,_,_ in g)
        ties=sum(x==z for _,_,_,x,z,_,_ in g)
        return f'{wins}–{len(g)-wins-ties}'+(f'–{ties}' if l=='NFL' else '') if g else 'No games'
    current=date.year-int(date.month<8)
    loc='home' if t==h else 'away'
    season=[r for r in rows if r[6]==current]
    recent=[r for r in rows if (cutoff-dt.date.fromisoformat(r[0])).days<=14]
    return dict(league=l,day=str(date),team=t,opponent=opp,venue=loc,as_of=rows[0][0] if rows else None,
        season=record(season),venue_record=record([r for r in season if not r[5] and (r[2]==t)==(t==h)]),
        last_10=record(rows[:10]),meetings=record([r for r in rows if opp in r[1:3]]),
        prior_14_days=len(recent),games=len(rows),cutoff=str(cutoff))
