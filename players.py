"""Local regular-season box scores. SQLite guest tables live alongside history.results."""
import csv,datetime as dt,gzip,io,json,sqlite3,unicodedata,urllib.request
from pathlib import Path
from collections import defaultdict,Counter
from zoneinfo import ZoneInfo
import history
ROOT=Path(__file__).resolve().parent
NBA='https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_player_boxscores/player_box_{}.csv'
NFL='https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{}.csv.gz'
SNAPS='https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_new_{}.csv.gz'
SCHEMA="""
CREATE TABLE IF NOT EXISTS box(
 lg TEXT, day TEXT, club TEXT, opponent TEXT, pid TEXT, name TEXT, lookup TEXT, pos TEXT,
 load INT, pts INT, reb INT, ast INT, triples INT, tpa INT, fga INT, fta INT, tov INT, oreb INT, starter INT,
 passyd INT, rushyd INT, recyd INT, catches INT, att INT, rush INT, targets INT, offensive INT, defensive INT,
 passtd INT, rushtd INT, rectd INT, longrush INT, longrec INT,
 stl INT, blk INT, fgm INT, ftm INT, dreb INT, pf INT, pm INT,
 comp INT, ints INT, sacks_taken INT, pass_fd INT, rush_fd INT, rec_fd INT, fuml INT,
 fgm_k INT, fg_att INT, patm INT, fg_long INT,
 def_sacks REAL, tkl_solo INT, tkl_ast INT, tfl REAL, def_int INT, pdef INT, qb_hits INT, ff INT,
 PRIMARY KEY(lg,day,club,pid)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_team ON box(lg,club,day);
CREATE INDEX IF NOT EXISTS by_name ON box(lg,lookup,day);
CREATE INDEX IF NOT EXISTS by_pid ON box(lg,pid,day);
CREATE TABLE IF NOT EXISTS schedule(lg TEXT,day TEXT,away TEXT,home TEXT,start TEXT,venue TEXT,roof TEXT,surface TEXT,temperature TEXT,wind TEXT,neutral INT,extra INT, PRIMARY KEY(lg,day,away,home)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS availability(lg TEXT,day TEXT,club TEXT,note TEXT, PRIMARY KEY(lg,day,club)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS build_info(k TEXT PRIMARY KEY, v TEXT);
"""
def norm(name):
    return ''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if c.isalnum())
def numbers(row,cols):
    return [int(float(row[c])) if row.get(c) not in ('','NA',None) else None for c in cols.split()]

def nba(rows,valid):
    for r in rows:
        t=history.team('NBA',r['team_abbreviation'])
        o=history.team('NBA',r['opponent_team_abbreviation'])
        d=r['game_date']
        if (d,t,o) not in valid or r['did_not_play'].lower()!='false':continue
        name=r['athlete_display_name']
        stats=numbers(r,'minutes points rebounds assists three_point_field_goals_made three_point_field_goals_attempted field_goals_attempted free_throws_attempted turnovers offensive_rebounds')
        if not name or not r['athlete_id'] or None in stats[:6] or stats[4]>stats[5]:continue
        yield ['NBA',d,t,o,r['athlete_id'],name,norm(name),r['athlete_position_abbreviation'],*stats,int(r['starter'].lower()=='true'),*([None]*14)]

def nfl(snaps,stats,days):
    byid={(r['week'],r['team'],r['player_id']):r for r in stats if r['season_type']=='REG'}
    for r in snaps:
        if r['game_type']!='REG' or r['game_id'] not in days:continue
        off,de,st=numbers(r,'offense_snaps defense_snaps st_snaps')
        if None in (off,de,st) or off+de+st<1:continue
        pid=r['gsis_id']
        s=byid.get((r['week'],r['team'],pid),{})
        name=s.get('player_display_name') or r['player']
        if not name or not pid:continue
        stats=numbers(s,'passing_yards rushing_yards receiving_yards receptions attempts carries targets')
        tds=numbers(s,'passing_tds rushing_tds receiving_tds')
        yield ['NFL',days[r['game_id']],history.team('NFL',r['team']),history.team('NFL',r['opponent']),pid,name,norm(name),r['position'],off+de+st,*([None]*10),*stats,off,de,*tds,None,None]

def fixtures(lg,rows,valid):
    for r in rows:
        if lg=='NBA':
            if r['season_type']!='2' or r['status_type_name'] not in ('STATUS_SCHEDULED','STATUS_FINAL'):continue
            a,h=[history.team(lg,r[k+'_abbreviation']) for k in ('away','home')]
            if {a,h}-history.TEAMS[lg] or 'championship' in r['notes_headline'].lower():continue
            day=r['game_date']
            if r['status_type_name']=='STATUS_FINAL' and (day,a,h) not in valid:continue
            yield [lg,day,a,h,r['date'],r['venue_full_name'],'indoors','court','','',int(r['neutral_site'].lower()=='true'),max(0,int(float(r['status_period'] or 0))-4)]
        else:
            if r['game_type']!='REG' or int(r['season'])<2021 or not r['gametime']:continue
            a,h=[history.team(lg,r[k+'_team']) for k in ('away','home')]
            day=r['gameday']
            start=dt.datetime.fromisoformat(day+'T'+r['gametime']).replace(tzinfo=ZoneInfo('America/New_York')).astimezone(dt.timezone.utc).isoformat()
            yield [lg,day,a,h,start,r['stadium'],r['roof'],r['surface'],r['temp'],r['wind'],int(r['location']=='Neutral'),int(r['overtime'] or 0)]

def load_season(db,lg,year,source,boxes,snaps=None):
    valid={(d,u,v) for d,a,h in db.execute('SELECT day,away,home FROM results WHERE league=? AND season=?',(lg,year)) for u,v in [(a,h),(h,a)]}
    if not valid:raise ValueError('Need final scores first')
    schedule=list(fixtures(lg,source,valid))
    if lg=='NBA': rows=nba(boxes,valid)
    else:
        days={r['game_id']:r['gameday'] for r in source if int(r['season'])==year and (r['gameday'],history.team(lg,r['away_team']),history.team(lg,r['home_team'])) in valid}
        rows=nfl(snaps,boxes,days)
    records=list(rows)
    if not records:raise ValueError('Empty player feed')
    if any(tuple(r[1:4]) not in valid for r in records):raise ValueError('Player team mismatch')
    if len({(r[1],r[2],r[4]) for r in records})!=len(records):raise ValueError('Duplicate player game')
    migrate(db)
    with db:
        db.executemany('INSERT OR REPLACE INTO schedule VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',schedule)
        db.executemany(
            'INSERT OR REPLACE INTO box(lg,day,club,opponent,pid,name,lookup,pos,load,pts,reb,ast,triples,tpa,fga,fta,tov,oreb,starter,'
            'passyd,rushyd,recyd,catches,att,rush,targets,offensive,defensive,passtd,rushtd,rectd,longrush,longrec) '
            'VALUES('+','.join('?'*33)+')',records)
    print(lg,year,len(records),'player lines •',len({tuple(r[1:4]) for r in records}),'of',len(valid),'team games',flush=True)

def fetch(url):
    with urllib.request.urlopen(url,timeout=70) as response:
        raw=response.read(45000001)
    if len(raw)>45000000:raise ValueError('Unexpected file size')
    if url.endswith('.gz'):raw=gzip.decompress(raw)
    return csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))

def refresh_longs(db,years):
    """Stream nflverse play-by-play to populate exact game-level longrush and longrec."""
    migrate(db)
    for year in years:
        url=f'https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{year}.csv.gz'
        rush_max={}; rec_max={}
        with urllib.request.urlopen(url,timeout=120) as resp:
            with gzip.GzipFile(fileobj=resp) as gz:
                reader=csv.DictReader(io.TextIOWrapper(gz,encoding='utf-8-sig',errors='replace'))
                for r in reader:
                    if r.get('season_type')!='REG':continue
                    day=r.get('game_date')
                    club=history.team('NFL',r.get('posteam') or '')
                    if not day or not club:continue
                    if r.get('rush_attempt')=='1' and r.get('rusher_player_id') and r.get('rushing_yards') not in ('','NA',None):
                        try:
                            y=int(float(r['rushing_yards']))
                            k=(day,club,r['rusher_player_id'])
                            if k not in rush_max or y>rush_max[k]:rush_max[k]=y
                        except ValueError:pass
                    if r.get('complete_pass')=='1' and r.get('receiver_player_id') and r.get('receiving_yards') not in ('','NA',None):
                        try:
                            y=int(float(r['receiving_yards']))
                            k=(day,club,r['receiver_player_id'])
                            if k not in rec_max or y>rec_max[k]:rec_max[k]=y
                        except ValueError:pass
        with db:
            db.executemany("UPDATE box SET longrush=? WHERE lg='NFL' AND day=? AND club=? AND pid=?",
                           [(v,d,c,p) for (d,c,p),v in rush_max.items()])
            db.executemany("UPDATE box SET longrec=? WHERE lg='NFL' AND day=? AND club=? AND pid=?",
                           [(v,d,c,p) for (d,c,p),v in rec_max.items()])
            # Players with 0 carries / 0 catches get 0 (only where stats exist)
            db.execute("UPDATE box SET longrush=0 WHERE lg='NFL' AND longrush IS NULL AND rush=0 AND day LIKE ?",(f'{year}%',))
            db.execute("UPDATE box SET longrec=0 WHERE lg='NFL' AND longrec IS NULL AND catches=0 AND day LIKE ?",(f'{year}%',))
        print(f'NFL {year} longs: {len(rush_max)} rushers, {len(rec_max)} receivers',flush=True)

def refresh(db):
    today=dt.date.today()
    for lg in ('NBA','NFL'):
        try:
            years=list(range(2026,today.year+int(today.month>=8)))
            for y in years:
                if lg=='NBA':load_season(db,lg,y,list(fetch(history.NBA.format(y+1))),fetch(NBA.format(y+1)))
                else:load_season(db,lg,y,list(fetch(history.NFL)),fetch(NFL.format(y)),fetch(SNAPS.format(y)))
            if lg=='NFL':refresh_longs(db,years)
            refresh_extra_stats(db,years,leagues=(lg,))
        except Exception as err:print(lg,'player refresh incomplete:',err,flush=True)

def active(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='box'").fetchone() is not None

def find(db,lg,name,cut,team=None):
    if not active(db):return None
    ids=db.execute('SELECT DISTINCT pid FROM box WHERE lg=? AND lookup=? AND day<?',(lg,norm(name),cut)).fetchall()
    if len(ids)>1 and team:
        ids=[i for i in ids if db.execute('SELECT 1 FROM box WHERE lg=? AND club=? AND pid=? AND day<?',(lg,team,i[0],cut)).fetchone()]
    return ids[0][0] if len(ids)==1 else None

def prior(db,name,cut):
    pid=find(db,'NBA',name,cut)
    if not pid:return []
    return db.execute("SELECT day,load,tpa,triples FROM box WHERE lg='NBA' AND pid=? AND day<? ORDER BY day DESC LIMIT 50",(pid,cut)).fetchall()

EXTRA_NBA_COLS = [('stl','INT'),('blk','INT'),('fgm','INT'),('ftm','INT'),('dreb','INT'),('pf','INT'),('pm','INT')]
EXTRA_NFL_COLS = [('comp','INT'),('ints','INT'),('sacks_taken','INT'),('pass_fd','INT'),('rush_fd','INT'),('rec_fd','INT'),
                  ('fuml','INT'),('fgm_k','INT'),('fg_att','INT'),('patm','INT'),('fg_long','INT'),
                  ('def_sacks','REAL'),('tkl_solo','INT'),('tkl_ast','INT'),('tfl','REAL'),('def_int','INT'),
                  ('pdef','INT'),('qb_hits','INT'),('ff','INT')]

def migrate(db):
    cols={r[1] for r in db.execute('PRAGMA table_info(box)')}
    if not cols:return
    with db:
        for col in ('passtd','rushtd','rectd','longrush','longrec'):
            if col not in cols:db.execute(f'ALTER TABLE box ADD COLUMN {col} INT')
        for col,typ in EXTRA_NBA_COLS+EXTRA_NFL_COLS:
            if col not in cols:db.execute(f'ALTER TABLE box ADD COLUMN {col} {typ}')

def _num_opt(r,k,real=False):
    v=r.get(k)
    if v in ('','NA',None): return None
    try: return float(v) if real else int(float(v))
    except ValueError: return None

def refresh_extra_stats(db,years,leagues=('NBA','NFL')):
    """Backfill/refresh steals, blocks, FGM/FTM, completions, INTs, sacks, tackles, kickers, 1st downs, fumbles."""
    migrate(db)
    if 'NBA' in leagues:
        for y in years:
            try:
                rows=[]
                for r in fetch(NBA.format(y+1)):
                    if r['did_not_play'].lower()!='false' or not r['athlete_id']: continue
                    t=history.team('NBA',r['team_abbreviation'])
                    rows.append((_num_opt(r,'steals'),_num_opt(r,'blocks'),_num_opt(r,'field_goals_made'),
                                 _num_opt(r,'free_throws_made'),_num_opt(r,'defensive_rebounds'),
                                 _num_opt(r,'fouls'),_num_opt(r,'plus_minus'),r['game_date'],t,r['athlete_id']))
                with db:
                    db.executemany("UPDATE box SET stl=?,blk=?,fgm=?,ftm=?,dreb=?,pf=?,pm=? WHERE lg='NBA' AND day=? AND club=? AND pid=?",rows)
                print(f'NBA {y} extra stats updated: {len(rows)} rows',flush=True)
            except Exception as err:
                print(f'NBA {y} extra stats skipped:',err,flush=True)
    if 'NFL' in leagues:
        for y in years:
            try:
                src=list(fetch(history.NFL))
                days={r['game_id']:r['gameday'] for r in src if int(r['season'])==y}
                rows=[]
                for r in fetch(NFL.format(y)):
                    if r['season_type']!='REG' or r['game_id'] not in days or not r['player_id']: continue
                    d=days[r['game_id']]; t=history.team('NFL',r['team'])
                    rows.append((
                        _num_opt(r,'completions'),_num_opt(r,'passing_interceptions'),_num_opt(r,'sacks_suffered'),
                        _num_opt(r,'passing_first_downs'),_num_opt(r,'rushing_first_downs'),_num_opt(r,'receiving_first_downs'),
                        _num_opt(r,'fumbles_lost_total'),_num_opt(r,'fg_made'),_num_opt(r,'fg_att'),
                        _num_opt(r,'pat_made'),_num_opt(r,'fg_long'),
                        _num_opt(r,'def_sacks',True),_num_opt(r,'def_tackles_solo'),
                        _num_opt(r,'def_tackles_with_assist') or _num_opt(r,'def_tackle_assists'),
                        _num_opt(r,'def_tackles_for_loss',True),_num_opt(r,'def_interceptions'),
                        _num_opt(r,'def_pass_defended'),_num_opt(r,'def_qb_hits'),_num_opt(r,'def_fumbles_forced'),
                        d,t,r['player_id'],
                    ))
                with db:
                    db.executemany(
                        "UPDATE box SET comp=?,ints=?,sacks_taken=?,pass_fd=?,rush_fd=?,rec_fd=?,fuml=?,"
                        "fgm_k=?,fg_att=?,patm=?,fg_long=?,def_sacks=?,tkl_solo=?,tkl_ast=?,tfl=?,def_int=?,pdef=?,qb_hits=?,ff=? "
                        "WHERE lg='NFL' AND day=? AND club=? AND pid=?",rows)
                print(f'NFL {y} extra stats updated: {len(rows)} rows',flush=True)
            except Exception as err:
                print(f'NFL {y} extra stats skipped:',err,flush=True)

STAT_SQL={'pts':'pts','reb':'reb','ast':'ast','triples':'triples',
          'tpa':'tpa','fga':'fga','fta':'fta','tov':'tov','oreb':'oreb','load':'load',
          'stl':'stl','blk':'blk','fgm':'fgm','ftm':'ftm','dreb':'dreb','pf':'pf','pm':'pm',
          'stocks':'CASE WHEN stl IS NOT NULL AND blk IS NOT NULL THEN stl+blk END',
          'dd':'CASE WHEN pts IS NOT NULL AND reb IS NOT NULL AND ast IS NOT NULL THEN CASE WHEN ((pts>=10)+(reb>=10)+(ast>=10)+(COALESCE(stl,0)>=10)+(COALESCE(blk,0)>=10))>=2 THEN 1 ELSE 0 END END',
          'trd':'CASE WHEN pts IS NOT NULL AND reb IS NOT NULL AND ast IS NOT NULL THEN CASE WHEN ((pts>=10)+(reb>=10)+(ast>=10)+(COALESCE(stl,0)>=10)+(COALESCE(blk,0)>=10))>=3 THEN 1 ELSE 0 END END',
          'pra':'CASE WHEN pts IS NOT NULL AND reb IS NOT NULL AND ast IS NOT NULL THEN pts+reb+ast END',
          'pr':'CASE WHEN pts IS NOT NULL AND reb IS NOT NULL THEN pts+reb END',
          'pa':'CASE WHEN pts IS NOT NULL AND ast IS NOT NULL THEN pts+ast END',
          'ra':'CASE WHEN reb IS NOT NULL AND ast IS NOT NULL THEN reb+ast END',
          'nba_fs':'CASE WHEN pts IS NOT NULL AND reb IS NOT NULL AND ast IS NOT NULL AND stl IS NOT NULL AND blk IS NOT NULL AND tov IS NOT NULL THEN pts + 1.2*reb + 1.5*ast + 3.0*stl + 3.0*blk - tov END',
          'nfl_fs':'CASE WHEN (passyd IS NOT NULL OR rushyd IS NOT NULL OR recyd IS NOT NULL) THEN 0.04*COALESCE(passyd,0) + 4*COALESCE(passtd,0) - COALESCE(ints,0) + 0.1*COALESCE(rushyd,0) + 6*COALESCE(rushtd,0) + 0.1*COALESCE(recyd,0) + 6*COALESCE(rectd,0) + COALESCE(catches,0) - COALESCE(fuml,0) END',
          'passyd':'passyd','rushyd':'rushyd','recyd':'recyd','catches':'catches',
          'att':'att','rush':'rush','targets':'targets',
          'comp':'comp','ints':'ints','sacks_taken':'sacks_taken',
          'pass_fd':'pass_fd','rush_fd':'rush_fd','rec_fd':'rec_fd','fuml':'fuml',
          'fgm_k':'fgm_k','fg_att':'fg_att','patm':'patm','fg_long':'fg_long',
          'kick_pts':'CASE WHEN fgm_k IS NOT NULL AND patm IS NOT NULL THEN 3*fgm_k+patm END',
          'def_sacks':'def_sacks','tkl_solo':'tkl_solo','tkl_ast':'tkl_ast',
          'tackles':'CASE WHEN tkl_solo IS NOT NULL THEN tkl_solo+COALESCE(tkl_ast,0) END',
          'tfl':'tfl','def_int':'def_int','pdef':'pdef','qb_hits':'qb_hits','ff':'ff',
          'rushrec':'CASE WHEN rushyd IS NOT NULL AND recyd IS NOT NULL THEN rushyd+recyd END',
          'passrush':'CASE WHEN passyd IS NOT NULL AND rushyd IS NOT NULL THEN passyd+rushyd END',
          'passtd':'passtd','rushtd':'rushtd','rectd':'rectd',
          'longrush':'longrush','longrec':'longrec',
          'offsnaps':'offensive','defsnaps':'defensive',
          'anytd':'CASE WHEN rushtd IS NOT NULL AND rectd IS NOT NULL THEN rushtd+rectd END',
          'totaltd':'CASE WHEN passtd IS NOT NULL AND rushtd IS NOT NULL AND rectd IS NOT NULL THEN passtd+rushtd+rectd END'}

def prior_stat(db,lg,name,stat,cut):
    if lg not in ('NBA','NFL') or stat not in STAT_SQL or not active(db):return []
    pid=find(db,lg,name,cut)
    if not pid:return []
    expr=STAT_SQL[stat]
    rows=db.execute(f"SELECT day,load,{expr} FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT 50",(lg,pid,cut)).fetchall()
    return [r for r in rows if r[2] is not None]

def game_log(db,lg,pid,cut):
    if lg=='NBA':
        cols='day,club,opponent,load,pts,reb,ast,triples,tpa'
        names=cols.split(',')
    else:
        cols='day,club,opponent,load,passyd,rushyd,recyd,catches,passtd,rushtd,rectd,CASE WHEN rushtd IS NOT NULL AND rectd IS NOT NULL THEN rushtd+rectd END AS anytd'
        names=['day','club','opponent','load','passyd','rushyd','recyd','catches','passtd','rushtd','rectd','anytd']
    rows=db.execute(f'SELECT {cols} FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT 50',(lg,pid,cut))
    return [dict(zip(names,r)) for r in rows]

def audit(db):
    return [dict(league=l,season=y,lines=n,athletes=c,first=f,last=t,team_games=k,expected=m*2)
        for l,y,n,c,f,t,k,m in db.execute("""WITH grouped AS (
        SELECT league, season,count(*) n FROM results GROUP BY 1,2)
        SELECT lg, r.season,count(*),count(distinct pid),min(b.day),max(b.day),count(distinct b.day||club),g.n
        FROM box b JOIN results r ON lg=r.league AND b.day=r.day AND b.club IN(r.home,r.away)
        JOIN grouped g ON g.league=r.league AND g.season=r.season
        GROUP BY 1,2 ORDER BY 1,2""")]

def bootstrap():
    """Expand the read-only seed once. Never replace an existing user DB."""
    import lzma,shutil,tempfile,os
    dest=ROOT/'history.sqlite'
    if not dest.exists():
        print('Preparing local player database. First startup may take a minute.',flush=True)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            target=Path(folder)/'seed.sqlite'
            with lzma.open(ROOT/'pack.db.xz') as src, target.open('wb') as out:shutil.copyfileobj(src,out)
            temp=sqlite3.connect(target)
            try:
                temp.execute('PRAGMA temp_store=MEMORY')
                temp.executescript(SCHEMA)
                if temp.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('Seed check failed')
            finally:temp.close()
            try:os.link(target,dest)
            except FileExistsError:pass
            except OSError:
                if not dest.exists():os.rename(target,dest)
    with sqlite3.connect(dest) as db:
        if not active(db):raise RuntimeError('Please extract into a fresh folder. Keep the older release separate.')
        migrate(db)
    db.close()

PROPS={'NBA3PT':'triples','NBAPTS':'pts','NBAREB':'reb','NBAAST':'ast',
       'NFLPASSYDS':'passyd','NFLRUSHYDS':'rushyd','NFLRSHYDS':'rushyd','NFLRECYDS':'recyd','NFLREC':'catches',
       'NFLPASSTDS':'passtd','NFLTD':'anytd','NFLLONGRUSH':'longrush','NFLLONGREC':'longrec'}
def prop(db,m,side,today=None):
    """Require exact athlete and threshold matches and handle missing stat lines explicitly."""
    import re
    match=re.fullmatch(r'KX([A-Z0-9]+)-(\d\d[A-Z]{3}\d\d)([A-Z]+)-([A-Z0-9]+)-(\d+)',m['ticker'])
    if not match or match[1] not in PROPS or side not in ('yes','no') or not active(db):return
    label=re.fullmatch(r"([\w .’'\-]+?):\s+(\d+)\+(?: .*)?",m.get('yes_sub_title') or m.get('title') or '')
    if not label or int(label[2])!=int(match[5]):return
    threshold=int(label[2])
    if m.get('floor_strike') is not None and float(m['floor_strike'])!=threshold-.5:return
    lg=match[1][:3]
    day=dt.datetime.strptime(match[2],'%y%b%d').date()
    cut=min(day,today or dt.datetime.now(dt.timezone.utc).date())
    pid=find(db,lg,label[1],str(cut))
    if not pid:return
    # The team's prefix must agree with the last recorded club. Withhold after unconfirmed transfers.
    logs=game_log(db,lg,pid,str(cut))
    if not logs:return
    club=logs[0]['club']
    codes=[club]+[k for k,v in history.ALIAS[lg].items() if v==club]
    game_keys=['KX'+lg+'GAME-'+match[2]+match[3]+'-'+t for t in codes if match[4].startswith(t)]
    game_key=next((k for k in game_keys if history.matchup(k)),None)
    if not game_key:return
    col=PROPS[match[1]]
    good=[r for r in logs if r[col] is not None]
    if not good:return
    n=len(good)
    hits=sum((r[col]>=threshold)==(side=='yes') for r in good)
    message=f'Historical only • {hits}/{n} appearances ({hits/n:.1%})' if n>=20 else f'Only {n} appearances with usable stats. Minimum 20 for a rate.'
    if len(logs)>n:message+=f' Missing stats in {len(logs)-n} of the last {len(logs)} appearances.'
    return dict(game_key=game_key,history=message,player=dict(league=lg,id=pid,cutoff=str(cut),name=label[1],team=club,field=col,
                day=str(day),games=n,hits=hits,rate=round(hits/n,6),threshold=threshold,side=side,
                average=round(sum(r[col] for r in good)/n,2),last=good[0]['day']))

def update_availability(db,lg):
    sport='basketball/nba' if lg=='NBA' else 'football/nfl'
    with urllib.request.urlopen('https://site.api.espn.com/apis/site/v2/sports/'+sport+'/injuries',timeout=20) as f:
        data=json.loads(f.read(25000000))
    day=dt.datetime.fromisoformat(data['timestamp'].replace('Z','+00:00')).date().isoformat()
    mapping=json.loads((ROOT/'teams.json').read_text())[lg]
    groups=[]
    for r in data['injuries']:
        if r['displayName'] not in mapping:continue
        ids=defaultdict(set)
        for item in r['injuries']:
            state=item.get('status')
            if state in ('Out','Questionable','Doubtful','Injured Reserve','Day-To-Day'):
                identity=(item.get('athlete') or {}).get('id') or item.get('id')
                if identity:ids[state].add(identity)
        if ids:groups.append((lg,day,mapping[r['displayName']],', '.join(f'{len(v)} {s.lower()}' for s,v in sorted(ids.items()))))
    if not groups:raise ValueError('No availability summaries')
    with db:db.executemany('INSERT OR REPLACE INTO availability VALUES(?,?,?,?)',groups)
    print(lg,'availability summaries',day,len(groups),flush=True)
