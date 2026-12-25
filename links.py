"""Public Kalshi & Polymarket market lookup. Never request pasted URLs directly."""
import datetime as dt
import history,features,players,model
import http.client
import urllib.request, urllib.error
import json
import math
import re
import time
from collections import defaultdict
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

SLUG=re.compile(r'[a-z0-9][a-z0-9-]{1,180}')
KNOWN_BOOKS={
    'draftkings.com':'DraftKings','dkng.co':'DraftKings',
    'fanduel.com':'FanDuel','fd.app':'FanDuel',
    'prizepicks.com':'PrizePicks','prizepicks.onelink.me':'PrizePicks',
    'underdogfantasy.com':'Underdog','ud.app':'Underdog',
    'betmgm.com':'BetMGM','caesars.com':'Caesars',
    'espnbet.com':'ESPN BET','sleeper.com':'Sleeper','sleeper.app':'Sleeper',
}

def book_name(host):
    h=host.lower().removeprefix('www.').removeprefix('sportsbook.').removeprefix('app.')
    for domain,name in KNOWN_BOOKS.items():
        if h==domain or h.endswith('.'+domain): return name
    return None

def parse_polymarket(u):
    p=[seg for seg in unquote(u.path).strip('/').split('/') if seg]
    if len(p)>=2 and p[0] in ('event','events') and SLUG.fullmatch(p[1].lower()):
        return ('event',p[1].lower(),p[2].lower() if len(p)>=3 and SLUG.fullmatch(p[2].lower()) else '')
    if len(p)>=2 and p[0] in ('market','markets') and SLUG.fullmatch(p[1].lower()):
        return ('market',p[1].lower(),'')
    raise ValueError('Unrecognized Polymarket link. Copy the full /event/... or /market/... URL.')

def request_url(url,deadline):
    left=deadline-time.monotonic()
    if left<=0: raise TimeoutError()
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args): return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(url,timeout=min(9,left)) as res:
            payload=res.read(4000001)
            if len(payload)>4000000:raise OSError()
            return json.loads(payload)
    except urllib.error.HTTPError as err:
        if err.code==404:return None
        raise

def request(path,deadline):
    return request_url('https://external-api.kalshi.com/trade-api/v2/'+path,deadline)

def resolve_polymarket(u,deadline,fetch_url=request_url):
    kind,slug,sub=parse_polymarket(u)
    if kind=='event':
        data=fetch_url('https://gamma-api.polymarket.com/events?slug='+slug,deadline)
        ev=data[0] if isinstance(data,list) and data else None
        if not ev: raise ValueError('No public Polymarket event found for that link.')
        title=ev.get('title',slug)
        markets=ev.get('markets') or []
        if sub:
            picked=[m for m in markets if m.get('slug','').lower()==sub]
            if picked: markets=picked
    else:
        data=fetch_url('https://gamma-api.polymarket.com/markets?slug='+slug,deadline)
        if not (isinstance(data,list) and data): raise ValueError('No public Polymarket market found for that link.')
        title=data[0].get('question',slug)
        markets=data
    cards=[]
    for m in markets[:30]:
        try: outs=json.loads(m['outcomes']) if isinstance(m.get('outcomes'),str) else (m.get('outcomes') or [])
        except (TypeError,json.JSONDecodeError): outs=[]
        try: prices=json.loads(m['outcomePrices']) if isinstance(m.get('outcomePrices'),str) else (m.get('outcomePrices') or [])
        except (TypeError,json.JSONDecodeError): prices=[]
        pairs=[]
        for o,pr in zip(outs,prices):
            try: pairs.append(f'{o} {100*float(pr):.1f}% (${float(pr):.3f})')
            except (TypeError,ValueError): pairs.append(str(o))
        state='closed' if m.get('closed') else ('active' if m.get('active') else '')
        quote='Market implied • '+' / '.join(pairs) if pairs else ''
        cards.append(dict(ticker=m.get('slug') or slug,label=m.get('question') or title,side='',status=state,
            quote=quote,history='Public Polymarket price only. No player history matched for this market.',
            rules=(m.get('description') or '')[:800],choose=False))
    return dict(status='imported',title=title,
        summary=f'Polymarket • {len(cards)} public market{"s" if len(cards)!=1 else ""}. Market-implied prices only — no trained probability.',
        items=cards)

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

def combo_summary(m,side,leg_cards,db):
    """Combo metrics: correlated copula model, Kalshi print, naive product, iffy legs, and empirical overlaps."""
    import math
    misses=m.get('allowed_leg_misses',0)
    used=[]; skipped=[]
    for c in leg_cards:
        p=c.get('player')
        if p and p.get('games',0)>=20 and p.get('rate') is not None:
            used.append(c)
        else:
            skipped.append(c.get('label') or c.get('ticker','leg'))
    out=dict(side=side,total_legs=len(leg_cards),used_legs=len(used),skipped=skipped,allowed_misses=misses,overlaps=[],iffy=[])
    # Fit recency/club/opponent model for every player leg when DB is active
    specs=[]
    if players.active(db):
        for c in leg_cards:
            p=c.get('player')
            if not (p and p.get('league') and p.get('id') and p.get('cutoff') and p.get('field')):
                continue
            gk=c.get('game_key','')
            opp=None
            if gk:
                try:
                    info=history.matchup(gk)
                    if info:
                        _,a,h,_=info
                        opp=h if p.get('team')==a else a
                except Exception: pass
            pos_row=db.execute("SELECT pos FROM box WHERE lg=? AND pid=? ORDER BY day DESC LIMIT 1",(p['league'],p['id'])).fetchone()
            fit=model.fit_leg(db,p['league'],p['id'],p['field'],p.get('side','yes'),p['threshold']-0.5,p['cutoff'],opponent=opp)
            md=dict(prob=fit['model_prob'],base_prob=fit['base_prob'],hidden_delta=fit['hidden_delta'],
                ci95=fit['ci95'],factors=fit['factors'],last10_rate=fit['last10_rate'],club_rate=fit['club_rate'],
                club_n=fit['club_n'],club=fit['club'],opp=fit['opponent'],opp_mult=fit['opp_mult'],
                w_mean=fit['w_mean'],confidence=fit['confidence'])
            mkt_p=None
            qtxt=c.get('quote','')
            # Try to grab leg's implied market price from ask/quote string
            import re as _re
            mq=_re.search(r'\$(\d*\.\d+)',qtxt)
            if mq:
                mv=float(mq.group(1))
                if 0<mv<1:
                    mkt_p=round(mv,4)
                    md['market_prob']=mkt_p
                    if fit['model_prob'] is not None:
                        md['edge']=round(fit['model_prob']-mkt_p,4)
                        md['verdict']='value' if md['edge']>=0.03 else ('fade' if md['edge']<=-0.03 else 'fair')
            p['model']=md
            if fit['model_prob'] is not None:
                specs.append(dict(label=p['name'],lg=p['league'],pid=p['id'],stat=p['field'],
                    side=p.get('side','yes'),threshold=p['threshold']-0.5,cut=p['cutoff'],
                    club=p.get('team') or fit['club'],game=gk,pos=(pos_row[0] if pos_row else ''),
                    model_prob=fit['model_prob'],market_prob=mkt_p,rows=fit['rows']))
        if specs:
            sim=model.simulate_combo(db,specs,side=side,allowed_misses=misses,n_sims=6000)
            if sim: out['sim']=sim
    for c in leg_cards:
        p=c.get('player')
        lbl=c.get('label') or c.get('ticker','leg')
        mp=(p.get('model') or {}).get('prob') if p else None
        if not p:
            out['iffy'].append(dict(label=lbl,rate=None,detail='No history found'))
        elif mp is not None and mp<0.5:
            out['iffy'].append(dict(label=lbl,rate=round(mp,4),detail=f"Model {100*mp:.1f}% · raw {100*p['rate']:.1f}%"))
        elif p.get('games',0)<20 or p.get('rate') is None:
            out['iffy'].append(dict(label=lbl,rate=None,detail=f"Low sample ({p.get('games',0)} games)"+(f" · model {100*mp:.1f}%" if mp is not None else '')))
        elif p['rate']<0.5:
            detail=f"{p.get('hits','?')}/{p['games']} ({100*p['rate']:.1f}%)"+(f" · model {100*mp:.1f}%" if mp is not None else '')
            out['iffy'].append(dict(label=lbl,rate=round(mp if mp is not None else p['rate'],4),detail=detail))
    out['iffy'].sort(key=lambda x:(x['rate'] is None,x['rate'] if x['rate'] is not None else 1))
    lp=m.get('last_price_dollars')
    if lp is not None:
        try:
            v=float(lp)
            if 0<v<1:
                out['last_price']=round(v,4)
                out['market_implied']=round(v if side=='yes' else 1-v,4)
        except (TypeError,ValueError): pass
    ask=m.get(side+'_ask_dollars')
    if ask is not None:
        try:
            av=float(ask)
            if 0<av<1: out['ask_price']=round(av,4)
        except (TypeError,ValueError): pass
    if used and misses in (0,None):
        prod=math.prod(c['player']['rate'] for c in used)
        out['independent_product']=round(prod if side=='yes' else 1-prod,6)
    # Empirical same-game joint hit rates (no independence assumption)
    by_player=defaultdict(list); by_team=defaultdict(list)
    cache={}
    for c in used:
        p=c['player']
        if not (p.get('league') and p.get('id') and p.get('cutoff') and p.get('field') and players.active(db)): continue
        key=(p['league'],p['id'],p['cutoff'])
        if key not in cache:
            cache[key]={r['day']:r for r in players.game_log(db,p['league'],p['id'],p['cutoff'])}
        flags={d:(r[p['field']]>=p['threshold'])==(p['side']=='yes')
               for d,r in cache[key].items() if r.get(p['field']) is not None}
        if not flags: continue
        entry=(c.get('label') or p['name'],flags)
        by_player[(p['name'],p['team'],c.get('game_key',''))].append(entry)
        by_team[(p['team'],c.get('game_key',''))].append(entry)
    def add_overlap(label,entries):
        if len(entries)<2: return
        common=set.intersection(*(set(f) for _,f in entries))
        if not common: return
        hits=sum(all(f[d] for _,f in entries) for d in common)
        out['overlaps'].append(dict(label=label,legs=len(entries),hits=hits,games=len(common),rate=round(hits/len(common),4)))
    for (name,team,_),entries in by_player.items():
        add_overlap(f'{name} ({len(entries)} legs)',entries)
    for (team,_),entries in by_team.items():
        if len({e[0].split(':')[0] for e in entries})>1 or len(entries)>len(by_player):
            add_overlap(f'{team} stack ({len(entries)} legs)',entries)
    return out

def resolve(q,db,analyze,fetch=request,fetch_url=request_url):
    deadline=time.monotonic()+24
    try:
        raw=q.get('url')
        if not isinstance(raw,str) or len(raw)>4096: raise ValueError('Paste one public link.')
        urls=re.findall(r'https://[^\s<>"]+',raw)
        if len(urls)!=1: raise ValueError('Paste one public HTTPS link.')
        u=unwrap_safelink(urls[0].rstrip('.,)'))
        host=u.netloc.lower()
        if host in ('polymarket.com','www.polymarket.com'):
            return resolve_polymarket(u,deadline,fetch_url)
        bname=book_name(host)
        if bname:
            raise ValueError(f'{bname} does not provide a public API for shared slip links. Copy-paste the slip text or press Ctrl+V / drop a screenshot right above — Over/Under, Higher/Lower, and More/Less all work on this page.')
        base,ticker,side=parse_link(raw)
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
            cards[0]['combo']=combo_summary(m,side,cards[1:],db)
        message='Market checked. No trained probability available.' if side else 'Choose your side. The link did not specify Yes or No.'
        if legs:
            message=('Showing the listed combo by default. Your link omitted the overall side.' if implied else ('Reviewing the listed combo.' if side=='yes' else 'Reviewing No on the whole combo. Original leg definitions are shown below.'))
            message+=f" {len(legs)} component selections. Allowed misses: {m.get('allowed_leg_misses','unspecified')}. Descriptive combo metrics shown below (not a correlated win probability)."
        return dict(status='imported' if side else 'needs_details',title=title or 'Kalshi',summary=message,items=cards)
    except (OSError,http.client.HTTPException,KeyError,TypeError,AttributeError,json.JSONDecodeError):
        return dict(status='unavailable',summary='Kalshi lookup failed or timed out. Retry or use the screenshot option.')
    except ValueError as exc:return dict(status='needs_details',summary=str(exc))
