"""Live official NHL (api-web.nhle.com) and MLB (statsapi.mlb.com) player game-log lookups with SQLite caching."""
import datetime as dt
import json
import math
import urllib.parse
import urllib.request

import model
import players

UA = {'User-Agent': 'Mozilla/5.0'}
SCHEMA = """
CREATE TABLE IF NOT EXISTS extra_box(
 lg TEXT, day TEXT, club TEXT, opponent TEXT, pid TEXT, name TEXT, lookup TEXT,
 pos TEXT, load REAL,
 goals INT, assists INT, nhl_pts INT, sog INT, saves INT,
 mlb_h INT, mlb_hr INT, mlb_rbi INT, mlb_tb INT, mlb_runs INT, mlb_bb INT,
 mlb_so INT, mlb_outs INT, mlb_k INT, mlb_er INT,
 nhl_ppp INT, mlb_sb INT, mlb_ha INT, mlb_bba INT,
 nhl_ppg INT, nhl_pim INT, nhl_pm INT, nhl_toi REAL, nhl_ga INT, nhl_sa INT,
 mlb_2b INT, mlb_3b INT, mlb_ab INT, mlb_pa INT, mlb_pitches INT, mlb_hra INT, mlb_bf INT,
 PRIMARY KEY(lg, day, club, pid)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS extra_by_name ON extra_box(lg, lookup, day);
"""

NHL_STATS = {'goals', 'nhl_ast', 'nhl_pts', 'sog', 'saves', 'nhl_ppp', 'nhl_ppg', 'nhl_pim', 'nhl_pm', 'nhl_toi', 'nhl_ga', 'nhl_sa', 'nhl_fs'}
MLB_BAT_STATS = {'mlb_h', 'mlb_hr', 'mlb_rbi', 'mlb_tb', 'mlb_runs', 'mlb_bb', 'mlb_so', 'mlb_sb', 'mlb_hrr', 'mlb_rr', 'mlb_1b', 'mlb_2b', 'mlb_3b', 'mlb_ab', 'mlb_pa'}
MLB_PIT_STATS = {'mlb_outs', 'mlb_k', 'mlb_er', 'mlb_ha', 'mlb_bba', 'mlb_pitches', 'mlb_hra', 'mlb_bf', 'mlb_qs'}
STAT_COL = {
    'goals': 'goals', 'nhl_ast': 'assists', 'nhl_pts': 'nhl_pts', 'sog': 'sog', 'saves': 'saves',
    'nhl_ppp': 'nhl_ppp', 'nhl_ppg': 'nhl_ppg', 'nhl_pim': 'nhl_pim', 'nhl_pm': 'nhl_pm',
    'nhl_toi': 'nhl_toi', 'nhl_ga': 'nhl_ga', 'nhl_sa': 'nhl_sa',
    'nhl_fs': 'CASE WHEN goals IS NOT NULL AND assists IS NOT NULL AND sog IS NOT NULL THEN 8.0*goals + 5.0*assists + 1.5*sog END',
    'mlb_h': 'mlb_h', 'mlb_hr': 'mlb_hr', 'mlb_rbi': 'mlb_rbi', 'mlb_tb': 'mlb_tb',
    'mlb_runs': 'mlb_runs', 'mlb_bb': 'mlb_bb', 'mlb_so': 'mlb_so', 'mlb_sb': 'mlb_sb',
    'mlb_2b': 'mlb_2b', 'mlb_3b': 'mlb_3b', 'mlb_ab': 'mlb_ab', 'mlb_pa': 'mlb_pa',
    'mlb_1b': 'CASE WHEN mlb_h IS NOT NULL AND mlb_2b IS NOT NULL AND mlb_3b IS NOT NULL AND mlb_hr IS NOT NULL THEN mlb_h-mlb_2b-mlb_3b-mlb_hr END',
    'mlb_hrr': 'CASE WHEN mlb_h IS NOT NULL AND mlb_runs IS NOT NULL AND mlb_rbi IS NOT NULL THEN mlb_h+mlb_runs+mlb_rbi END',
    'mlb_rr': 'CASE WHEN mlb_runs IS NOT NULL AND mlb_rbi IS NOT NULL THEN mlb_runs+mlb_rbi END',
    'mlb_outs': 'mlb_outs', 'mlb_k': 'mlb_k', 'mlb_er': 'mlb_er',
    'mlb_ha': 'mlb_ha', 'mlb_bba': 'mlb_bba', 'mlb_pitches': 'mlb_pitches', 'mlb_hra': 'mlb_hra', 'mlb_bf': 'mlb_bf',
    'mlb_qs': 'CASE WHEN mlb_outs IS NOT NULL AND mlb_er IS NOT NULL THEN CASE WHEN mlb_outs>=18 AND mlb_er<=3 THEN 1 ELSE 0 END END',
}


def ensure_schema(db):
    db.executescript(SCHEMA)
    cols = {r[1] for r in db.execute('PRAGMA table_info(extra_box)')}
    with db:
        for col, typ in [
            ('nhl_ppp','INT'), ('mlb_sb','INT'), ('mlb_ha','INT'), ('mlb_bba','INT'),
            ('nhl_ppg','INT'), ('nhl_pim','INT'), ('nhl_pm','INT'), ('nhl_toi','REAL'), ('nhl_ga','INT'), ('nhl_sa','INT'),
            ('mlb_2b','INT'), ('mlb_3b','INT'), ('mlb_ab','INT'), ('mlb_pa','INT'), ('mlb_pitches','INT'), ('mlb_hra','INT'), ('mlb_bf','INT'),
        ]:
            if col not in cols:
                db.execute(f'ALTER TABLE extra_box ADD COLUMN {col} {typ}')


def _get(url, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(6_000_000))


def _parse_toi(s):
    if not s or ':' not in str(s):
        return 0.0
    try:
        m, sec = str(s).split(':', 1)
        return round(int(m) + int(sec) / 60.0, 2)
    except ValueError:
        return 0.0


def fetch_nhl(db, name, cut):
    """Fetch & cache NHL skater/goalie regular-season game log."""
    ensure_schema(db)
    q = urllib.parse.quote(name.strip())
    hits = _get(f'https://search.d3.nhle.com/api/v1/search/player?culture=en-us&limit=5&q={q}')
    if not hits:
        return None, None
    # Prefer exact normalized match
    target = players.norm(name)
    pick = next((h for h in hits if players.norm(h.get('name', '')) == target), hits[0])
    pid = str(pick['playerId'])
    canon = pick.get('name', name)
    pos = pick.get('positionCode', '')
    gl = _get(f'https://api-web.nhle.com/v1/player/{pid}/game-log/now')
    rows = []
    for g in gl.get('gameLog', []):
        day = g.get('gameDate', '')
        if not day or day >= str(cut):
            continue
        club = g.get('teamAbbrev', '')
        opp = g.get('opponentAbbrev', '')
        load = _parse_toi(g.get('toi'))
        goals = int(g.get('goals') or 0) if pos != 'G' else None
        ast = int(g.get('assists') or 0) if pos != 'G' else None
        pts = int(g.get('points') or 0) if pos != 'G' else None
        sog = int(g.get('shots') or 0) if pos != 'G' else None
        saves = int(g.get('shotsAgainst') or 0) - int(g.get('goalsAgainst') or 0) if pos == 'G' and g.get('shotsAgainst') is not None else None
        ppp = int(g.get('powerPlayPoints') or 0) if pos != 'G' else None
        ppg = int(g.get('powerPlayGoals') or 0) if pos != 'G' else None
        pim = int(g.get('pim') or 0)
        pm = int(g.get('plusMinus') or 0) if pos != 'G' else None
        ga = int(g.get('goalsAgainst') or 0) if pos == 'G' and g.get('goalsAgainst') is not None else None
        sa = int(g.get('shotsAgainst') or 0) if pos == 'G' and g.get('shotsAgainst') is not None else None
        rows.append(('NHL', day, club, opp, pid, canon, players.norm(canon), pos, load,
                     goals, ast, pts, sog, saves, ppp, ppg, pim, pm, load, ga, sa))
    if rows:
        with db:
            db.executemany(
                'INSERT OR REPLACE INTO extra_box(lg,day,club,opponent,pid,name,lookup,pos,load,'
                'goals,assists,nhl_pts,sog,saves,nhl_ppp,nhl_ppg,nhl_pim,nhl_pm,nhl_toi,nhl_ga,nhl_sa) '
                'VALUES(' + ','.join('?' * 21) + ')', rows)
    return pid, canon


def fetch_mlb(db, name, cut, stat):
    """Fetch & cache MLB batter or pitcher regular-season game log."""
    ensure_schema(db)
    q = urllib.parse.quote(name.strip())
    data = _get(f'https://statsapi.mlb.com/api/v1/people/search?names={q}&sportIds=1')
    people = data.get('people') or []
    if not people:
        return None, None
    target = players.norm(name)
    p = next((x for x in people if players.norm(x.get('fullName', '')) == target), people[0])
    pid = str(p['id'])
    canon = p.get('fullName', name)
    pos = (p.get('primaryPosition') or {}).get('abbreviation', '')
    group = 'pitching' if stat in MLB_PIT_STATS else 'hitting'
    year = int(str(cut)[:4])
    rows = []
    # Pull current season (and previous if early season / fewer than 25 games)
    for yr in (year, year - 1):
        try:
            gl = _get(f'https://statsapi.mlb.com/api/v1/people/{pid}/stats?stats=gameLog&season={yr}&group={group}')
            splits = (gl.get('stats') or [{}])[0].get('splits') or []
        except Exception:
            splits = []
        for s in splits:
            day = s.get('date', '')
            if not day or day >= str(cut):
                continue
            club = (s.get('team') or {}).get('abbreviation') or (s.get('team') or {}).get('name', '')[:3].upper()
            opp = (s.get('opponent') or {}).get('abbreviation') or (s.get('opponent') or {}).get('name', '')[:3].upper()
            st = s.get('stat') or {}
            if group == 'hitting':
                ab = int(st.get('atBats') or 0)
                pa = int(st.get('plateAppearances') or ab)
                rows.append(('MLB', day, club, opp, pid, canon, players.norm(canon), pos, float(pa),
                             int(st.get('hits') or 0), int(st.get('homeRuns') or 0),
                             int(st.get('rbi') or 0), int(st.get('totalBases') or 0),
                             int(st.get('runs') or 0), int(st.get('baseOnBalls') or 0),
                             int(st.get('strikeOuts') or 0), int(st.get('stolenBases') or 0),
                             int(st.get('doubles') or 0), int(st.get('triples') or 0), ab, pa))
            else:
                outs = int(st.get('outs') or 0)
                rows.append(('MLB', day, club, opp, pid, canon, players.norm(canon), pos, float(outs),
                             outs, int(st.get('strikeOuts') or 0), int(st.get('earnedRuns') or 0),
                             int(st.get('hits') or 0), int(st.get('baseOnBalls') or 0),
                             int(st.get('numberOfPitches') or 0), int(st.get('homeRuns') or 0),
                             int(st.get('battersFaced') or 0)))
        if len(rows) >= 40:
            break
    if rows:
        with db:
            if group == 'hitting':
                db.executemany(
                    'INSERT OR REPLACE INTO extra_box(lg,day,club,opponent,pid,name,lookup,pos,load,'
                    'mlb_h,mlb_hr,mlb_rbi,mlb_tb,mlb_runs,mlb_bb,mlb_so,mlb_sb,mlb_2b,mlb_3b,mlb_ab,mlb_pa) '
                    'VALUES(' + ','.join('?' * 21) + ')', rows)
            else:
                db.executemany(
                    'INSERT OR REPLACE INTO extra_box(lg,day,club,opponent,pid,name,lookup,pos,load,'
                    'mlb_outs,mlb_k,mlb_er,mlb_ha,mlb_bba,mlb_pitches,mlb_hra,mlb_bf) '
                    'VALUES(' + ','.join('?' * 17) + ')', rows)
    return pid, canon


def analyze_extra(db, lg, name, side, line, stat, label, cut):
    """Look up cached or live NHL/MLB logs and return a standard SlipCheck leg report."""
    ensure_schema(db)
    col_expr = STAT_COL[stat]
    nonnull_expr = f'({col_expr}) IS NOT NULL'
    norm_nm = players.norm(name)
    # Check cache first; refresh from official API if absent or stale (>1 day old)
    cached = db.execute(
        f"SELECT pid, name, max(day) FROM extra_box WHERE lg=? AND lookup=? AND {nonnull_expr} GROUP BY pid",
        (lg, norm_nm),
    ).fetchone()
    pid, canon = (cached[0], cached[1]) if cached else (None, name)
    need_fetch = (not cached)
    if not need_fetch:
        try:
            age = (dt.date.fromisoformat(str(cut)) - dt.date.fromisoformat(cached[2])).days
            if lg == 'NHL' and age > 2:
                need_fetch = True
        except (TypeError, ValueError):
            pass
    if need_fetch:
        try:
            if lg == 'NHL':
                fp, fn = fetch_nhl(db, name, cut)
            else:
                fp, fn = fetch_mlb(db, name, cut, stat)
            if fp:
                pid, canon = fp, fn
        except Exception:
            pass
    if not pid:
        return dict(player=name, side=side, line=line, league=lg, stat=label, games=0), None

    rows = db.execute(
        f"SELECT day, club, opponent, load, {col_expr} FROM extra_box WHERE lg=? AND pid=? AND day<? AND {nonnull_expr} ORDER BY day DESC LIMIT 50",
        (lg, pid, str(cut)),
    ).fetchall()
    n = len(rows)
    report = dict(player=canon, side=side, line=line, league=lg, stat=label, games=n)
    if n == 0:
        return report, None

    vals = [float(r[4]) for r in rows]
    is_over = side in ('over', 'yes')
    hits_vec = [1.0 if (v > line if is_over else v < line) else 0.0 for v in vals]
    hits = int(sum(hits_vec))
    raw_rate = hits / n
    l10 = hits_vec[:10]
    l10_rate = sum(l10) / len(l10)

    # Recency-weighted NegBin/Poisson probability (all NHL/MLB props are count stats!)
    hl = 10.0 if lg == 'NHL' else 15.0
    cur_club = rows[0][1]
    ws = [0.5 ** (i / hl) * (1.0 if r[1] == cur_club else 0.4) for i, r in enumerate(rows)]
    wsum = sum(ws)
    w_mean = sum(v * w for v, w in zip(vals, ws)) / wsum
    w_var = sum(w * (v - w_mean) ** 2 for v, w in zip(vals, ws)) / wsum
    w_emp = sum(h * w for h, w in zip(hits_vec, ws)) / wsum
    p_param = model.negbin_sf(int(math.floor(line)), w_mean, max(w_var, 0.01))
    if not is_over:
        p_param = 1.0 - p_param
    eff_n = (wsum * wsum) / max(sum(w * w for w in ws), 1e-9)
    blend = 0.65 * p_param + 0.35 * w_emp
    prior = 2.5 if n >= 20 else 5.0
    prob = max(0.01, min(0.99, (eff_n * blend + prior * 0.5) / (eff_n + prior)))
    ci95 = model.wilson_ci(hits, n)
    club_hits = [h for h, r in zip(hits_vec, rows) if r[1] == cur_club]
    conf = 'high' if n >= 30 and eff_n >= 10 else ('medium' if n >= 15 else 'low')

    report['model'] = dict(
        prob=round(prob, 4), base_prob=round(prob, 4), hidden_delta=0.0,
        ci95=ci95, factors=[f'Live {lg} official log ({n}g)'],
        last10_rate=round(l10_rate, 4), club_rate=round(sum(club_hits) / len(club_hits), 4),
        club_n=len(club_hits), club=cur_club, opp=None, opp_mult=1.0,
        w_mean=round(w_mean, 2), confidence=conf,
    )
    if n >= 20:
        report.update(
            hits=hits, historical_rate=round(raw_rate, 4), wilson95=ci95,
            first=rows[-1][0], last=rows[0][0],
            mean_minutes=round(sum(float(r[3] or 0) for r in rows) / n, 2),
            mean_value=round(sum(vals) / n, 2),
        )
    spec = dict(label=f'{canon} {side} {line} {label}', lg=lg, pid=pid, stat=stat,
                side=side, threshold=line, cut=str(cut), club=cur_club, game='',
                pos='', model_prob=round(prob, 4), rows=rows)
    return report, spec
