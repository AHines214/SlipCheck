"""Team-to-win / moneyline parser & win-probability model for NFL, NBA, NHL, and MLB (124 teams)."""
import datetime as dt
import json
import math
import pathlib
import re
import time
import urllib.request

import model
import players

UA = {'User-Agent': 'Mozilla/5.0'}
_STAND_CACHE = {}
_MLB_WX_CACHE = {}
_INJ_CACHE = {}


def live_key_outs(db, lg, club, cut):
    """Return list of named key starters/rotation players listed Out/Doubtful/IR from live ESPN feed."""
    if lg not in ('NBA', 'NFL') or not club:
        return []
    now = time.monotonic()
    hit = _INJ_CACHE.get(lg)
    if not hit or now - hit[0] >= 900:
        mapping = {}
        try:
            sport = 'basketball/nba' if lg == 'NBA' else 'football/nfl'
            req = urllib.request.Request(
                f'https://site.api.espn.com/apis/site/v2/sports/{sport}/injuries', headers=UA
            )
            with urllib.request.urlopen(req, timeout=6) as r:
                data = json.loads(r.read(25_000_000))
            tmap = TEAMS_DATA.get(lg, {})
            for tr in data.get('injuries', []):
                code = tmap.get(tr.get('displayName'))
                if not code:
                    continue
                outs = []
                for it in tr.get('injuries', []):
                    st = it.get('status') or ''
                    if st in ('Out', 'Doubtful', 'Injured Reserve'):
                        nm = (it.get('athlete') or {}).get('displayName')
                        if nm:
                            outs.append((nm, st))
                if outs:
                    mapping[code] = outs
        except Exception:
            pass
        _INJ_CACHE[lg] = (now, mapping)
        hit = _INJ_CACHE[lg]
    raw_outs = hit[1].get(club, [])
    if not raw_outs:
        return []
    # Cross-check against team's top-load recent players so we flag meaningful starters/rotation guys
    top_names = set()
    try:
        rows = db.execute(
            """SELECT name, AVG(load) AS al FROM box
               WHERE lg=? AND club=? AND day<? AND load IS NOT NULL
               GROUP BY pid ORDER BY al DESC LIMIT ?""",
            (lg, club, str(cut), 9 if lg == 'NBA' else 22),
        ).fetchall()
        top_names = {players.norm(r[0]) for r in rows if r[0]}
    except Exception:
        pass
    out_list = []
    for nm, st in raw_outs:
        is_key = players.norm(nm) in top_names if top_names else True
        if is_key:
            out_list.append(dict(name=nm, status=st, key=True))
    # If none matched top load (e.g. long-term IR like Kyrie), still return up to 3 notable Outs
    if not out_list and raw_outs:
        for nm, st in raw_outs[:3]:
            out_list.append(dict(name=nm, status=st, key=False))
    return out_list[:5]


def injury_impact(db, lg, club, cut):
    """Return (penalty_pts, scored_outs, note) from live ESPN outs scaled by historical role & recency."""
    if lg not in ('NBA', 'NFL') or not club:
        return 0.0, [], ''
    try:
        outs = live_key_outs(db, lg, club, cut)
    except Exception:
        outs = []
    if not outs:
        return 0.0, [], ''
    cut_d = None
    try:
        cut_d = dt.date.fromisoformat(str(cut))
    except ValueError:
        pass
    scored = []
    raw_total = 0.0
    parts = []
    cap = 5.5 if lg == 'NBA' else 6.0
    for o in outs:
        nm = o.get('name') or ''
        st = o.get('status') or 'Out'
        is_key = bool(o.get('key'))
        norm_nm = players.norm(nm)
        if not norm_nm:
            continue
        row = None
        try:
            for win_days in (180, 730):
                lo = (cut_d - dt.timedelta(days=win_days)).isoformat() if cut_d else '2024-01-01'
                row = db.execute(
                    """SELECT pos, MAX(day), AVG(load), AVG(pts), COUNT(*) FROM box
                       WHERE lg=? AND lookup=? AND club=? AND day>=? AND day<? AND load IS NOT NULL
                       GROUP BY pid ORDER BY MAX(day) DESC LIMIT 1""",
                    (lg, norm_nm, club, lo, str(cut)),
                ).fetchone()
                if row:
                    break
            if not row:
                row = db.execute(
                    """SELECT pos, MAX(day), AVG(load), AVG(pts), COUNT(*) FROM box
                       WHERE lg=? AND lookup=? AND day<? AND load IS NOT NULL
                       GROUP BY pid ORDER BY MAX(day) DESC LIMIT 1""",
                    (lg, norm_nm, str(cut)),
                ).fetchone()
        except Exception:
            row = None
        pos = (row[0] or '').upper().strip() if row else ''
        last_day = row[1] if row else None
        avg_load = float(row[2]) if row and row[2] is not None else 0.0
        avg_pts = float(row[3]) if row and row[3] is not None else 0.0
        if last_day and cut_d:
            try:
                days_missed = max(0, (cut_d - dt.date.fromisoformat(last_day)).days)
            except ValueError:
                days_missed = 999
        else:
            days_missed = 999
        recent = (days_missed <= 30)
        wt = 1.0 if recent else 0.25
        st_wt = 0.75 if st == 'Doubtful' else 1.0
        if lg == 'NBA':
            if row and avg_load >= 10:
                if avg_load <= 30.0:
                    base = (avg_load - 10.0) * 0.11
                else:
                    base = 2.2 + min(0.7, (avg_load - 30.0) * 0.04)
                if avg_pts >= 18.0:
                    base += min(0.6, (avg_pts - 18.0) * 0.05)
            else:
                base = 0.4 if is_key else 0.0
        else:
            if pos == 'QB':
                base = 3.8 if avg_load >= 25 else (2.0 if avg_load >= 10 else 0.5)
            elif pos in ('WR', 'RB', 'TE', 'DE', 'EDGE', 'CB', 'OT', 'T'):
                base = max(0.3, min(1.6, 0.9 + (avg_load - 30.0) * 0.018)) if avg_load >= 15 else (0.3 if is_key else 0.0)
            elif pos in ('OL', 'OG', 'G', 'C', 'DB', 'DL', 'DT', 'LB', 'S'):
                base = max(0.3, min(1.1, 0.6 + (avg_load - 30.0) * 0.012)) if avg_load >= 15 else (0.25 if is_key else 0.0)
            elif row and avg_load >= 25:
                base = 0.4
            else:
                base = 0.25 if is_key else 0.0
        pen = round(base * wt * st_wt, 2)
        raw_total += pen
        scored.append(dict(
            name=nm, status=st, key=is_key,
            penalty_pts=pen, days_missed=days_missed, recent=recent,
            pos=pos, avg_load=round(avg_load, 1), avg_pts=round(avg_pts, 1),
        ))
        if pen >= 0.15 and len(parts) < 4:
            tail = '' if recent else ', already missed recent games'
            parts.append(f'{nm} ({st}, -{pen:.1f} pts{tail})')
    total_pen = round(min(cap, raw_total), 2)
    note = ''
    if total_pen >= 0.1 and parts:
        note = f"Key players out: {', '.join(parts)} — net {club} adjustment: -{total_pen:.1f} pts"
    return total_pen, scored, note

MLB_DOME_TEAMS = {'TB', 'TOR', 'HOU', 'TEX', 'AZ', 'MIL', 'MIA', 'SEA'}
MLB_COORDS = {
    'AZ': (33.445, -112.067), 'ATL': (33.891, -84.468), 'BAL': (39.284, -76.622),
    'BOS': (42.346, -71.097), 'CHC': (41.948, -87.655), 'CWS': (41.830, -87.634),
    'CIN': (39.097, -84.507), 'CLE': (41.496, -81.685), 'COL': (39.756, -104.994),
    'DET': (42.339, -83.049), 'HOU': (29.757, -95.355), 'KC': (39.052, -94.480),
    'LAA': (33.800, -117.883), 'LAD': (34.074, -118.240), 'MIA': (25.778, -80.220),
    'MIL': (43.028, -87.971), 'MIN': (44.982, -93.278), 'NYM': (40.757, -73.846),
    'NYY': (40.829, -73.926), 'ATH': (38.580, -121.514), 'PHI': (39.906, -75.166),
    'PIT': (40.447, -80.006), 'SD': (32.707, -117.157), 'SF': (37.779, -122.389),
    'SEA': (47.591, -122.332), 'STL': (38.623, -90.193), 'TB': (27.768, -82.653),
    'TEX': (32.747, -97.084), 'TOR': (43.641, -79.389), 'WSH': (38.873, -77.007),
}


def _mlb_total_adj(park_team, cut):
    """Return (run_delta, note) using Coors altitude + free Open-Meteo wind/temp/rain for outdoor parks."""
    if park_team == 'COL':
        return 1.35, 'Coors Field altitude (+1.35 runs)'
    if park_team in MLB_DOME_TEAMS or park_team not in MLB_COORDS:
        return 0.0, 'Retractable/dome park (weather-neutral)' if park_team in MLB_DOME_TEAMS else ''
    ck = (park_team, str(cut))
    if ck in _MLB_WX_CACHE:
        return _MLB_WX_CACHE[ck]
    try:
        cd = dt.date.fromisoformat(str(cut))
        if abs((cd - dt.datetime.now(dt.timezone.utc).date()).days) > 7:
            return 0.0, ''
        lat, lon = MLB_COORDS[park_team]
        url = (f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}'
               f'&hourly=temperature_2m,wind_speed_10m,precipitation&temperature_unit=fahrenheit'
               f'&wind_speed_unit=mph&start_date={cd.isoformat()}&end_date={cd.isoformat()}&timezone=UTC')
        with urllib.request.urlopen(url, timeout=2.5) as r:
            hr = (json.loads(r.read(150_000)).get('hourly') or {})
        idx = min(19, len(hr.get('time') or []) - 1) if hr.get('time') else -1
        if idx < 0:
            return 0.0, ''
        temp = float(hr['temperature_2m'][idx])
        wind = float(hr['wind_speed_10m'][idx])
        rain = float(hr['precipitation'][idx])
        delta = 0.0
        parts = []
        if temp >= 85: delta += 0.35; parts.append(f'{int(temp)}°F warm')
        elif temp <= 48: delta -= 0.40; parts.append(f'{int(temp)}°F cold')
        if wind >= 13: parts.append(f'wind {int(wind)} mph')
        if rain >= 0.5: delta -= 0.25; parts.append(f'rain {rain:.1f} mm/h')
        res = (round(delta, 2), f'Park wx ({", ".join(parts)})' if parts else '')
    except Exception:
        res = (0.0, '')
    _MLB_WX_CACHE[ck] = res
    return res

TEAMS_DATA = json.loads((pathlib.Path(__file__).resolve().parent / 'teams.json').read_text())

NHL_TEAMS = {
    'Anaheim Ducks': 'ANA', 'Boston Bruins': 'BOS', 'Buffalo Sabres': 'BUF', 'Calgary Flames': 'CGY',
    'Carolina Hurricanes': 'CAR', 'Chicago Blackhawks': 'CHI', 'Colorado Avalanche': 'COL',
    'Columbus Blue Jackets': 'CBJ', 'Dallas Stars': 'DAL', 'Detroit Red Wings': 'DET',
    'Edmonton Oilers': 'EDM', 'Florida Panthers': 'FLA', 'Los Angeles Kings': 'LAK',
    'Minnesota Wild': 'MIN', 'Montreal Canadiens': 'MTL', 'Nashville Predators': 'NSH',
    'New Jersey Devils': 'NJD', 'New York Islanders': 'NYI', 'New York Rangers': 'NYR',
    'Ottawa Senators': 'OTT', 'Philadelphia Flyers': 'PHI', 'Pittsburgh Penguins': 'PIT',
    'San Jose Sharks': 'SJS', 'Seattle Kraken': 'SEA', 'St. Louis Blues': 'STL',
    'Tampa Bay Lightning': 'TBL', 'Toronto Maple Leafs': 'TOR', 'Utah Mammoth': 'UTA',
    'Vancouver Canucks': 'VAN', 'Vegas Golden Knights': 'VGK', 'Washington Capitals': 'WSH',
    'Winnipeg Jets': 'WPG',
}

MLB_TEAMS = {
    'Arizona Diamondbacks': 'AZ', 'Atlanta Braves': 'ATL', 'Baltimore Orioles': 'BAL',
    'Boston Red Sox': 'BOS', 'Chicago Cubs': 'CHC', 'Chicago White Sox': 'CWS',
    'Cincinnati Reds': 'CIN', 'Cleveland Guardians': 'CLE', 'Colorado Rockies': 'COL',
    'Detroit Tigers': 'DET', 'Houston Astros': 'HOU', 'Kansas City Royals': 'KC',
    'Los Angeles Angels': 'LAA', 'Los Angeles Dodgers': 'LAD', 'Miami Marlins': 'MIA',
    'Milwaukee Brewers': 'MIL', 'Minnesota Twins': 'MIN', 'New York Mets': 'NYM',
    'New York Yankees': 'NYY', 'Athletics': 'ATH', 'Philadelphia Phillies': 'PHI',
    'Pittsburgh Pirates': 'PIT', 'San Diego Padres': 'SD', 'San Francisco Giants': 'SF',
    'Seattle Mariners': 'SEA', 'St. Louis Cardinals': 'STL', 'Tampa Bay Rays': 'TB',
    'Texas Rangers': 'TEX', 'Toronto Blue Jays': 'TOR', 'Washington Nationals': 'WSH',
}

ALL_TEAMS = dict(TEAMS_DATA, NHL=NHL_TEAMS, MLB=MLB_TEAMS)

# Build unambiguous alias -> (league, code, canonical_name)
ALIASES = {}
CODE_NAME = {}
EXTRA_NICK = {
    ('NBA', 'PHI'): ['sixers', '76ers', 'philly 76ers', 'philadelphia 76ers'],
    ('NBA', 'CLE'): ['cavs', 'cleveland cavs'],
    ('NBA', 'DAL'): ['mavs', 'dallas mavs'],
    ('NBA', 'MIN'): ['wolves', 'twolves', 't-wolves'],
    ('NBA', 'POR'): ['blazers', 'portland blazers'],
    ('NBA', 'GSW'): ['dubs', 'warriors', 'gs warriors', 'gs'],
    ('NBA', 'NOP'): ['pels', 'no pelicans'],
    ('NBA', 'SAS'): ['sa spurs', 'spurs', 'sa'],
    ('NBA', 'NYK'): ['ny knicks', 'knicks', 'ny'],
    ('NBA', 'LAL'): ['la lakers', 'lakers'],
    ('NBA', 'LAC'): ['la clippers', 'clippers'],
    ('NBA', 'BKN'): ['bk nets', 'nets'],
    ('NBA', 'OKC'): ['okc thunder', 'thunder'],
    ('NBA', 'PHX'): ['phx suns', 'suns'],
    ('NFL', 'SF'): ['niners', '49ers', 'sf 49ers', 'san fran'],
    ('NFL', 'NE'): ['pats', 'patriots', 'ne patriots'],
    ('NFL', 'TB'): ['bucs', 'buccaneers', 'tb buccaneers'],
    ('NFL', 'JAX'): ['jags', 'jaguars', 'jax jaguars'],
    ('NFL', 'GB'): ['gb packers', 'packers', 'green bay'],
    ('NFL', 'KC'): ['kc chiefs', 'chiefs', 'kansas city'],
    ('NFL', 'HOU'): ['hou texans', 'texans', 'houston'],
    ('NFL', 'PHI'): ['phi eagles', 'eagles', 'philly'],
    ('NFL', 'CHI'): ['chi bears', 'bears', 'chicago bears'],
    ('NFL', 'WAS'): ['commanders', 'commies', 'was commanders'],
    ('NFL', 'NYG'): ['ny giants', 'giants'],
    ('NFL', 'NYJ'): ['ny jets', 'jets'],
    ('NFL', 'LAR'): ['la rams', 'rams'],
    ('NFL', 'LAC'): ['la chargers', 'chargers'],
    ('NFL', 'LV'): ['lv raiders', 'raiders'],
    ('NFL', 'NO'): ['no saints', 'saints', 'nola', 'nola saints'],
    # NHL nicknames & disambiguation
    ('NHL', 'TOR'): ['maple leafs', 'leafs', 'tor maple leafs'],
    ('NHL', 'COL'): ['avs', 'avalanche'],
    ('NHL', 'MTL'): ['habs', 'canadiens'],
    ('NHL', 'VGK'): ['golden knights', 'knights'],
    ('NHL', 'TBL'): ['bolts', 'lightning', 'tb lightning'],
    ('NHL', 'CAR'): ['canes', 'carolina hurricanes'],
    ('NHL', 'PIT'): ['pens', 'penguins'],
    ('NHL', 'WSH'): ['caps', 'capitals'],
    ('NHL', 'NYI'): ['isles', 'islanders', 'ny islanders'],
    ('NHL', 'NYR'): ['ny rangers', 'new york rangers'],
    ('NHL', 'DET'): ['red wings', 'wings'],
    ('NHL', 'OTT'): ['sens', 'senators'],
    ('NHL', 'CBJ'): ['blue jackets', 'jackets'],
    ('NHL', 'CHI'): ['blackhawks', 'hawks'],
    ('NHL', 'NSH'): ['preds', 'predators'],
    ('NHL', 'FLA'): ['florida panthers', 'fla panthers'],
    ('NHL', 'LAK'): ['la kings', 'los angeles kings'],
    ('NHL', 'WPG'): ['winnipeg jets', 'wpg jets'],
    ('NHL', 'UTA'): ['utah hockey club', 'utah hc', 'utah mammoth'],
    # MLB nicknames & disambiguation
    ('MLB', 'NYY'): ['yanks', 'yankees', 'ny yankees'],
    ('MLB', 'NYM'): ['mets', 'ny mets'],
    ('MLB', 'LAD'): ['dodgers', 'la dodgers'],
    ('MLB', 'LAA'): ['angels', 'la angels'],
    ('MLB', 'HOU'): ['stros', 'astros'],
    ('MLB', 'BOS'): ['red sox', 'bos red sox'],
    ('MLB', 'CWS'): ['white sox', 'chi white sox'],
    ('MLB', 'TOR'): ['blue jays', 'jays'],
    ('MLB', 'AZ'): ['dbacks', 'd-backs', 'diamondbacks', 'ari diamondbacks'],
    ('MLB', 'WSH'): ['nats', 'nationals'],
    ('MLB', 'SF'): ['sf giants', 'san francisco giants'],
    ('MLB', 'STL'): ['stl cardinals', 'st louis cardinals'],
    ('MLB', 'TEX'): ['texas rangers', 'tex rangers'],
    ('MLB', 'ATH'): ['oakland athletics', 'athletics', 'sacramento athletics'],
}

for _lg in ('NFL', 'NBA', 'NHL', 'MLB'):
    _mapping = ALL_TEAMS[_lg]
    for _full, _code in _mapping.items():
        CODE_NAME[(_lg, _code)] = _full
        mascot = _full.split()[-1].lower()
        for al in {_full.lower(), mascot, f'{_code.lower()} {mascot}', _code.lower()}:
            if al in ('ny', 'la', 'chi', 'hou', 'phi', 'atl', 'bos', 'dal', 'den', 'det', 'ind', 'mia', 'min', 'no', 'was', 'sf', 'stl', 'tb', 'tor', 'col', 'cle', 'kc', 'sea', 'pit', 'cin', 'mil', 'bal', 'wsh', 'ari', 'car', 'tex', 'lac', 'uta', 'hawks', 'kings', 'jets', 'panthers', 'giants', 'cardinals', 'rangers'):
                continue
            ALIASES.setdefault(al, (_lg, _code, _full))
        for al in EXTRA_NICK.get((_lg, _code), []):
            ALIASES.setdefault(al.lower(), (_lg, _code, _full))
# Default fallbacks for ambiguous bare mascots (full/city names above always win first!)
for _k, _v in [('hawks', ('NBA', 'ATL', 'Atlanta Hawks')), ('kings', ('NBA', 'SAC', 'Sacramento Kings')),
               ('jets', ('NFL', 'NYJ', 'New York Jets')), ('panthers', ('NFL', 'CAR', 'Carolina Panthers')),
               ('giants', ('NFL', 'NYG', 'New York Giants')), ('cardinals', ('NFL', 'ARI', 'Arizona Cardinals')),
               ('rangers', ('NHL', 'NYR', 'New York Rangers'))]:
    ALIASES.setdefault(_k, _v)

# Match longer aliases first
ALIAS_RE = re.compile(
    r'\b(' + '|'.join(re.escape(k) for k in sorted(ALIASES, key=len, reverse=True)) + r')\b',
    re.I,
)


def _match_teams(text):
    hits = []
    for m in ALIAS_RE.finditer(text):
        val = ALIASES[m.group(1).lower()]
        hits.append((m.start(), m.end(), val))
    return hits


def parse_team_leg(line):
    """Parse team-to-win / moneyline picks including 'HOU Texans vs PHI Eagles Texans to win'."""
    s = re.sub(r'\s+', ' ', line.strip())
    low = s.lower()
    # Must look like a moneyline/winner pick (don't swallow player props!)
    # Must look like a moneyline/winner pick (don't swallow player props — guard MIN team abbrev vs "minutes"!)
    if re.search(r"\b(?:over|under|higher|lower|more|less|yards?|yds?|tds?|touchdowns?|threes|3pm|3ptm|3pt|3pa|3's|3s|triples|fga|fgm|fta|ftm|tov|turnovers?|orebs?|drebs?|steals?|blocks?|stocks|fouls?|double|triple|\d+\s*(?:minutes?|mins?)|minutes|snaps?|scrimmage|completions?|interceptions?|ints?|sacks?|tackles?|tfl|pbu|qb\s*hits|fumbles?|field\s*goals?|extra\s*points?|pat|xp|kicking|rebounds?|rebs?|assists?|asts?|shots?|sog|saves|goals?|hits?|home\s*runs?|rbi|total\s*bases|singles?|doubles?|at\s*bats|pitches|batters?\s*faced|quality\s*start|strikeouts?|k's|outs?|pim|toi|longest|attempts?|carries|receptions?|catches|targets?|pra)\b", low):
        return None
    has_win_word = bool(re.search(r'\b(?:to\s+win|wins?|ml|moneyline|money\s+line)\b', low))
    prefix_no = bool(re.match(r'^no\s*[·•:\-]\s*', s, re.I))
    prefix_yes = bool(re.match(r'^yes\s*[·•:\-]\s*', s, re.I))
    if not (has_win_word or prefix_no or prefix_yes):
        return None
    hits = _match_teams(s)
    if not hits:
        return None
    # If there's a "to win" / "ML" phrase, pick the team immediately preceding it
    m_win = re.search(r'\b(?:to\s+win|wins?|ml|moneyline|money\s+line)\b', low)
    if m_win:
        before = [h for h in hits if h[1] <= m_win.start() + 1]
        picked = before[-1][2] if before else hits[-1][2]
    else:
        picked = hits[-1][2]
    lg, code, full = picked
    # Opponent = other team from same league in the same line (if present)
    opp = next((h[2][1] for h in hits if h[2][0] == lg and h[2][1] != code), None)
    side = 'under' if prefix_no else 'over'
    return dict(league=lg, team=code, name=full, opponent=opp, side=side)


def _team_profile(db, lg, code, cut):
    """Recency-weighted win rate, margin per game, and rest days strictly prior to cut."""
    rows = db.execute(
        """SELECT day, away, home, away_pts, home_pts FROM results
           WHERE league=? AND (away=? OR home=?) AND day<? ORDER BY day DESC LIMIT 30""",
        (lg, code, code, str(cut)),
    ).fetchall()
    if not rows:
        return None
    hl = 6.0 if lg == 'NFL' else 12.0
    wins, margins, ws = [], [], []
    home_w, home_n, away_w, away_n = 0, 0, 0, 0
    for idx, (day, a, h, ap, hp) in enumerate(rows):
        if ap is None or hp is None:
            continue
        is_home = (h == code)
        my_p, op_p = (hp, ap) if is_home else (ap, hp)
        w = 1.0 if my_p > op_p else (0.5 if my_p == op_p else 0.0)
        wins.append(w)
        margins.append(my_p - op_p)
        ws.append(0.5 ** (idx / hl))
        if is_home:
            home_w += w; home_n += 1
        else:
            away_w += w; away_n += 1
    if not wins:
        return None
    wsum = sum(ws)
    w_wr = sum(x * w for x, w in zip(wins, ws)) / wsum
    w_margin = sum(m * w for m, w in zip(margins, ws)) / wsum
    raw_wr = sum(wins) / len(wins)
    l10 = wins[:10]
    rest = None
    try:
        rest = max(0, min(14, (dt.date.fromisoformat(str(cut)) - dt.date.fromisoformat(rows[0][0])).days))
    except (TypeError, ValueError):
        pass
    return dict(
        games=len(wins), hits=int(sum(1 for w in wins if w == 1.0)),
        raw_wr=raw_wr, w_wr=w_wr, w_margin=w_margin,
        l10_wr=sum(l10) / len(l10),
        home_wr=home_w / home_n if home_n else raw_wr,
        away_wr=away_w / away_n if away_n else raw_wr,
        rest=rest, first=rows[-1][0], last=rows[0][0],
        wins=wins,
    )


def _fetch_standings(lg, year):
    """Fetch live official NHL or MLB standings (cached 10 min in memory)."""
    ck = (lg, year)
    now = time.monotonic()
    hit = _STAND_CACHE.get(ck)
    if hit and now - hit[0] < 600:
        return hit[1]
    out = {}
    try:
        if lg == 'NHL':
            req = urllib.request.Request('https://api-web.nhle.com/v1/standings/now', headers=UA)
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read(4_000_000))
            for s in data.get('standings', []):
                code = s['teamAbbrev']['default']
                gp = max(1, int(s.get('gamesPlayed') or (s['wins'] + s['losses'] + s.get('otLosses', 0))))
                l10_gp = max(1, s.get('l10Wins', 0) + s.get('l10Losses', 0) + s.get('l10OtLosses', 0))
                hw, hl = int(s.get('homeWins', 0)), int(s.get('homeLosses', 0)) + int(s.get('homeOtLosses', 0))
                rw, rl = int(s.get('roadWins', 0)), int(s.get('roadLosses', 0)) + int(s.get('roadOtLosses', 0))
                out[code] = dict(
                    games=gp, hits=int(s['wins']),
                    raw_wr=s['wins'] / gp,
                    l10_wr=s.get('l10Wins', 0) / l10_gp,
                    w_margin=float(s.get('goalDifferential', 0)) / gp,
                    home_wr=hw / max(1, hw + hl),
                    away_wr=rw / max(1, rw + rl),
                    record=f"{s['wins']}-{s['losses']}-{s.get('otLosses',0)}",
                    tot_pg=(float(s.get('goalFor', 0)) + float(s.get('goalAgainst', 0))) / gp,
                )
        elif lg == 'MLB':
            url = f'https://statsapi.mlb.com/api/v1/standings?leagueId=103,104&season={year}&hydrate=team'
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read(4_000_000))
            for div in data.get('records', []):
                for tr in div.get('teamRecords', []):
                    code = tr['team'].get('abbreviation') or ''
                    if code == 'ARI': code = 'AZ'
                    w, l = int(tr.get('wins', 0)), int(tr.get('losses', 0))
                    gp = max(1, w + l)
                    rd = float(tr.get('runDifferential', 0)) / gp
                    l10_wr = w / gp
                    home_wr = away_wr = w / gp
                    for sp in (tr.get('records') or {}).get('splitRecords', []):
                        st, sw, sl = sp.get('type'), int(sp.get('wins', 0)), int(sp.get('losses', 0))
                        if sw + sl <= 0: continue
                        if st == 'lastTen': l10_wr = sw / (sw + sl)
                        elif st == 'home': home_wr = sw / (sw + sl)
                        elif st == 'away': away_wr = sw / (sw + sl)
                    out[code] = dict(
                        games=gp, hits=w, raw_wr=w / gp, l10_wr=l10_wr,
                        w_margin=rd, home_wr=home_wr, away_wr=away_wr,
                        record=f'{w}-{l}',
                        tot_pg=(float(tr.get('runsScored', 0)) + float(tr.get('runsAllowed', 0))) / gp,
                    )
    except Exception:
        pass
    _STAND_CACHE[ck] = (now, out)
    return out


def _analyze_live_ml(info, cut, mkt_p=None):
    lg, team, full, opp, side = info['league'], info['team'], info['name'], info['opponent'], info['side']
    year = int(str(cut)[:4])
    stand = _fetch_standings(lg, year)
    tp = stand.get(team)
    if not tp and lg == 'MLB':
        tp = _fetch_standings(lg, year - 1).get(team)
    if not tp:
        return dict(player=f'{full} to win', side='win' if side == 'over' else 'no',
                    line=0.5, league=lg, stat='moneyline', games=0), None
    op = stand.get(opp) if opp else None
    k_margin = 0.62 if lg == 'NHL' else 0.45
    logit = 0.0
    factors = [f'Season record: {tp["record"]}']
    if op:
        mg = tp['w_margin'] - op['w_margin']
        wr_g = (0.6 * tp['raw_wr'] + 0.4 * tp['l10_wr']) - (0.6 * op['raw_wr'] + 0.4 * op['l10_wr'])
        logit = k_margin * mg + 1.5 * wr_g
        factors.append(f'{"Goal" if lg=="NHL" else "Run"} diff {tp["w_margin"]:+.2f} vs {op["w_margin"]:+.2f}/g')
    else:
        p0 = max(0.08, min(0.92, 0.65 * tp['raw_wr'] + 0.35 * tp['l10_wr']))
        logit = math.log(p0 / (1.0 - p0))
    p_win = 1.0 / (1.0 + math.exp(-max(-3.0, min(3.0, logit))))
    prob = p_win if side == 'over' else (1.0 - p_win)
    ci95 = model.wilson_ci(tp['hits'], tp['games'])
    label = f'{full} to win' + (f' vs {opp}' if opp else '')
    if side == 'under':
        label = f'{full} NOT to win' + (f' vs {opp}' if opp else '')
    md = dict(
        prob=round(prob, 4), base_prob=round(prob, 4), hidden_delta=0.0,
        ci95=ci95, factors=factors[:4],
        last10_rate=round(tp['l10_wr'] if side == 'over' else 1.0 - tp['l10_wr'], 4),
        club_rate=round(tp['home_wr'], 4), club_n=tp['games'], club=team, opp=opp, opp_mult=1.0,
        w_mean=round(tp['w_margin'], 2), confidence='high' if tp['games'] >= 20 else 'medium',
    )
    if mkt_p is not None:
        md['edge'] = round(prob - mkt_p, 4)
        md['verdict'] = 'value' if md['edge'] >= 0.03 else ('fade' if md['edge'] <= -0.03 else 'fair')
    report = dict(
        player=label, side='win' if side == 'over' else 'no', line=0.5,
        league=lg, stat='moneyline', games=tp['games'], hits=tp['hits'],
        historical_rate=round(tp['raw_wr'] if side == 'over' else 1.0 - tp['raw_wr'], 4),
        wilson95=ci95, mean_value=round(tp['w_margin'], 2), model=md,
    )
    if mkt_p is not None:
        report['market_prob'] = mkt_p
    spec = dict(
        label=label, lg=lg, pid=f'TEAM_{team}', stat='ml',
        side='over' if side == 'over' else 'under', threshold=0.5,
        cut=str(cut), club=team, game='|'.join(sorted([team, opp])) if opp else '',
        pos='TEAM', model_prob=round(prob, 4), market_prob=mkt_p, rows=[],
    )
    return report, spec


def _lookup_matchup(db, lg, team, opp, cut):
    """Return (opp, is_home) without EVER overriding an explicit opponent or fabricating a distant future game."""
    if opp:
        row = db.execute(
            "SELECT away, home FROM schedule WHERE lg=? AND day>=? AND ((away=? AND home=?) OR (away=? AND home=?)) ORDER BY day LIMIT 1",
            (lg, str(cut), team, opp, opp, team),
        ).fetchone()
        if not row:
            return opp, 0.5
        return opp, (1.0 if row[1] == team else 0.0)
    # No opponent specified on the slip: only auto-match a game within the current slate (<= 3 days ahead)
    try:
        hi = (dt.date.fromisoformat(str(cut)) + dt.timedelta(days=3)).isoformat()
    except ValueError:
        hi = str(cut)
    row = db.execute(
        "SELECT away, home FROM schedule WHERE lg=? AND day>=? AND day<=? AND (away=? OR home=?) ORDER BY day LIMIT 1",
        (lg, str(cut), hi, team, team),
    ).fetchone()
    if not row:
        return None, 0.5
    a, h = row
    return (h if a == team else a), (1.0 if h == team else 0.0)


def analyze_moneyline(db, info, cut, mkt_p=None):
    """Estimate win probability for NFL, NBA, NHL, or MLB team-to-win legs."""
    lg, team, full, opp = info['league'], info['team'], info['name'], info['opponent']
    if lg in ('NHL', 'MLB'):
        return _analyze_live_ml(info, cut, mkt_p=mkt_p)
    side = info['side']
    opp, is_home = _lookup_matchup(db, lg, team, opp, cut)

    tp = _team_profile(db, lg, team, cut)
    if not tp:
        return dict(player=f'{full} (Win)', side='win' if side == 'over' else 'lose',
                    line=0.5, league=lg, stat='moneyline', games=0), None
    op = _team_profile(db, lg, opp, cut) if opp else None

    factors = []
    # Scale factor converting net-rating gap into win-probability logit
    k_margin = 0.13 if lg == 'NFL' else 0.15
    hfa = 0.22 if lg == 'NFL' else 0.24  # home-field/court logit advantage
    logit = 0.0
    if op:
        srs = _team_srs(db, lg, cut)
        raw_mg = tp['w_margin'] - op['w_margin']
        srs_mg = srs.get(team, 0.0) - srs.get(opp, 0.0)
        margin_gap = 0.35 * raw_mg + 0.65 * srs_mg
        wr_gap = tp['w_wr'] - op['w_wr']
        logit += k_margin * margin_gap + 1.1 * wr_gap
        if abs(margin_gap) >= 1.5:
            factors.append(f'Schedule-adjusted strength: {team} plays {srs.get(team,0.0):+.1f} pts/g vs {opp} {srs.get(opp,0.0):+.1f} pts/g (relative to an average team)')
        # Home/away adjustment
        if is_home == 1.0:
            logit += hfa; factors.append('Playing at home')
        elif is_home == 0.0:
            logit -= hfa; factors.append(f'Playing on the road at {opp}')
        # Rest advantage
        if tp['rest'] is not None and op['rest'] is not None:
            r_diff = tp['rest'] - op['rest']
            if abs(r_diff) >= 2:
                logit += max(-0.25, min(0.25, 0.06 * r_diff))
                factors.append(f'{abs(r_diff)} {"more" if r_diff>0 else "fewer"} days of rest than {opp}')
        # Head-to-head shrunk gently
        h2h = db.execute(
            """SELECT away, home, away_pts, home_pts FROM results
               WHERE league=? AND ((away=? AND home=?) OR (away=? AND home=?)) AND day<? ORDER BY day DESC LIMIT 10""",
            (lg, team, opp, opp, team, str(cut)),
        ).fetchall()
        if h2h:
            hw = sum(1 for a, h, ap, hp in h2h if (a == team and ap > hp) or (h == team and hp > ap))
            logit += 0.35 * ((hw / len(h2h)) - 0.5)
            factors.append(f'Recent head-to-head vs {opp}: {hw} win{"s" if hw!=1 else ""}, {len(h2h)-hw} loss{"es" if (len(h2h)-hw)!=1 else ""}')
    else:
        p0 = max(0.05, min(0.95, tp['w_wr']))
        logit = math.log(p0 / (1.0 - p0))

    my_pen, _, my_note = injury_impact(db, lg, team, cut)
    opp_pen, _, opp_note = injury_impact(db, lg, opp, cut) if opp else (0.0, [], '')
    inj_net = opp_pen - my_pen
    if abs(inj_net) >= 0.1:
        logit += k_margin * inj_net
    if my_note:
        factors.append(my_note)
    if opp_note:
        factors.append(opp_note)

    p_win = 1.0 / (1.0 + math.exp(-max(-3.5, min(3.5, logit))))
    prob = p_win if side == 'over' else (1.0 - p_win)
    ci95 = model.wilson_ci(tp['hits'], tp['games'])
    conf = 'high' if tp['games'] >= 20 else ('medium' if tp['games'] >= 10 else 'low')
    label = f'{full} to win' + (f' vs {opp}' if opp else '')
    if side == 'under':
        label = f'{full} NOT to win' + (f' vs {opp}' if opp else '')

    md = dict(
        prob=round(prob, 4), base_prob=round(prob, 4), hidden_delta=0.0,
        ci95=ci95, factors=factors[:6],
        last10_rate=round(tp['l10_wr'] if side == 'over' else 1.0 - tp['l10_wr'], 4),
        club_rate=round(tp['home_wr'] if is_home == 1.0 else tp['away_wr'], 4),
        club_n=tp['games'], club=team, opp=opp, opp_mult=1.0,
        w_mean=round(tp['w_margin'], 1), confidence=conf,
        injury_adj=round(inj_net, 2), my_inj_pen=round(my_pen, 2),
    )
    if mkt_p is not None:
        md['edge'] = round(prob - mkt_p, 4)
        md['verdict'] = 'value' if md['edge'] >= 0.03 else ('fade' if md['edge'] <= -0.03 else 'fair')

    report = dict(
        player=label, side='win' if side == 'over' else 'no', line=0.5,
        league=lg, stat='moneyline', games=tp['games'],
        hits=tp['hits'], historical_rate=round(tp['raw_wr'] if side == 'over' else 1.0 - tp['raw_wr'], 4),
        wilson95=ci95, first=tp['first'], last=tp['last'],
        mean_value=round(tp['w_margin'], 1), model=md,
    )
    if mkt_p is not None:
        report['market_prob'] = mkt_p

    # Correlation spec (team moneyline correlates modestly with same-team game script)
    spec = dict(
        label=label, lg=lg, pid=f'TEAM_{team}', stat='ml',
        side='over' if side == 'over' else 'under', threshold=0.5,
        cut=str(cut), club=team, game='|'.join(sorted([team, opp])) if opp else '',
        pos='TEAM', model_prob=round(prob, 4), market_prob=mkt_p, rows=[],
    )
    return report, spec


def parse_spread_leg(line):
    """Parse point spread / puck line / run line (e.g. 'Texans -3.5', 'Oilers -1.5 vs Leafs')."""
    s = re.sub(r'\s+', ' ', line.strip())
    # Exclude prop stats and over/under totals
    if re.search(r"\b(?:over|under|higher|lower|more|less|yards?|yds?|tds?|touchdowns?|threes|3pm|3ptm|3pt|3pa|3's|3s|triples|fga|fgm|fta|ftm|tov|turnovers?|orebs?|drebs?|steals?|blocks?|stocks|fouls?|double|triple|\d+\s*(?:minutes?|mins?)|minutes|snaps?|scrimmage|completions?|interceptions?|ints?|sacks?|tackles?|tfl|pbu|qb\s*hits|fumbles?|field\s*goals?|extra\s*points?|pat|xp|kicking|rebounds?|rebs?|assists?|asts?|shots?|sog|saves|goals?|hits?|home\s*runs?|rbi|total\s*bases|singles?|doubles?|at\s*bats|pitches|batters?\s*faced|quality\s*start|strikeouts?|k's|outs?|pim|toi|longest|attempts?|carries|receptions?|catches|targets?|pra|to\s+win|moneyline|ml)\b", s, re.I):
        return None
    # Strip trailing odds / % / labels so the spread number stands out cleanly
    sc = re.sub(r'\s+(?:spread|puck\s*line|run\s*line|line|\d+(?:\.\d+)?%|[+-]\d{3,4}|@\s*\d+\.\d+|\$\d+(?:\.\d+)?)\s*$', '', s, flags=re.I)
    m = re.search(r'(?<!\w)([+-]\d{1,2}(?:\.5)?)(?![\d%])', sc)
    if not m:
        return None
    spread = float(m.group(1))
    if not (0.5 <= abs(spread) <= 28):
        return None
    hits = _match_teams(sc)
    if not hits:
        return None
    before = [h for h in hits if h[1] <= m.start() + 1]
    picked = before[-1][2] if before else hits[0][2]
    lg, code, full = picked
    opp = next((h[2][1] for h in hits if h[2][0] == lg and h[2][1] != code), None)
    return dict(kind='spread', league=lg, team=code, name=full, opponent=opp, spread=spread)


def parse_total_leg(line):
    """Parse game totals O/U across all 4 sports (e.g. 'Texans vs Eagles over 44.5')."""
    s = re.sub(r'\s+', ' ', line.strip())
    # Must contain vs / @ / at AND over/under number (with NO player prop stat words!)
    if not re.search(r'\b(?:vs\.?|@|at)\b', s, re.I):
        return None
    if re.search(r"\b(?:yards?|yds?|tds?|touchdowns?|threes|3pm|3ptm|3pt|3pa|3's|3s|triples|fga|fgm|fta|ftm|tov|turnovers?|orebs?|drebs?|steals?|blocks?|stocks|fouls?|double|triple|\d+\s*(?:minutes?|mins?)|minutes|snaps?|scrimmage|completions?|interceptions?|ints?|sacks?|tackles?|tfl|pbu|qb\s*hits|fumbles?|field\s*goals?|extra\s*points?|pat|xp|kicking|points?|pts|goals?|rebounds?|rebs?|assists?|asts?|shots?|sog|saves|hits?|home\s*runs?|rbi|total\s*bases|singles?|doubles?|at\s*bats|pitches|batters?\s*faced|quality\s*start|strikeouts?|k's|outs?|pim|toi|longest|attempts?|carries|receptions?|catches|targets?|pra)\b", s, re.I):
        return None
    m = re.search(r'\b(over|under|o|u)\s+(\d{1,3}(?:\.5)?)\b', s, re.I)
    if not m:
        return None
    side = 'over' if m.group(1).lower() in ('over', 'o') else 'under'
    total = float(m.group(2))
    hits = _match_teams(s)
    if len(hits) < 2:
        return None
    t1 = hits[0][2]
    t2 = next((h[2] for h in hits[1:] if h[2][0] == t1[0] and h[2][1] != t1[1]), None)
    if not t2:
        return None
    lg = t1[0]
    # Sanity range per sport so we never mistake a random number for a game total
    ranges = {'NFL': (20, 80), 'NBA': (170, 290), 'NHL': (2.5, 12.5), 'MLB': (3.5, 18.5)}
    lo, hi = ranges[lg]
    if not (lo <= total <= hi):
        return None
    return dict(kind='total', league=lg, team=t1[1], name=t1[2], opp=t2[1], opp_name=t2[2], side=side, total=total)


_SRS_CACHE = {}


def _team_srs(db, lg, cut):
    """Recency-weighted Simple Rating System (opponent-adjusted margin) strictly prior to cut."""
    ck = (lg, str(cut))
    if ck in _SRS_CACHE:
        return _SRS_CACHE[ck]
    rows = db.execute(
        """SELECT day, away, home, away_pts, home_pts FROM results
           WHERE league=? AND day<? AND away_pts IS NOT NULL AND home_pts IS NOT NULL
           ORDER BY day DESC LIMIT ?""",
        (lg, str(cut), 550 if lg == 'NFL' else 1800),
    ).fetchall()
    if not rows:
        return {}
    hl_days = 120.0 if lg == 'NFL' else 60.0
    try:
        cd = dt.date.fromisoformat(str(cut))
    except ValueError:
        cd = None
    hfa = 2.0 if lg == 'NFL' else 2.6
    # Build weighted margin & opponent lists per team
    teams = {}
    for day, a, h, ap, hp in rows:
        try:
            age = max(0.0, (cd - dt.date.fromisoformat(day)).days) if cd else 0.0
        except ValueError:
            age = 0.0
        w = 0.5 ** (age / hl_days)
        mg_h = (hp - ap) - hfa  # neutral-field home margin
        teams.setdefault(h, []).append((a, mg_h, w))
        teams.setdefault(a, []).append((h, -mg_h, w))
    # Weighted raw margin & 12 iterations of damped opponent adjustment
    mov = {t: sum(m * w for _, m, w in gs) / max(1e-6, sum(w for _, _, w in gs)) for t, gs in teams.items()}
    srs = dict(mov)
    for _ in range(12):
        nxt = {}
        for t, gs in teams.items():
            wsum = sum(w for _, _, w in gs)
            sos = sum(srs.get(o, 0.0) * w for o, _, w in gs) / max(1e-6, wsum)
            # Shrink weakly-sampled teams toward 0
            nxt[t] = (wsum / (wsum + 4.0)) * (mov[t] + sos)
        srs = nxt
    if len(_SRS_CACHE) > 16:
        _SRS_CACHE.clear()
    _SRS_CACHE[ck] = srs
    return srs


def analyze_spread(db, info, cut, mkt_p=None):
    lg, team, full, opp, spread = info['league'], info['team'], info['name'], info['opponent'], info['spread']
    sigma = {'NFL': 13.5, 'NBA': 12.0, 'NHL': 2.4, 'MLB': 4.1}[lg]
    unit = 'pts' if lg in ('NFL', 'NBA') else ('goals' if lg == 'NHL' else 'runs')
    hfa_m = {'NFL': 2.0, 'NBA': 2.6, 'NHL': 0.25, 'MLB': 0.25}[lg]
    factors = []
    my_pen, opp_pen, inj_net = 0.0, 0.0, 0.0
    if lg in ('NHL', 'MLB'):
        stand = _fetch_standings(lg, int(str(cut)[:4]))
        tp = stand.get(team) or (lg == 'MLB' and _fetch_standings(lg, int(str(cut)[:4]) - 1).get(team))
        if not tp:
            return dict(player=f'{full} {spread:+.1f}', side='spread', line=spread, league=lg, stat='spread', games=0), None
        op = stand.get(opp) if opp else None
        exp_m = (tp['w_margin'] - op['w_margin']) if op else tp['w_margin']
        games, hits, raw_wr, l10_wr = tp['games'], tp['hits'], tp['raw_wr'], tp['l10_wr']
        factors.append(f'Projected margin {exp_m:+.2f} {unit}')
        factors.append(f'Season record: {tp["record"]}')
        club_wr = tp['home_wr']
    else:
        opp, is_home = _lookup_matchup(db, lg, team, opp, cut)
        tp = _team_profile(db, lg, team, cut)
        if not tp:
            return dict(player=f'{full} {spread:+.1f}', side='spread', line=spread, league=lg, stat='spread', games=0), None
        op = _team_profile(db, lg, opp, cut) if opp else None
        srs = _team_srs(db, lg, cut)
        raw_m = (tp['w_margin'] - op['w_margin']) if op else tp['w_margin']
        srs_m = (srs.get(team, 0.0) - srs.get(opp, 0.0)) if op else srs.get(team, 0.0)
        # Blend recency margin (35%) with opponent-adjusted SRS power rating (65%)
        exp_m = 0.35 * raw_m + 0.65 * srs_m
        if abs(srs_m - raw_m) >= 1.0:
            if op:
                factors.append(f'Schedule-adjusted strength: {team} {srs.get(team,0.0):+.1f} pts/g vs {opp} {srs.get(opp,0.0):+.1f} pts/g (compared to an average team)')
            else:
                factors.append(f'Schedule-adjusted strength: {team} plays {srs.get(team,0.0):+.1f} pts/g compared to an average team')
        if is_home == 1.0: exp_m += hfa_m; factors.append(f'Playing at home (usually worth ~+{hfa_m:.1f} {unit})')
        elif is_home == 0.0: exp_m -= hfa_m; factors.append(f'Playing on the road at {opp} (usually worth ~-{hfa_m:.1f} {unit})')
        if tp['rest'] is not None and op and op['rest'] is not None:
            rd = tp['rest'] - op['rest']
            if abs(rd) >= 2:
                r_pts = max(-2.5, min(2.5, (0.4 if lg == 'NFL' else 0.7) * rd))
                exp_m += r_pts
                factors.append(f'{abs(rd)} {"more" if rd>0 else "fewer"} days of rest than {opp} ({r_pts:+.1f} {unit} impact)')
        my_pen, _, my_note = injury_impact(db, lg, team, cut)
        opp_pen, _, opp_note = injury_impact(db, lg, opp, cut) if opp else (0.0, [], '')
        inj_net = opp_pen - my_pen
        if abs(inj_net) >= 0.1:
            exp_m += inj_net
        if my_note:
            factors.append(my_note)
        if opp_note:
            factors.append(opp_note)
        factors.append(f'Projected margin: {team} by {exp_m:+.1f} {unit}' if exp_m >= 0 else f'Projected margin: {team} trails by {abs(exp_m):.1f} {unit}')
        games, hits, raw_wr, l10_wr = tp['games'], tp['hits'], tp['raw_wr'], tp['l10_wr']
        club_wr = tp['home_wr'] if is_home == 1.0 else tp['away_wr']

    prob = max(0.01, min(0.99, 1.0 - model.norm_cdf((-spread - exp_m) / sigma)))
    # Cover rate in team's own recent games vs `spread` for NFL/NBA
    if lg in ('NFL', 'NBA'):
        mrows = [r for r in db.execute(
            "SELECT away, home, away_pts, home_pts FROM results WHERE league=? AND (away=? OR home=?) AND day<? ORDER BY day DESC LIMIT 30",
            (lg, team, team, str(cut)),
        ).fetchall() if r[2] is not None and r[3] is not None]
        covers = [1 if ((hp - ap if h == team else ap - hp) + spread) > 0 else 0 for a, h, ap, hp in mrows]
        if covers:
            hits, games, raw_wr = sum(covers), len(covers), sum(covers) / len(covers)
            l10_wr = sum(covers[:10]) / min(10, len(covers))
            club_wr = raw_wr
    stat_lbl = 'puck line' if lg == 'NHL' else ('run line' if lg == 'MLB' else 'spread')
    label = f'{full} {spread:+.1f}' + (f' vs {opp}' if opp else '')
    has_cov = lg in ('NFL', 'NBA')
    ci95 = model.wilson_ci(hits, games) if has_cov else [0.3, 0.7]
    md = dict(
        prob=round(prob, 4), base_prob=round(prob, 4), hidden_delta=0.0,
        ci95=ci95, factors=factors[:6],
        last10_rate=round(l10_wr, 4) if has_cov else None,
        club_rate=round(club_wr, 4) if has_cov else None,
        club_n=games, club=team, opp=opp, opp_mult=1.0,
        w_mean=round(exp_m, 2), confidence='high' if games >= 20 else 'medium',
        injury_adj=round(inj_net, 2), my_inj_pen=round(my_pen, 2),
    )
    if mkt_p is not None:
        md['edge'] = round(prob - mkt_p, 4)
        md['verdict'] = 'value' if md['edge'] >= 0.03 else ('fade' if md['edge'] <= -0.03 else 'fair')
    report = dict(player=label, side='cover', line=spread, league=lg, stat=stat_lbl,
                  games=games, hits=hits if has_cov else None,
                  historical_rate=round(raw_wr, 4) if has_cov else None,
                  wilson95=ci95, mean_value=round(exp_m, 2), model=md)
    if mkt_p is not None: report['market_prob'] = mkt_p
    spec = dict(label=label, lg=lg, pid=f'SPREAD_{team}', stat='spread', side='over',
                threshold=spread, cut=str(cut), club=team, game='|'.join(sorted([team, opp])) if opp else '',
                pos='TEAM', model_prob=round(prob, 4), market_prob=mkt_p, rows=[])
    return report, spec


def analyze_total(db, info, cut, mkt_p=None):
    lg, team, full, opp, opp_name, side, total = (
        info['league'], info['team'], info['name'], info['opp'], info['opp_name'], info['side'], info['total']
    )
    sigma = {'NFL': 13.0, 'NBA': 19.0, 'NHL': 2.2, 'MLB': 4.2}[lg]
    unit = 'pts' if lg in ('NFL', 'NBA') else ('goals' if lg == 'NHL' else 'runs')
    tot_pen = 0.0
    if lg in ('NHL', 'MLB'):
        stand = _fetch_standings(lg, int(str(cut)[:4]))
        if not stand.get(team) and lg == 'MLB':
            stand = _fetch_standings(lg, int(str(cut)[:4]) - 1)
        tp, op = stand.get(team), stand.get(opp)
        if not (tp and op):
            return dict(player=f'{team} vs {opp} {side} {total}', side=side, line=total, league=lg, stat='game total', games=0), None
        exp_t = 0.5 * (tp['tot_pg'] + op['tot_pg'])
        games, hits, raw_wr, l10_wr = min(tp['games'], op['games']), 0, 0.5, 0.5
        factors = [f'Projected total: {exp_t:.2f} {unit}', f'{team}: {tp["tot_pg"]:.2f}/g · {opp}: {op["tot_pg"]:.2f}/g']
        if lg == 'MLB':
            adj, wx_note = _mlb_total_adj(opp or team, cut)
            if adj:
                exp_t = max(4.0, exp_t + adj)
                factors[0] = f'Projected total: {exp_t:.2f} {unit}'
            if wx_note:
                factors.append(wx_note)
    else:
        def recent_tots(code):
            rows = db.execute("SELECT away_pts + home_pts FROM results WHERE league=? AND (away=? OR home=?) AND day<? ORDER BY day DESC LIMIT 12",
                              (lg, code, code, str(cut))).fetchall()
            return [float(r[0]) for r in rows if r[0] is not None]
        t_vals, o_vals = recent_tots(team), recent_tots(opp)
        if not (t_vals and o_vals):
            return dict(player=f'{team} vs {opp} {side} {total}', side=side, line=total, league=lg, stat='game total', games=0), None
        exp_t = 0.5 * (sum(t_vals) / len(t_vals) + sum(o_vals) / len(o_vals))
        all_v = t_vals + o_vals
        hits_v = [1 if (v > total if side == 'over' else v < total) else 0 for v in all_v]
        games, hits, raw_wr = len(all_v), sum(hits_v), sum(hits_v) / len(all_v)
        l10_wr = sum(hits_v[:10]) / min(10, len(hits_v))
        factors = [f'Projected total: {exp_t:.1f} {unit}', f'{team} avg {sum(t_vals)/len(t_vals):.1f} · {opp} avg {sum(o_vals)/len(o_vals):.1f}']
        my_pen, _, my_note = injury_impact(db, lg, team, cut)
        opp_pen, _, opp_note = injury_impact(db, lg, opp, cut)
        tot_pen = 0.35 * (my_pen + opp_pen)
        if tot_pen >= 0.2:
            exp_t = max(10.0, exp_t - tot_pen)
            factors[0] = f'Projected total: {exp_t:.1f} {unit}'
            factors.append(f'Injuries lower projected total by ~{tot_pen:.1f} {unit}')
        if my_note:
            factors.append(my_note)
        if opp_note:
            factors.append(opp_note)

    p_over = 1.0 - model.norm_cdf((total - exp_t) / sigma)
    prob = max(0.01, min(0.99, p_over if side == 'over' else 1.0 - p_over))
    ci95 = model.wilson_ci(hits, games) if hits or lg in ('NFL', 'NBA') else [0.3, 0.7]
    label = f'{team} vs {opp} {side} {total}'
    md = dict(
        prob=round(prob, 4), base_prob=round(prob, 4), hidden_delta=0.0,
        ci95=ci95, factors=factors, last10_rate=round(l10_wr, 4),
        club_rate=round(raw_wr, 4), club_n=games, club=team, opp=opp, opp_mult=1.0,
        w_mean=round(exp_t, 2), confidence='high' if games >= 16 else 'medium',
        injury_adj=round(-tot_pen, 2),
    )
    if mkt_p is not None:
        md['edge'] = round(prob - mkt_p, 4)
        md['verdict'] = 'value' if md['edge'] >= 0.03 else ('fade' if md['edge'] <= -0.03 else 'fair')
    report = dict(player=label, side=side, line=total, league=lg, stat='game total',
                  games=games, hits=hits if lg in ('NFL', 'NBA') else None,
                  historical_rate=round(raw_wr, 4) if lg in ('NFL', 'NBA') else None,
                  wilson95=ci95, mean_value=round(exp_t, 2), model=md)
    if mkt_p is not None: report['market_prob'] = mkt_p
    spec = dict(label=label, lg=lg, pid=f'TOTAL_{team}_{opp}', stat='total', side=side,
                threshold=total, cut=str(cut), club=team, game='|'.join(sorted([team, opp])),
                pos='TEAM', model_prob=round(prob, 4), market_prob=mkt_p, rows=[])
    return report, spec
