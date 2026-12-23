"""Single-user local NBA historical replay. Python 3.10+."""
import history,players,features
import csv, datetime as dt, json, math, pathlib, re, sqlite3, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT=pathlib.Path(__file__).resolve().parent
def date(s): return dt.date.fromisoformat(s)
def connect(path):
    db=sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS games(day TEXT, available TEXT, player TEXT, mins REAL, attempts INTEGER, made INTEGER, PRIMARY KEY(day,player))")
    return db

def ingest(db,path):
    seen=set()
    with open(path,encoding='utf-8-sig',newline='') as f,db:
        for r in csv.DictReader(f):
            day,available=date(r['day']),date(r['available'])
            name=r['player'].strip().casefold()
            m,a,k=float(r['minutes']),int(r['attempts']),int(r['made'])
            if not (name and available>=day and 0<=m<=100 and 0<=k<=a<=100 and (m or not a)):
                raise ValueError(f'Invalid row for {name} on {day}')
            if (day,name) in seen: raise ValueError('Duplicate player day in file')
            seen.add((day,name))
            db.execute('INSERT OR REPLACE INTO games VALUES(?,?,?,?,?,?)',(day.isoformat(),available.isoformat(),name,m,a,k))
    return len(seen)

def parse(line):
    m=re.fullmatch(r"([\w .’'\-]+?)\s+(?:(over|under)\s+(\d{1,2}\.5)|(\d{1,2})\+)\s+(?:made threes|threes|3pm|three-pointers made)",line.strip(),re.I)
    if not m: raise ValueError('Check every leg. Use Player A over 2.5 made threes or Player A 3+ threes.')
    player,side,threshold,count=m.groups()
    return (player.strip().casefold(),(side or 'over').lower(),float(threshold) if threshold else int(count)-.5)

def prior(db,name,cut):
    rows=db.execute('SELECT day,mins,attempts,made FROM games WHERE player=? AND day<? AND available<? AND mins>0 ORDER BY day DESC LIMIT 50',(name,cut,cut)).fetchall()
    return rows if rows else players.prior(db,name,cut)

def analyze(db,q):
    try:
        if not isinstance(q,dict) or not isinstance(q.get('text'),str): raise ValueError('Supply ticket text.')
        raw=q['text'].strip()
        if urlparse(raw).scheme: raise ValueError('Link alone unverified. Import a screenshot or enter all legs.')
        cut=date(str(q.get('day',''))).isoformat()
        lines=[s for s in raw.splitlines() if s.strip()]
        if not 1<=len(lines)<=30: raise ValueError('Enter 1 to 30 selections.')
        legs=[parse(s) for s in lines]
        if q.get('confirmed') is not True: raise ValueError('Confirm all selections, game date and rules first.')
    except ValueError as e: return dict(status='needs_details',summary=str(e))
    reports=[]; joint=None
    for name,side,line in legs:
        rows=prior(db,name,cut)
        n=len(rows)
        report=dict(player=name,side=side,line=line,games=n)
        if n>=20:
            flags=[k>line if side=='over' else k<line for _,_,_,k in rows]
            if len({leg[0] for leg in legs})==1:
                joint=flags if joint is None else [a and b for a,b in zip(joint,flags)]
            p=sum(flags)/n
            z=1.96
            center=(p+z*z/(2*n))/(1+z*z/n)
            radius=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
            report.update(hits=sum(flags),historical_rate=round(p,4),wilson95=[round(center-radius,4),round(center+radius,4)],
                first=rows[-1][0],last=rows[0][0],mean_minutes=round(sum(r[1] for r in rows)/n,2),
                mean_attempts=round(sum(r[2] for r in rows)/n,2))
        reports.append(report)
    return dict(status='historical_only' if all('hits' in r for r in reports) else 'insufficient_data',
        summary='Past hit rates only. No trained prediction. Minimum 20 eligible appearances. Joint rate available only for one player in one game.',
        legs=reports,all_hit_rate=round(sum(joint)/len(joint),4) if joint is not None else None)

def replay(db):
    scores=[]
    for day,name,k in db.execute('SELECT day,player,made FROM games WHERE mins>0 ORDER BY day'):
        rows=prior(db,name,day)
        if len(rows)<20: continue
        p=(1+sum(r[3]>=3 for r in rows))/(len(rows)+2)
        y=int(k>=3)
        scores.append(((p-y)**2,-math.log(p if y else 1-p)))
    return dict(target='3+ made threes, expanding replay capped at 50 appearances',n=len(scores),
        brier=sum(x for x,_ in scores)/len(scores) if scores else None,
        log_loss=sum(x for _,x in scores)/len(scores) if scores else None)

def ocr(data):
    if not data.startswith((b'\x89PNG\r\n\x1a\n',b'\xff\xd8\xff')): raise ValueError('Use PNG or JPEG.')
    return subprocess.run(['tesseract','stdin','stdout','--psm','6'],input=data,capture_output=True,timeout=15,check=True).stdout.decode()

class Handler(BaseHTTPRequestHandler):
    def send(self,data,typ='application/json',code=200):
        self.send_response(code)
        self.send_header('Content-Type',typ+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(data if isinstance(data,bytes) else json.dumps(data).encode())
    def valid(self):
        host=self.headers.get('Host')
        return host in (HOST,'localhost:8768') and self.headers.get('Origin','http://'+str(host))=='http://'+str(host)
    def do_GET(self):
        if self.valid() and self.path=='/database':
            return self.send(COVERAGE)
        if self.valid() and self.path in ('/screen.json','/style.css','/ui.js'):
            return self.send((ROOT/self.path[1:]).read_bytes(),{'/style.css':'text/css','/ui.js':'text/javascript','/screen.json':'application/json'}[self.path])
        if self.valid() and self.path in ('/coverage','/games'):
            from contextlib import closing
            with closing(connect(ROOT/'history.sqlite')) as db:
                if self.path=='/coverage': return self.send(history.coverage(db))
                return self.send([dict(zip(history.FIELDS,r)) for r in db.execute('SELECT * FROM results ORDER BY day DESC')])
        if self.valid() and self.path=='/': return self.send((ROOT/'index.html').read_bytes(),'text/html')
        if self.valid() and self.path=='/manual': return self.send((ROOT/'manual.html').read_bytes(),'text/html')
        if self.valid() and self.path=='/favicon.ico': return self.send(b'',code=204)
        self.send_error(404)
    def do_POST(self):
        if not self.valid() or self.headers.get('X-Local')!='1': return self.send_error(403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=6000000: raise ValueError()
            body=self.rfile.read(size)
            if self.path=='/ocr': return self.send(dict(text=ocr(body)))
            if self.path in ('/context','/log','/forecast','/example'):
                from contextlib import closing
                q=json.loads(body)
                if not isinstance(q,dict):raise ValueError()
                with closing(connect(ROOT/'history.sqlite')) as db:
                    if self.path=='/example':
                        key='KXNBAGAME-26DEC18CHISAS-SAS'
                        return self.send(dict(summary='Offline example using recorded data. No live quote or model forecast.',
                            items=[dict(ticker=key,label='San Antonio vs Chicago',status='Example',
                            record=history.report(db,key),context=features.analyze(db,key))]))
                    if self.path=='/log':
                        cut=min(date(str(q.get('cutoff'))),dt.datetime.now(dt.timezone.utc).date())
                        return self.send(players.game_log(db,str(q.get('league')),str(q.get('pid')),str(cut)))
                    ticker=str(q.get('ticker',''))
                    if not history.matchup(ticker):return self.send(dict(summary='Unrecognized matchup.'),code=400)
                    if self.path=='/forecast':
                        try:report=features.forecast(db,ticker)
                        except (OSError,ValueError,KeyError,IndexError,TypeError): report=None
                        return self.send(report or dict(summary='Forecast unavailable. Only outdoor NFL games in the next 7 days are eligible.'))
                    return self.send(features.analyze(db,ticker))
            if self.path in ('/analyze','/import'):
                from links import resolve
                from contextlib import closing
                q=json.loads(body)
                if not isinstance(q,dict): raise ValueError()
                with closing(connect(':memory:' if demo and self.path=='/analyze' else ROOT/'history.sqlite')) as db:
                    if self.path=='/import':
                        return self.send(resolve(q,db,analyze))
                    if demo: ingest(db,ROOT/'fixture.csv')
                    return self.send(analyze(db,q))
            self.send_error(404)
        except (ValueError,OSError,subprocess.SubprocessError):
            self.send(dict(summary='Check input. OCR requires Tesseract and a PNG/JPEG up to 6 MB.'),code=400)

if __name__=='__main__':
    players.bootstrap()
    with sqlite3.connect(ROOT/'history.sqlite') as seed:
        history.initialize(seed)
        if '--refresh' in sys.argv:
            history.refresh(seed)
            players.refresh(seed)
            for lg in ('NBA','NFL'):
                try:players.update_availability(seed,lg)
                except Exception as e:print(lg,'availability refresh incomplete',e)
            sys.exit()
        COVERAGE=dict(games=history.coverage(seed),boxes=players.audit(seed),
            injuries=seed.execute('SELECT lg,min(day),max(day) FROM availability GROUP BY lg').fetchall())
    seed.close()
    demo='--demo' in sys.argv
    DB=connect(':memory:' if demo else ROOT/'history.sqlite')
    if demo: ingest(DB,ROOT/'fixture.csv')
    if '--import' in sys.argv:
        if demo: sys.exit('Import separately from demo.')
        print(ingest(DB,sys.argv[sys.argv.index('--import')+1]),'rows loaded')
    elif '--replay' in sys.argv: print(replay(DB))
    else:
        DB.close()
        HOST='127.0.0.1:8768'; ORIGIN='http://'+HOST
        print(ORIGIN,'Synthetic demo' if demo else 'Local database',flush=True)
        ThreadingHTTPServer(('127.0.0.1',8768),Handler).serve_forever()
