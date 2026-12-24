"""Public Kalshi market lookup. Never request the pasted URL itself."""
import datetime as dt
import history,features,players
import http.client
import urllib.request, urllib.error
import json
import re
import time
from urllib.parse import parse_qs, urlsplit, unquote

ID=re.compile(r'[A-Z0-9][A-Z0-9_.-]{1,180}')
def identifier(s):
    if not isinstance(s,str) or not ID.fullmatch(s.upper()) or '-' not in s:
        raise ValueError('This link does not identify a supported market. Try the full Kalshi market page.')
    return s.upper()

def unwrap_safelink(raw_url):
    u=urlsplit(raw_url)
    if u.netloc.lower().endswith('.safelinks.protection.outlook.com'):
        inner=parse_qs(u.query).get('url',[])
        if len(inner)!=1 or not inner[0].startswith('https://'):
            raise ValueError('Unrecognized SafeLinks wrapper. Copy the Kalshi URL directly.')
        return urlsplit(inner[0].rstrip('.,)'))
    return u

def parse_link(raw):
    if not isinstance(raw,str) or len(raw)>4096: raise ValueError('Paste one public link.')
    urls=re.findall(r'https://[^\s<>"]+',raw)
    if len(urls)!=1: raise ValueError('Paste one public HTTPS link.')
    u=unwrap_safelink(urls[0].rstrip('.,)'))
    if u.netloc.lower() not in ('kalshi.com','www.kalshi.com'):
        raise ValueError('This provider or short link is unsupported. Copy the full public Kalshi market URL.')
    p=[seg for seg in unquote(u.path).strip('/').split('/') if seg]
    q={k.lower():v for k,v in parse_qs(u.query,keep_blank_values=True).items()}
    if len(p) in (3,4) and p[0]=='s' and p[1]=='m':
        base=identifier(p[2])
        ticker=identifier(p[2]+'-'+p[3]) if len(p)==4 else base
    elif p and p[0] in ('markets','market','events','event','combo','combos'):
        base=identifier(p[-1])
        vals=sum((q.get(k,[]) for k in ('market','market_ticker','marketticker')),[])
        if len(vals)>1: raise ValueError('Multiple market IDs. Copy a single market or combo link.')
        ticker=identifier(vals[0]) if vals else base
    else:
        raise ValueError('Unrecognized Kalshi link. Open the market and copy the full page URL.')
    sides=q.get('side',[])
    if sides and (len(sides)!=1 or sides[0].lower() not in ('yes','no')): raise ValueError('Unclear selection side.')
    return base,ticker,sides[0].lower() if sides else ''

def request(path,deadline):
    left=deadline-time.monotonic()
    if left<=0: raise TimeoutError()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args): return None
    try:
        with urllib.request.build_opener(NoRedirect()).open('https://external-api.kalshi.com/trade-api/v2/'+path,timeout=min(9,left)) as res:
            payload=res.read(4000001)
            if len(payload)>4000000:raise OSError()
            return json.loads(payload)
    except urllib.error.HTTPError as err:
        if err.code==404:return None
        raise

def describe(m,side,db,analyze,choose=False):
    ticker=identifier(m['ticker'])
    label=' · '.join(dict.fromkeys(x for x in [m.get('title'),m.get('yes_sub_title') or m.get('subtitle')] if x))
    rules=' '.join(filter(None,[m.get('rules_primary'),m.get('rules_secondary')]))
    card=dict(ticker=ticker,label=label or ticker,side=side,status=m.get('status',''),rules=rules,choose=choose)
    if m.get('status')=='active':
        prices=[s.upper()+' $'+str(m[s+'_ask_dollars']) for s in ('yes','no') if m.get(s+'_ask_dollars') and (not side or side==s)]
        if prices:card['quote']='Current ask • '+' / '.join(prices)+' • fetched '+dt.datetime.now(dt.timezone.utc).strftime('%H:%M UTC')
    key=re.fullmatch(r'KXNBA3PT-(\d\d[A-Z]{3}\d\d)[A-Z]+-[A-Z0-9]+-(\d+)',ticker)
    if side:
        line=players.prop(db,m,side)
        if line:
            card.update(line)
            card['context']=features.analyze(db,line['game_key'])
            return card
    if side and key and not players.active(db):
        short=m.get('yes_sub_title') or m.get('subtitle') or ''
        hit=re.fullmatch(r"([\w .’'\-]+?):?\s+(\d+)\+(?: made threes| threes| made three-pointers)?",short,re.I)
        if hit and int(hit[2])==int(key[2]):
            day=dt.datetime.strptime(key[1],'%y%b%d').date()
            cutoff=min(day,dt.datetime.now(dt.timezone.utc).date())
            query=dict(day=str(cutoff),confirmed=True,text=f"{hit[1]} {'over' if side=='yes' else 'under'} {int(key[2])-.5} threes")
            rr=analyze(db,query)
            if rr.get('legs'):
                row=rr['legs'][0]
                card['history']=(f"Historical only • {row['hits']}/{row['games']} appearances ({100*row['historical_rate']:.1f}%)" if 'hits' in row else f"{row['games']} prior appearances available. Import at least 20 for historical results.")
    if side and history.matchup(ticker):
        card['record']=history.report(db,ticker)
        if players.active(db):
            card['context']=features.analyze(db,ticker)
        return card
    if side and 'history' not in card:card['history']='Market details only. No verified history for this selection.'
    return card

def resolve(q,db,analyze,fetch=request):
    deadline=time.monotonic()+24
    try:
        base,ticker,side=parse_link(q.get('url'))
        def get_market(key):
            data=fetch('markets/'+identifier(key),deadline)
            if data is None:return None
            m=data['market']
            if m['ticker']!=key: raise ValueError('Market identifier mismatch.')
            return m
        m=get_market(ticker)
        if m and base not in (ticker,m.get('event_ticker')): raise ValueError('Event and market do not match.')
        title=''
        if not m:
            if base!=ticker:raise ValueError('This selection is unavailable.')
            data=fetch('events/'+base+'?with_nested_markets=true',deadline)
            if not data:raise ValueError('No public market was found. Check the full link or share a screenshot.')
            event=data['event']
            if event['event_ticker']!=base:raise ValueError('Event identifier mismatch.')
            title=event.get('title',base)
            options=event.get('markets') or data.get('markets') or []
            if not options:raise ValueError('This event has no available selections.')
            if not q.get('ticker'):
                return dict(status='needs_details',title=title,summary='This link opens an event. Select your market and side below.',items=[describe(x,'',db,analyze,True) for x in options])
            m=next((x for x in options if x['ticker']==q.get('ticker')),None)
            if not m: raise ValueError('That selection is no longer listed.')
            side=''
        if q.get('ticker'):
            if m['ticker']!=q['ticker'] or q.get('side') not in ('yes','no'):raise ValueError('Invalid selection.')
            side=q['side']
        legs=m.get('mve_selected_legs') or []
        implied=bool(legs and not side)
        if implied:side='yes'
        cards=[describe(m,side,db,analyze,not side)]
        if legs:
            cards[0].pop('history',None)
            cards[0]['switch']='no' if side=='yes' else 'yes'
            if m.get('yes_ask_dollars')==m.get('no_ask_dollars')=='1.0000':cards[0].pop('quote',None)
        if legs:
            if len(legs)>30:raise ValueError('This combo exceeds 30 legs.')
            for leg in legs:
                s=leg['side'].lower()
                child=get_market(identifier(leg['market_ticker']))
                if not child or s not in ('yes','no') or leg.get('event_ticker',child['event_ticker'])!=child['event_ticker']:
                    raise ValueError('Could not verify every leg. Share the complete slip.')
                cards.append(describe(child,s,db,analyze))
        message='Market checked. No trained probability available.' if side else 'Choose your side. The link did not specify Yes or No.'
        if legs:
            message=('Showing the listed combo by default. Your link omitted the overall side.' if implied else ('Reviewing the listed combo.' if side=='yes' else 'Reviewing No on the whole combo. Original leg definitions are shown below.'))
            message+=f" {len(legs)} component selections. Allowed misses: {m.get('allowed_leg_misses','unspecified')}. No combined estimate."
        return dict(status='imported' if side else 'needs_details',title=title or 'Kalshi',summary=message,items=cards)
    except (OSError,http.client.HTTPException,KeyError,TypeError,AttributeError,json.JSONDecodeError):
        return dict(status='unavailable',summary='Kalshi lookup failed or timed out. Retry or use the screenshot option.')
    except ValueError as exc:return dict(status='needs_details',summary=str(exc))
