"""Live prediction logger & automatic post-game grader for real out-of-sample SlipCheck accuracy."""
import datetime as dt
import players

SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 created_at TEXT,
 day TEXT,
 lg TEXT,
 kind TEXT,
 pid TEXT,
 label TEXT,
 stat TEXT,
 side TEXT,
 line REAL,
 prob REAL,
 market_prob REAL,
 tier TEXT,
 actual REAL,
 hit INT,
 graded_at TEXT,
 UNIQUE(day, lg, pid, stat, side, line)
);
CREATE INDEX IF NOT EXISTS pred_ungraded ON predictions(hit, day);
"""

TEAM_STATS = {'moneyline', 'spread', 'puck line', 'run line', 'game total'}


def ensure_schema(db):
    db.executescript(SCHEMA)


def _tier(p):
    if p is None:
        return 'INFO'
    if p < 0.45:
        return 'WEAK'
    if p < 0.65:
        return 'TOSS-UP'
    return 'STRONG'


def record(db, reports, day):
    """Silently log analyzed legs with model probabilities for future post-game grading."""
    if not reports:
        return 0
    ensure_schema(db)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    day_s = str(day)
    rows = []
    for r in reports:
        md = r.get('model') or {}
        prob = md.get('prob')
        if prob is None:
            continue
        lg = r.get('league') or ''
        stat = r.get('stat') or ''
        side = r.get('side') or ''
        line = float(r.get('line') or 0.0)
        kind = 'team' if stat in TEAM_STATS else 'prop'
        pid = str(r.get('pid') or md.get('club') or r.get('player') or '')
        label = r.get('player') if kind == 'team' else f"{r.get('player')} {side} {line} {stat}"
        rows.append((
            now, day_s, lg, kind, pid, label, stat, side, line,
            float(prob), r.get('market_prob'), _tier(prob),
        ))
    if not rows:
        return 0
    with db:
        db.executemany(
            "INSERT OR IGNORE INTO predictions(created_at,day,lg,kind,pid,label,stat,side,line,prob,market_prob,tier) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
    return len(rows)


STAT_BY_LABEL = {
    'points': 'pts', 'rebounds': 'reb', 'assists': 'ast', 'made threes': 'triples',
    '3-pt attempts': 'tpa', 'FG attempts': 'fga', 'FT attempts': 'fta', 'turnovers': 'tov',
    'offensive rebounds': 'oreb', 'defensive rebounds': 'dreb', 'minutes': 'load',
    'steals': 'stl', 'blocks': 'blk', 'steals+blocks': 'stocks', 'FG made': 'fgm',
    'FT made': 'ftm', 'fouls': 'pf', 'plus/minus': 'pm', 'double-double': 'dd', 'triple-double': 'trd',
    'pts+reb+ast': 'pra', 'pts+reb': 'pr', 'pts+ast': 'pa', 'reb+ast': 'ra',
    'pass yards': 'passyd', 'rush yards': 'rushyd', 'receiving yards': 'recyd',
    'rush + rec yards': 'rushrec', 'pass + rush yards': 'passrush', 'receptions': 'catches',
    'pass attempts': 'att', 'rush attempts': 'rush', 'targets': 'targets',
    'pass TDs': 'passtd', 'rush TDs': 'rushtd', 'receiving TDs': 'rectd',
    'anytime TD': 'anytd', 'total TDs': 'totaltd', 'longest rush': 'longrush', 'longest reception': 'longrec',
    'completions': 'comp', 'interceptions thrown': 'ints', 'sacks taken': 'sacks_taken',
    'passing 1st downs': 'pass_fd', 'rushing 1st downs': 'rush_fd', 'receiving 1st downs': 'rec_fd',
    'fumbles lost': 'fuml', 'field goals made': 'fgm_k', 'FG attempts': 'fg_att',
    'extra points made': 'patm', 'longest FG': 'fg_long', 'kicking points': 'kick_pts',
    'sacks': 'def_sacks', 'tackles': 'tackles', 'solo tackles': 'tkl_solo', 'tackles for loss': 'tfl',
    'def interceptions': 'def_int', 'passes defended': 'pdef', 'QB hits': 'qb_hits', 'forced fumbles': 'ff',
    'offensive snaps': 'offsnaps', 'defensive snaps': 'defsnaps',
}


def grade_one(db, day, lg, kind, pid, stat, side, line, label=''):
    """Return (actual, hit) for one pick if final official stats exist, else (None, None)."""
    if kind == 'prop' and lg in ('NFL', 'NBA'):
        col = STAT_BY_LABEL.get(stat)
        if col and col in players.STAT_SQL:
            expr = players.STAT_SQL[col]
            r = db.execute(
                f"SELECT {expr} FROM box WHERE lg=? AND pid=? AND day=? LIMIT 1",
                (lg, pid, day),
            ).fetchone()
            if r and r[0] is not None:
                actual = float(r[0])
                return actual, int(actual > line if side in ('over', 'yes') else actual < line)
    elif kind == 'team' and lg in ('NFL', 'NBA'):
        if stat == 'moneyline':
            r = db.execute(
                "SELECT away, home, away_pts, home_pts FROM results WHERE league=? AND day=? AND (away=? OR home=?) LIMIT 1",
                (lg, day, pid, pid),
            ).fetchone()
            if r and r[2] is not None and r[3] is not None:
                _, h, ap, hp = r
                mg = (hp - ap) if h == pid else (ap - hp)
                return float(mg), int(mg > 0 if side == 'win' else mg <= 0)
        elif stat == 'spread':
            r = db.execute(
                "SELECT away, home, away_pts, home_pts FROM results WHERE league=? AND day=? AND (away=? OR home=?) LIMIT 1",
                (lg, day, pid, pid),
            ).fetchone()
            if r and r[2] is not None and r[3] is not None:
                _, h, ap, hp = r
                mg = (hp - ap) if h == pid else (ap - hp)
                return float(mg), int((mg + line) > 0)
        elif stat == 'game total' and pid:
            r = db.execute(
                "SELECT away_pts + home_pts FROM results WHERE league=? AND day=? AND (away=? OR home=?) LIMIT 1",
                (lg, day, pid, pid),
            ).fetchone()
            if r and r[0] is not None:
                tot = float(r[0])
                return tot, int(tot > line if side == 'over' else tot < line)
    return None, None


def grade_items(db, items):
    """Stateless grader for browser-persisted Track record picks (survives Render ephemeral redeploys)."""
    out = []
    for it in (items or [])[:250]:
        if not isinstance(it, dict):
            continue
        if it.get('hit') is not None:
            out.append(it)
            continue
        try:
            actual, hit = grade_one(
                db, str(it.get('day', '')), str(it.get('lg', '')),
                str(it.get('kind', '')), str(it.get('pid', '')),
                str(it.get('stat', '')), str(it.get('side', '')),
                float(it.get('line', 0.0)), str(it.get('label', '')),
            )
            if hit is not None:
                it = dict(it, actual=actual, hit=hit)
        except Exception:
            pass
        out.append(it)
    return out


def grade(db):
    """Grade all ungraded past predictions using official box scores and final scores."""
    ensure_schema(db)
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    pending = db.execute(
        "SELECT id, day, lg, kind, pid, stat, side, line, label FROM predictions WHERE hit IS NULL AND day<=?",
        (today,),
    ).fetchall()
    if not pending:
        return 0
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    updates = []
    for pid_row, day, lg, kind, pid, stat, side, line, label in pending:
        actual, hit = grade_one(db, day, lg, kind, pid, stat, side, line, label)
        if hit is not None:
            updates.append((actual, hit, now, pid_row))
    if updates:
        with db:
            db.executemany("UPDATE predictions SET actual=?, hit=?, graded_at=? WHERE id=?", updates)
    return len(updates)


def summary(db):
    ensure_schema(db)
    total = db.execute("SELECT count(*) FROM predictions").fetchone()[0]
    graded_rows = db.execute("SELECT tier, prob, hit, day, label, stat, actual, line FROM predictions WHERE hit IS NOT NULL ORDER BY day DESC").fetchall()
    n = len(graded_rows)
    brier = round(sum((p - h) ** 2 for _, p, h, *_ in graded_rows) / n, 4) if n else None
    overall_hr = round(sum(h for _, _, h, *_ in graded_rows) / n, 4) if n else None
    by_tier = {}
    for t in ('STRONG', 'TOSS-UP', 'WEAK'):
        ts = [r for r in graded_rows if r[0] == t]
        if ts:
            by_tier[t] = dict(
                n=len(ts),
                hits=sum(r[2] for r in ts),
                hit_rate=round(sum(r[2] for r in ts) / len(ts), 4),
                avg_prob=round(sum(r[1] for r in ts) / len(ts), 4),
            )
    recent = [
        dict(day=r[3], label=r[4], prob=round(r[1], 4), hit=bool(r[2]), actual=r[6], line=r[7])
        for r in graded_rows[:12]
    ]
    return dict(total_logged=total, graded=n, hit_rate=overall_hr, brier=brier, by_tier=by_tier, recent=recent)
