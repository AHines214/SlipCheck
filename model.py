"""Pure-stdlib recency/role/matchup prop model + correlated Gaussian-copula combo simulator."""
import datetime as dt
import json
import math
import pathlib
import random
import sqlite3
from collections import defaultdict

import players
import venues

PARAMS_FILE = pathlib.Path(__file__).resolve().parent / 'model_params.json'
DEFAULT_PARAMS = {
    'NFL': {'half_life': 6.0, 'club_decay': 0.35, 'blend_param': 0.65, 'prior_strength': 2.5},
    'NBA': {'half_life': 10.0, 'club_decay': 0.35, 'blend_param': 0.65, 'prior_strength': 2.5},
}

def load_params(lg):
    params = dict(DEFAULT_PARAMS.get(lg, DEFAULT_PARAMS['NFL']))
    if PARAMS_FILE.exists():
        try:
            saved = json.loads(PARAMS_FILE.read_text())
            if isinstance(saved.get(lg), dict):
                params.update(saved[lg])
        except (OSError, json.JSONDecodeError):
            pass
    return params

COUNT_STATS = {'triples', 'tpa', 'fga', 'fta', 'tov', 'oreb', 'dreb', 'stl', 'blk', 'stocks', 'fgm', 'ftm', 'pf', 'dd', 'trd',
               'passtd', 'rushtd', 'rectd', 'anytd', 'totaltd', 'catches', 'rush', 'att', 'targets', 'comp', 'ints', 'sacks_taken',
               'pass_fd', 'rush_fd', 'rec_fd', 'fuml', 'fgm_k', 'fg_att', 'patm', 'offsnaps', 'defsnaps',
               'def_sacks', 'tkl_solo', 'tkl_ast', 'tackles', 'tfl', 'def_int', 'pdef', 'qb_hits', 'ff'}
YARD_STATS = {'passyd', 'rushyd', 'recyd', 'rushrec', 'passrush', 'longrush', 'longrec', 'fg_long', 'kick_pts', 'pts', 'reb', 'ast', 'pra', 'pr', 'pa', 'ra', 'load', 'pm', 'nba_fs', 'nfl_fs'}


# ---------- Math helpers (pure stdlib) ----------

def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p):
    """Acklam's rational approximation for standard normal inverse CDF."""
    p = min(max(p, 1e-9), 1.0 - 1e-9)
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / \
               ((((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / \
                ((((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r + a[1])*r + a[2])*r + a[3])*r + a[4])*r + a[5]) * q / \
           (((((b[0]*r + b[1])*r + b[2])*r + b[3])*r + b[4])*r + 1.0)


def poisson_sf(k_floor, mu):
    """P(X > k_floor) for X ~ Poisson(mu), k_floor integer >= -1."""
    if mu <= 0:
        return 0.0
    if k_floor < 0:
        return 1.0
    # Compute CDF via recurrence to avoid factorial overflow
    term = math.exp(-mu)
    cdf = term
    for k in range(1, k_floor + 1):
        term *= mu / k
        cdf += term
        if cdf >= 1.0 - 1e-12:
            return 0.0
    return max(0.0, min(1.0, 1.0 - cdf))


def negbin_sf(k_floor, mu, var):
    """P(X > k_floor) for NegBin(mean=mu, var=var) when var > mu, else Poisson(mu)."""
    if mu <= 0:
        return 0.0
    if k_floor < 0:
        return 1.0
    if var <= mu * 1.05:
        return poisson_sf(k_floor, mu)
    r = (mu * mu) / (var - mu)
    p = r / (r + mu)
    # P(X = 0) = p^r
    log_pmf = r * math.log(max(p, 1e-12))
    cdf = math.exp(max(log_pmf, -700.0))
    for k in range(1, k_floor + 1):
        log_pmf += math.log(r + k - 1.0) - math.log(k) + math.log(max(1.0 - p, 1e-12))
        cdf += math.exp(max(log_pmf, -700.0))
        if cdf >= 1.0 - 1e-12:
            return 0.0
    return max(0.0, min(1.0, 1.0 - cdf))


def hurdle_over_prob(threshold, vals, weights):
    """Zero-inflated continuous-like probability P(X > threshold) for yards/combo stats."""
    wsum = sum(weights)
    if wsum <= 0:
        return 0.5
    p_zero = sum(w for v, w in zip(vals, weights) if v <= 0) / wsum
    pos = [(v, w) for v, w in zip(vals, weights) if v > 0]
    if not pos:
        return 0.0 if threshold >= 0 else 1.0
    pwsum = sum(w for _, w in pos)
    mu = sum(v * w for v, w in pos) / pwsum
    var = sum(w * (v - mu) ** 2 for v, w in pos) / pwsum
    sd = math.sqrt(max(var, 1.0))
    # Continuity-corrected truncated normal on positive mass
    p_pos_over = (1.0 - norm_cdf((threshold - mu) / sd)) / max(1.0 - norm_cdf(-mu / sd), 1e-6)
    p_pos_over = max(0.0, min(1.0, p_pos_over))
    if threshold < 0:
        return 1.0
    return (1.0 - p_zero) * p_pos_over


def spearman(xs, ys):
    """Spearman rank correlation between two equal-length numeric lists."""
    n = len(xs)
    if n < 5:
        return 0.0

    def rank(seq):
        order = sorted(range(n), key=lambda i: seq[i])
        ranks = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and seq[order[j + 1]] == seq[order[i]]:
                j += 1
            r = 0.5 * (i + j) + 1.0
            for k in range(i, j + 1):
                ranks[order[k]] = r
            i = j + 1
        return ranks

    rx, ry = rank(xs), rank(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx < 1e-12 or dy < 1e-12:
        return 0.0
    return max(-0.98, min(0.98, num / (dx * dy)))


def cholesky_safe(mat):
    """Lower-triangular Cholesky with automatic shrinkage toward identity if not PD."""
    n = len(mat)
    for alpha in (0.0, 0.05, 0.12, 0.25, 0.45, 0.7, 1.0):
        m = [[(1.0 - alpha) * mat[i][j] + (alpha if i == j else 0.0) for j in range(n)] for i in range(n)]
        L = [[0.0] * n for _ in range(n)]
        ok = True
        for i in range(n):
            for j in range(i + 1):
                s = sum(L[i][k] * L[j][k] for k in range(j))
                if i == j:
                    val = m[i][i] - s
                    if val <= 1e-9:
                        ok = False
                        break
                    L[i][j] = math.sqrt(val)
                else:
                    L[i][j] = (m[i][j] - s) / L[j][j]
            if not ok:
                break
        if ok:
            return L
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


# ---------- Data access & opponent adjustment ----------

def fetch_rows(db, lg, pid, stat, cut, limit=50):
    if lg not in ('NBA', 'NFL') or stat not in players.STAT_SQL or not players.active(db):
        return []
    expr = players.STAT_SQL[stat]
    rows = db.execute(
        f"SELECT day, club, opponent, load, {expr} FROM box WHERE lg=? AND pid=? AND day<? ORDER BY day DESC LIMIT ?",
        (lg, pid, str(cut), limit),
    ).fetchall()
    return [r for r in rows if r[4] is not None]


def find_opponent(db, lg, club, cut):
    if not club or not players.active(db):
        return None
    row = db.execute(
        "SELECT away, home FROM schedule WHERE lg=? AND day>=? AND (away=? OR home=?) ORDER BY day LIMIT 1",
        (lg, str(cut), club, club),
    ).fetchone()
    if not row:
        return None
    return row[1] if row[0] == club else row[0]


_OPP_CACHE={}

def _norm_pos(lg, raw_pos):
    p = (raw_pos or '').upper().strip()
    if lg == 'NBA':
        if p in ('PG', 'SG', 'G', 'G-F'): return 'G'
        if p in ('SF', 'PF', 'F', 'F-G', 'F-C'): return 'F'
        if p in ('C', 'C-F'): return 'C'
        return None
    if p in ('FB', 'HB', 'RB'): return 'RB'
    if p in ('WR', 'TE', 'QB'): return p
    return None


def opponent_multiplier(db, lg, stat, opp, cut, pos=None):
    """Shrunk defensive adjustment (position-specific when `pos` is available, blended 65/35 with team overall)."""
    if not opp or not players.active(db) or stat not in players.STAT_SQL:
        return 1.0
    days = 120 if lg == 'NFL' else 60
    np = _norm_pos(lg, pos)
    ck_base = (lg, stat, opp, str(cut), None)
    ck = (lg, stat, opp, str(cut), np)
    if len(_OPP_CACHE) > 4000: _OPP_CACHE.clear()
    if ck in _OPP_CACHE:
        return _OPP_CACHE[ck]
    start = (dt.date.fromisoformat(str(cut)) - dt.timedelta(days=days)).isoformat()
    expr = players.STAT_SQL[stat]
    # Overall team defensive ratio (cached separately so pos-specific calls reuse it cleanly)
    if ck_base in _OPP_CACHE:
        base_ratio = _OPP_CACHE[ck_base]
    else:
        row = db.execute(
            f"""WITH g AS (
                SELECT day, opponent, SUM({expr}) AS tot FROM box
                WHERE lg=? AND day>=? AND day<? GROUP BY day, opponent
            )
            SELECT AVG(tot),
                   AVG(CASE WHEN opponent=? THEN tot END),
                   SUM(CASE WHEN opponent=? AND tot IS NOT NULL THEN 1 ELSE 0 END)
            FROM g""",
            (lg, start, str(cut), opp, opp),
        ).fetchone()
        lg_avg, opp_avg, n = (row[0], row[1], row[2] or 0) if row else (None, None, 0)
        if not n or opp_avg is None or not lg_avg or lg_avg <= 0.1:
            base_ratio = 1.0
        else:
            k = 14.0 if lg == 'NFL' else 22.0
            base_ratio = max(0.84, min(1.18, (n * opp_avg + k * lg_avg) / ((n + k) * lg_avg)))
        _OPP_CACHE[ck_base] = base_ratio
    if not np:
        return base_ratio
    if lg == 'NBA':
        pcond = "pos IN ('PG','SG','G','G-F')" if np == 'G' else ("pos IN ('SF','PF','F','F-G','F-C')" if np == 'F' else "pos IN ('C','C-F')")
    else:
        pcond = "pos IN ('RB','FB','HB')" if np == 'RB' else f"pos='{np}'"
    prow = db.execute(
        f"""WITH g AS (
            SELECT day, opponent, SUM({expr}) AS tot FROM box
            WHERE lg=? AND day>=? AND day<? AND {pcond} GROUP BY day, opponent
        )
        SELECT AVG(tot),
               AVG(CASE WHEN opponent=? THEN tot END),
               SUM(CASE WHEN opponent=? AND tot IS NOT NULL THEN 1 ELSE 0 END)
        FROM g""",
        (lg, start, str(cut), opp, opp),
    ).fetchone()
    plg_avg, popp_avg, pn = (prow[0], prow[1], prow[2] or 0) if prow else (None, None, 0)
    if not pn or popp_avg is None or not plg_avg or plg_avg <= 0.1:
        _OPP_CACHE[ck] = base_ratio
        return base_ratio
    pk = 20.0 if lg == 'NFL' else 30.0
    pos_ratio = max(0.84, min(1.18, (pn * popp_avg + pk * plg_avg) / ((pn + pk) * plg_avg)))
    ratio = 0.65 * pos_ratio + 0.35 * base_ratio
    _OPP_CACHE[ck] = ratio
    return ratio


def wilson_ci(hits, n, z=1.96):
    """Exact Wilson 95% confidence interval (from AI-Research-Platform reliability.py)."""
    if not n:
        return [0.0, 1.0]
    p = hits / n
    scale = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / scale
    radius = z * math.sqrt(max(0.0, p * (1.0 - p) / n + z * z / (4.0 * n * n))) / scale
    return [round(max(0.0, center - radius), 4), round(min(1.0, center + radius), 4)]


def pool_isotonic(points, min_n=1):
    """Pool Adjacent Violators isotonic calibrator with optional min bucket size."""
    by_score = defaultdict(lambda: [0, 0])
    for score, right in points:
        key = round(float(score), 4)
        by_score[key][0] += int(right)
        by_score[key][1] += 1
    blocks = []
    for x, (k, n) in sorted(by_score.items()):
        blocks.append([x, x, k, n])
        while len(blocks) > 1:
            a, b = blocks[-2:]
            if a[2] * b[3] <= b[2] * a[3]:
                break
            blocks[-2:] = [[a[0], b[1], a[2] + b[2], a[3] + b[3]]]
    # Merge undersized blocks into neighbors to avoid 1-game tail spikes
    if min_n > 1:
        merged = []
        for blk in blocks:
            if merged and merged[-1][3] < min_n:
                merged[-1] = [merged[-1][0], blk[1], merged[-1][2] + blk[2], merged[-1][3] + blk[3]]
            else:
                merged.append(blk)
        while len(merged) > 1 and merged[-1][3] < min_n:
            b = merged.pop()
            merged[-1] = [merged[-1][0], b[1], merged[-1][2] + b[2], merged[-1][3] + b[3]]
        blocks = merged
    return blocks


def _logit(p):
    p = max(0.01, min(0.99, float(p)))
    return math.log(p / (1.0 - p))


def fit_platt(points, l2=0.5):
    """Regularized 2-parameter logistic (Platt) recalibration via Newton-Raphson (pure stdlib)."""
    if len(points) < 30:
        return None
    xs = [_logit(p) for p, _ in points]
    ys = [float(y) for _, y in points]
    a, b = 1.0, 0.0
    for _ in range(18):
        ga = l2 * (a - 1.0)
        gb = l2 * b
        haa = l2
        hbb = l2
        hab = 0.0
        for x, y in zip(xs, ys):
            z = max(-12.0, min(12.0, a * x + b))
            q = 1.0 / (1.0 + math.exp(-z))
            w = max(1e-6, q * (1.0 - q))
            d = q - y
            ga += d * x
            gb += d
            haa += w * x * x
            hbb += w
            hab += w * x
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a -= da
        b -= db
        if abs(da) + abs(db) < 1e-6:
            break
    # Keep slope positive and reasonable so calibration never inverts or explodes
    a = max(0.25, min(2.0, a))
    b = max(-1.5, min(1.5, b))
    return dict(a=round(a, 5), b=round(b, 5))


def apply_platt(prob, platt, blend=0.80):
    if not platt:
        return prob
    z = max(-12.0, min(12.0, platt['a'] * _logit(prob) + platt['b']))
    cal = 1.0 / (1.0 + math.exp(-z))
    return max(0.01, min(0.99, (1.0 - blend) * prob + blend * cal))


def apply_isotonic(prob, blocks, blend=0.40):
    """Map probability smoothly through frozen PAV blocks (conservatively blended)."""
    if not blocks:
        return prob
    # Find enclosing block or clamp to ends
    if prob <= blocks[0][0]:
        cal = blocks[0][2] / blocks[0][3]
    elif prob >= blocks[-1][1]:
        cal = blocks[-1][2] / blocks[-1][3]
    else:
        cal = prob
        for lo, hi, k, n in blocks:
            if lo <= prob <= hi:
                cal = k / n
                break
            if prob < lo:
                cal = k / n
                break
    return max(0.01, min(0.99, (1.0 - blend) * prob + blend * cal))


def solve_linear(A, b):
    """Pure-stdlib Gaussian elimination with partial pivoting for small Ridge systems."""
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return [0.0] * n
        M[col], M[piv] = M[piv], M[col]
        d = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= d
        for r in range(n):
            if r == col:
                continue
            f = M[r][col]
            for j in range(col, n + 1):
                M[r][j] -= f * M[col][j]
    return [M[i][n] for i in range(n)]


def fit_ridge(X, y, penalty):
    """L2-regularized ContextualSelector Ridge estimator (pure stdlib)."""
    n = len(X)
    if not n:
        return None
    p = len(X[0])
    center = [sum(row[j] for row in X) / n for j in range(p)]
    scale = []
    for j in range(p):
        var = sum((row[j] - center[j]) ** 2 for row in X) / n
        sd = math.sqrt(var)
        scale.append(sd if sd > 1e-6 else 1.0)
    Z = [[(row[j] - center[j]) / scale[j] for j in range(p)] for row in X]
    offset = sum(y) / n
    A = [[sum(Z[i][r] * Z[i][c] for i in range(n)) + (penalty if r == c else 0.0) for c in range(p)] for r in range(p)]
    rhs = [sum(Z[i][r] * (y[i] - offset) for i in range(n)) for r in range(p)]
    coef = solve_linear(A, rhs)
    return dict(center=[round(v, 5) for v in center], scale=[round(v, 5) for v in scale],
                offset=round(offset, 5), coef=[round(v, 5) for v in coef], penalty=penalty)


def predict_ridge(model_dict, x):
    if not model_dict or not model_dict.get('coef'):
        return 0.0
    c, s, b = model_dict['center'], model_dict['scale'], model_dict['coef']
    if len(b) != len(x):
        return 0.0
    delta = model_dict['offset'] + sum(((x[j] - c[j]) / s[j]) * b[j] for j in range(len(b)))
    return max(-0.18, min(0.18, delta))


NFL_DOME_TEAMS = {'ATL', 'DAL', 'DET', 'HOU', 'IND', 'LAC', 'LAR', 'LV', 'MIN', 'NO', 'ARI'}
NFL_TURF_TEAMS = {
    'ATL', 'BUF', 'CAR', 'CIN', 'DAL', 'DET', 'HOU', 'IND', 'LAC', 'LAR',
    'MIN', 'NE', 'NO', 'NYG', 'NYJ', 'SEA', 'TEN',
}

HIDDEN_NAMES = [
    'is_home', 'rest_days', 'rest_advantage', 'games_last_7d', 'games_last_14d',
    'away_streak', 'travel_k', 'tz_shift', 'travel_fatigue_ix', 'surface_turf',
    'weather_drag', 'is_dome', 'workload_trend', 'efficiency_trend', 'stat_volatility',
    'opp_def_delta', 'scoring_env', 'blowout_risk', 'injury_count', 'form_slope',
    'consistency_floor', 'home_away_split', 'is_b2b', 'starter_trend', 'opp_pace_proxy',
    'team_win_momentum', 'h2h_player_delta', 'margin_trend',
]


def _team_recent(db, lg, team, cut):
    """Cached recent team game history strictly prior to cut for rest/congestion/scoring/win-rate."""
    return db.execute(
        """SELECT day, away, home, away_pts, home_pts FROM results
           WHERE league=? AND (away=? OR home=?) AND day<? ORDER BY day DESC LIMIT 12""",
        (lg, team, team, str(cut)),
    ).fetchall()


_WX_CACHE = {}

def _live_weather(lg, home, start_iso, cut_d):
    """Cached live Open-Meteo temp (°F), wind (mph), and rain/precip (mm/h) for upcoming outdoor NFL games."""
    if lg != 'NFL' or not home or not cut_d:
        return None
    # Only call live forecast for games near today (within -1..+7 days), never spam during historical tuning!
    today_d = dt.datetime.now(dt.timezone.utc).date()
    if abs((cut_d - today_d).days) > 7:
        return None
    ck = (home, cut_d.isoformat())
    if ck in _WX_CACHE:
        return _WX_CACHE[ck]
    try:
        import urllib.request
        lat, lon, _ = venues.city(lg, home)
        day_s = cut_d.isoformat()
        url = (
            f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}'
            f'&hourly=temperature_2m,wind_speed_10m,precipitation&temperature_unit=fahrenheit'
            f'&wind_speed_unit=mph&start_date={day_s}&end_date={day_s}&timezone=UTC'
        )
        with urllib.request.urlopen(url, timeout=2.5) as r:
            data = json.loads(r.read(200_000))
        hr = data.get('hourly') or {}
        times = hr.get('time') or []
        idx = len(times) // 2
        if start_iso and len(start_iso) >= 13:
            target = start_iso[:13] + ':00'
            if target in times:
                idx = times.index(target)
        res = (
            float(hr['temperature_2m'][idx]) if hr.get('temperature_2m') else None,
            float(hr['wind_speed_10m'][idx]) if hr.get('wind_speed_10m') else None,
            float(hr['precipitation'][idx]) if hr.get('precipitation') else 0.0,
        )
    except Exception:
        res = None
    if len(_WX_CACHE) > 64:
        _WX_CACHE.clear()
    _WX_CACHE[ck] = res
    return res


def hidden_context(db, lg, club, opponent, cut, stat, side, rows, opp_mult=1.0, pid=None):
    """Extract 28 leak-free hidden game/fatigue/travel/weather/role/momentum/split features + drivers."""
    is_home = 0.5
    rest_days = 7.0 if lg == 'NFL' else 2.0
    rest_adv = 0.0
    g7 = 0.0
    g14 = 0.0
    away_streak = 0.0
    travel_k = 0.0
    tz_shift = 0.0
    surface_turf = 0.0
    weather_drag = 0.0
    is_dome = 1.0 if lg == 'NBA' else 0.0
    inj_count = 0.0
    scoring_env = 0.0
    blowout_risk = 0.0
    is_b2b = 0.0
    opp_pace_proxy = 0.0
    team_win_momentum = 0.0
    margin_trend = 0.0
    tm_home_map = {}
    factors = []
    cut_d = None
    try:
        cut_d = dt.date.fromisoformat(str(cut))
    except (TypeError, ValueError):
        pass

    if club and players.active(db):
        # Upcoming game venue, surface & weather (on or after cut)
        sched = db.execute(
            "SELECT day, away, home, roof, surface, temperature, wind, start FROM schedule WHERE lg=? AND day>=? AND (away=? OR home=?) ORDER BY day LIMIT 1",
            (lg, str(cut), club, club),
        ).fetchone()
        game_city = club
        if sched:
            s_day, away, home, roof, surface, temp, wind, start_iso = sched
            is_home = 1.0 if home == club else 0.0
            game_city = home
            if opponent is None:
                opponent = home if away == club else away
            if lg == 'NFL':
                if surface:
                    if any(k in str(surface).lower() for k in ('turf', 'fieldturf', 'matrix', 'astro')):
                        surface_turf = 1.0
                elif home in NFL_TURF_TEAMS:
                    surface_turf = 1.0
                if roof:
                    if any(k in str(roof).lower() for k in ('dome', 'closed')):
                        is_dome = 1.0
                elif home in NFL_DOME_TEAMS:
                    is_dome = 1.0
            factors.append('Home game' if is_home == 1.0 else f'Road game at {home}')
            if lg == 'NFL' and is_dome >= 0.5:
                if stat in ('passyd', 'passtd', 'recyd', 'catches', 'att', 'longrec', 'rushyd', 'rush'):
                    factors.append('Indoor dome (weather-neutral)')
            elif lg == 'NFL' and is_dome < 0.5:
                try:
                    w = float(wind) if wind not in ('', None) else None
                    t = float(temp) if temp not in ('', None) else None
                    rain = 0.0
                    live_wx = _live_weather(lg, home, start_iso, dt.date.fromisoformat(s_day) if s_day else cut_d)
                    if live_wx:
                        lt, lw, lr = live_wx
                        if t is None and lt is not None: t = lt
                        if w is None and lw is not None: w = lw
                        rain = lr or 0.0
                    w = w if w is not None else 0.0
                    t = t if t is not None else 60.0
                    drag = 0.0
                    wx_parts = []
                    if rain >= 0.5:
                        drag += min(1.0, 0.35 + rain / 4.0)
                        wx_parts.append(f'rain {rain:.1f} mm/h')
                    if w >= 12:
                        drag += min(1.0, (w - 10.0) / 15.0)
                        wx_parts.append(f'wind {int(w)} mph')
                    if t <= 35:
                        drag += min(0.7, (38.0 - t) / 25.0)
                        wx_parts.append(f'cold {int(t)}°F')
                    # Position-aware weather physics: wind/rain crushes deep passes, keeps checkdowns & run game alive!
                    p_pos = None
                    if pid and players.active(db):
                        prow = db.execute("SELECT pos FROM box WHERE lg=? AND pid=? AND day<? AND pos IS NOT NULL ORDER BY day DESC LIMIT 1", (lg, pid, str(cut))).fetchone()
                        p_pos = (prow[0] or '').upper().strip() if prow else None
                    if stat in ('passyd', 'passtd', 'longrec', 'passrush'):
                        weather_drag = -drag
                    elif stat == 'recyd':
                        weather_drag = 0.15 * drag if p_pos in ('RB', 'FB', 'HB') else (-0.30 * drag if p_pos == 'TE' else -0.85 * drag)
                    elif stat in ('catches', 'targets'):
                        weather_drag = 0.20 * drag if p_pos in ('RB', 'FB', 'HB', 'TE') else -0.25 * drag
                    elif stat in ('rushyd', 'rush', 'rushtd', 'longrush'):
                        weather_drag = 0.40 * drag
                    else:
                        weather_drag = 0.0
                    if wx_parts:
                        tail = ' — favors short passes & run game' if (rain >= 0.5 or w >= 12) else ''
                        factors.append(f'Outdoor ({", ".join(wx_parts)}){tail}')
                except (TypeError, ValueError):
                    pass

        # Team schedule congestion, away streak, scoring env, blowout risk, momentum & margin trend
        tm_games = _team_recent(db, lg, club, cut)
        for gday, ga, gh, _, _ in tm_games:
            tm_home_map[gday] = (gh == club)
        if tm_games and cut_d:
            try:
                gaps = [(cut_d - dt.date.fromisoformat(g[0])).days for g in tm_games]
                rest_days = float(max(0, min(gaps[0], 14)))
                g7 = float(sum(1 for d in gaps if d <= 7))
                g14 = float(sum(1 for d in gaps if d <= 14))
                if lg == 'NBA' and rest_days <= 1:
                    is_b2b = 1.0
                    factors.append('Back-to-back (0–1d rest)')
                elif lg == 'NFL' and rest_days <= 5:
                    is_b2b = 1.0
                    factors.append(f'Short week ({int(rest_days)}d rest)')
                for _, a, h, _, _ in tm_games:
                    if h == club:
                        break
                    away_streak += 1.0
                if away_streak >= 3:
                    factors.append(f'{int(away_streak)}-game road stretch')
            except (TypeError, ValueError):
                pass
            tm_totals = [ap + hp for _, _, _, ap, hp in tm_games[:6] if ap is not None and hp is not None]
            tm_res = [
                (1.0 if ((a == club and ap > hp) or (h == club and hp > ap)) else 0.0, (hp - ap) if h == club else (ap - hp))
                for _, a, h, ap, hp in tm_games if ap is not None and hp is not None
            ]
            tm_wr = sum(x[0] for x in tm_res) / len(tm_res) if tm_res else 0.5
            if len(tm_res) >= 8:
                l5_wr = sum(x[0] for x in tm_res[:5]) / 5.0
                team_win_momentum = max(-0.6, min(0.6, l5_wr - tm_wr))
                l5_mg = sum(x[1] for x in tm_res[:5]) / 5.0
                p_mg = sum(x[1] for x in tm_res[5:]) / len(tm_res[5:])
                scale_mg = 14.0 if lg == 'NFL' else 12.0
                margin_trend = max(-1.5, min(1.5, (l5_mg - p_mg) / scale_mg))
            if opponent:
                op_games = _team_recent(db, lg, opponent, cut)
                if op_games and cut_d:
                    try:
                        op_rest = float(max(0, min((cut_d - dt.date.fromisoformat(op_games[0][0])).days, 14)))
                        rest_adv = max(-6.0, min(6.0, rest_days - op_rest))
                    except (TypeError, ValueError):
                        pass
                    op_totals = [ap + hp for _, _, _, ap, hp in op_games[:6] if ap is not None and hp is not None]
                    op_wins = sum(1 for _, a, h, ap, hp in op_games if ap is not None and hp is not None and ((a == opponent and ap > hp) or (h == opponent and hp > ap)))
                    op_wr = op_wins / len(op_games)
                    blowout_risk = max(-1.0, min(1.0, tm_wr - op_wr))
                    if abs(blowout_risk) >= 0.45:
                        factors.append('Lopsided matchup (blowout risk)')
                    base_tot = 44.5 if lg == 'NFL' else 226.0
                    comb_tot = (sum(tm_totals + op_totals) / max(len(tm_totals + op_totals), 1))
                    scoring_env = max(-0.4, min(0.4, (comb_tot - base_tot) / base_tot))
                    if op_totals:
                        opp_pace_proxy = max(-0.4, min(0.4, ((sum(op_totals) / len(op_totals)) - base_tot) / base_tot))
                    if scoring_env >= 0.08:
                        factors.append(f'High-scoring env (~{int(round(comb_tot))} pts)')
                    elif scoring_env <= -0.08:
                        factors.append(f'Low-scoring grind (~{int(round(comb_tot))} pts)')

        # Travel distance & timezone shift (FIXED: uses game date cut_d for accurate DST!)
        if rows:
            last_day, last_club = rows[0][0], rows[0][1]
            prev_row = db.execute(
                "SELECT home FROM schedule WHERE lg=? AND day=? AND (away=? OR home=?) LIMIT 1",
                (lg, last_day, last_club, last_club),
            ).fetchone()
            prev_city = prev_row[0] if prev_row else last_club
            try:
                dist = venues.distance(lg, prev_city, game_city)
                travel_k = min(3.5, dist / 1000.0)
                if dist >= 1400:
                    factors.append(f'Long trip (~{int(round(dist,-2)):,} mi)')
                _, _, tz1 = venues.city(lg, prev_city)
                _, _, tz2 = venues.city(lg, game_city)
                ref_dt = dt.datetime(cut_d.year, cut_d.month, cut_d.day, 18, tzinfo=dt.timezone.utc) if cut_d else dt.datetime.now(dt.timezone.utc)
                tz_shift = abs((ref_dt.astimezone(tz1).utcoffset() - ref_dt.astimezone(tz2).utcoffset()).total_seconds()) / 3600.0
                if tz_shift >= 2:
                    factors.append(f'{int(tz_shift)}h timezone shift')
            except (KeyError, ValueError, TypeError):
                pass

        # Team injury pressure (Out / IR / Doubtful count)
        inj = db.execute(
            "SELECT note FROM availability WHERE lg=? AND club=? AND day<=? ORDER BY day DESC LIMIT 1",
            (lg, club, str(cut)),
        ).fetchone()
        if inj and inj[0]:
            import re as _re
            nums = [int(m.group(1)) for m in _re.finditer(r'(\d+)\s+(?:out|injured reserve|doubtful)', inj[0].lower())]
            inj_total = sum(nums)
            inj_count = min(2.0, inj_total / 8.0)
            if inj_total >= 4:
                factors.append(f'{inj_total} teammates out/IR (usage vacuum)')

    # Workload trend, efficiency trend, volatility, form slope, floor consistency, splits, starter trend & H2H
    loads = [float(r[3]) for r in rows if r[3] is not None and float(r[3]) > 0]
    workload_trend = 0.0
    if len(loads) >= 6:
        recent = sum(loads[:3]) / 3.0
        prior = sum(loads[3:15]) / len(loads[3:15])
        if prior > 0:
            workload_trend = max(-0.5, min(0.5, (recent - prior) / prior))
            if workload_trend >= 0.12:
                factors.append(f'Usage up (+{int(round(workload_trend*100))}% {"snaps" if lg=="NFL" else "min"})')
            elif workload_trend <= -0.12:
                factors.append(f'Usage down ({int(round(workload_trend*100))}% {"snaps" if lg=="NFL" else "min"})')

    eff_trend = 0.0
    effs = [float(r[4]) / float(r[3]) for r in rows if r[3] is not None and float(r[3]) > 0]
    if len(effs) >= 6:
        rec_e = sum(effs[:5]) / 5.0
        pri_e = sum(effs[5:20]) / len(effs[5:20])
        if pri_e > 1e-4:
            eff_trend = max(-0.6, min(0.6, (rec_e - pri_e) / pri_e))

    vals = [float(r[4]) for r in rows]
    volatility = 0.0
    form_slope = 0.0
    consistency_floor = 0.0
    mu_all = sum(vals) / len(vals) if vals else 0.0
    if len(vals) >= 5:
        if mu_all > 0.1:
            sd = math.sqrt(sum((v - mu_all) ** 2 for v in vals) / len(vals))
            volatility = min(2.5, sd / mu_all)
        l10_m = sum(vals[:10]) / len(vals[:10])
        if l10_m > 0.1:
            consistency_floor = min(1.5, min(vals[:5]) / l10_m)
    # Linear momentum slope over last 8 games (chronological: oldest -> newest)
    if len(vals) >= 6:
        ys = list(reversed(vals[:8]))
        m = len(ys)
        xm = (m - 1) / 2.0
        ym = sum(ys) / m
        den = sum((i - xm) ** 2 for i in range(m))
        if den > 0 and max(ym, 0.5) > 0:
            slope = sum((i - xm) * (ys[i] - ym) for i in range(m)) / den
            form_slope = max(-0.8, min(0.8, slope / max(ym, 0.5)))

    # Home/away venue split delta for this player (shrunk by sample size)
    home_away_split = 0.0
    if tm_home_map and is_home in (0.0, 1.0) and mu_all > 0.1:
        same_venue = [float(r[4]) for r in rows if r[0] in tm_home_map and tm_home_map[r[0]] == (is_home == 1.0)]
        if len(same_venue) >= 2:
            v_mean = sum(same_venue) / len(same_venue)
            shrunk = (len(same_venue) * (v_mean - mu_all)) / (len(same_venue) + 4.0)
            home_away_split = max(-0.5, min(0.5, shrunk / mu_all))

    # Starter status jump/drop (recent 3g vs prior 10g)
    starter_trend = 0.0
    if pid and players.active(db):
        st_rows = db.execute(
            "SELECT starter FROM box WHERE lg=? AND pid=? AND day<? AND starter IS NOT NULL ORDER BY day DESC LIMIT 13",
            (lg, pid, str(cut)),
        ).fetchall()
        if len(st_rows) >= 6:
            rec_st = sum(int(r[0]) for r in st_rows[:3]) / 3.0
            pri_st = sum(int(r[0]) for r in st_rows[3:]) / len(st_rows[3:])
            starter_trend = max(-1.0, min(1.0, rec_st - pri_st))
            if starter_trend >= 0.5:
                factors.append('Promoted to starter')
            elif starter_trend <= -0.5:
                factors.append('Moved out of starting role')

    # Player head-to-head delta vs this opponent (shrunk toward 0)
    h2h_player_delta = 0.0
    if opponent and mu_all > 0.1:
        h2h_vals = [float(r[4]) for r in rows if r[2] == opponent]
        if h2h_vals:
            h_mean = sum(h2h_vals) / len(h2h_vals)
            shrunk_h = (len(h2h_vals) * (h_mean - mu_all)) / (len(h2h_vals) + 4.0)
            h2h_player_delta = max(-0.5, min(0.5, shrunk_h / mu_all))

    travel_fatigue_ix = travel_k / max(rest_days, 1.0)
    opp_delta = opp_mult - 1.0
    sign = 1.0 if side in ('over', 'yes') else -1.0
    vec = [
        is_home,
        (rest_days - (7.0 if lg == 'NFL' else 2.0)) / (3.0 if lg == 'NFL' else 1.5),
        rest_adv / 3.0,
        g7 / 4.0,
        g14 / 8.0,
        min(5.0, away_streak) / 3.0,
        travel_k,
        tz_shift / 3.0,
        travel_fatigue_ix,
        surface_turf,
        weather_drag * sign,
        is_dome,
        workload_trend * sign,
        eff_trend * sign,
        volatility,
        opp_delta * sign,
        scoring_env * sign,
        blowout_risk * sign,
        inj_count * sign,
        form_slope * sign,
        consistency_floor * sign,
        home_away_split * sign,
        is_b2b * sign,
        starter_trend * sign,
        opp_pace_proxy * sign,
        team_win_momentum * sign,
        h2h_player_delta * sign,
        margin_trend * sign,
    ]
    return vec, factors[:5]


# ---------- Per-leg statistical model ----------

def sample_summary(rows, weights, cut):
    """Summarize the actual inputs to the recency-weighted player estimate."""
    newest = str(rows[0][0])
    gap = (dt.date.fromisoformat(str(cut)) - dt.date.fromisoformat(newest)).days
    effective = sum(weights)**2 / sum(w*w for w in weights)
    return dict(games=len(rows), newest=newest, gap_days=gap,
                effective_games=round(effective, 1),
                recent=[float(row[4]) for row in rows[:10]])


def fit_leg(db, lg, pid, stat, side, threshold, cut, opponent=None, rows=None, use_opp=True, params=None, use_hidden=True, usage_mult=1.0):
    """Return recency/club/opponent + Ridge hidden-variable + PAV-calibrated probability & Wilson 95% CI."""
    if rows is None:
        rows = fetch_rows(db, lg, pid, stat, cut, limit=50)
    n = len(rows)
    if n == 0:
        return dict(games=0, model_prob=None, raw_rate=None, last10_rate=None, opp_mult=1.0,
                    usage_mult=1.0, confidence='none', club=None, ci95=[0.0, 1.0], factors=[], rows=[])
    pr = params or load_params(lg)
    cur_club = rows[0][1]
    half_life = float(pr.get('half_life', 6.0 if lg == 'NFL' else 10.0))
    club_decay = float(pr.get('club_decay', 0.35))
    blend_param = float(pr.get('blend_param', 0.65))
    vals = [float(r[4]) for r in rows]
    weights = []
    for idx, r in enumerate(rows):
        w = 0.5 ** (idx / half_life)
        if r[1] != cur_club:
            w *= club_decay
        weights.append(w)
    wsum = sum(weights)
    w_mean = sum(v * w for v, w in zip(vals, weights)) / wsum
    w_var = sum(w * (v - w_mean) ** 2 for v, w in zip(vals, weights)) / wsum

    # Empirical rates
    is_over = (side in ('over', 'yes'))
    hits_vec = [1.0 if (v > threshold if is_over else v < threshold) else 0.0 for v in vals]
    raw_hits = int(sum(hits_vec))
    raw_rate = raw_hits / n
    ci95 = wilson_ci(raw_hits, n)
    l10 = hits_vec[:10]
    last10_rate = sum(l10) / len(l10)
    w_emp = sum(h * w for h, w in zip(hits_vec, weights)) / wsum

    # Current-team subset
    club_hits = [h for h, r in zip(hits_vec, rows) if r[1] == cur_club]
    club_rate = sum(club_hits) / len(club_hits) if club_hits else raw_rate

    # Opponent defense multiplier (position-specific when player position is known)
    if use_opp:
        if opponent is None:
            opponent = find_opponent(db, lg, cur_club, cut)
        pos_val = None
        if pid and players.active(db):
            pr_row = db.execute("SELECT pos FROM box WHERE lg=? AND pid=? AND day<? AND pos IS NOT NULL ORDER BY day DESC LIMIT 1", (lg, pid, str(cut))).fetchone()
            pos_val = pr_row[0] if pr_row else None
        opp_mult = opponent_multiplier(db, lg, stat, opponent, cut, pos=pos_val)
    else:
        opp_mult = 1.0

    # Clamp teammate-absence usage multiplier conservatively & apply cleanly alongside opp_mult
    usage_mult = max(0.85, min(1.12, float(usage_mult if usage_mult is not None else 1.0)))
    comb_mult = opp_mult * usage_mult

    # Parametric distribution probability (strictly over `threshold`)
    adj_mean = max(0.0, w_mean * comb_mult)
    adj_var = max(w_var * (comb_mult ** 2), 0.01)
    if stat in COUNT_STATS:
        k_floor = int(math.floor(threshold))
        p_param_over = negbin_sf(k_floor, adj_mean, adj_var)
    else:
        p_param_over = hurdle_over_prob(threshold, [v * comb_mult for v in vals], weights)

    p_param = p_param_over if is_over else (1.0 - p_param_over)

    # Blend parametric + recency-weighted empirical, then softly shrink toward 0.5 for small n
    blend = blend_param * p_param + (1.0 - blend_param) * w_emp
    eff_n = (wsum * wsum) / max(sum(w * w for w in weights), 1e-9)
    base_prior = float(pr.get('prior_strength', 2.5))
    prior_strength = base_prior if n >= 20 else max(base_prior * 2.0, 5.0)
    base_prob = max(0.01, min(0.99, (eff_n * blend + prior_strength * 0.5) / (eff_n + prior_strength)))

    # Hidden variables + gated Ridge residual adjustment (AI-Research-Platform ContextualSelector/Switcher)
    hidden_delta = 0.0
    factors = []
    if use_hidden:
        h_vec, factors = hidden_context(db, lg, cur_club, opponent, cut, stat, side, rows, opp_mult=opp_mult, pid=pid)
        if pr.get('ridge'):
            hidden_delta = predict_ridge(pr['ridge'], h_vec)
    adj_prob = max(0.01, min(0.99, base_prob + hidden_delta))

    # Held-out calibration: prefer Platt scaling (smooth 2-param logistic), fallback to smoothed PAV
    if use_hidden and pr.get('platt'):
        model_prob = apply_platt(adj_prob, pr['platt'], blend=0.80)
    elif use_hidden and pr.get('calibration'):
        model_prob = apply_isotonic(adj_prob, pr['calibration'], blend=0.40)
    else:
        model_prob = adj_prob

    # Two-stage volume x efficiency diagnostic (separates role/opportunity from per-unit rate)
    two_stage = None
    lv_pairs = [(float(r[3]), float(r[4]), w) for r, w in zip(rows, weights) if r[3] is not None and float(r[3]) > 0]
    if len(lv_pairs) >= 6:
        lws = sum(w for _, _, w in lv_pairs)
        w_load = sum(ld * w for ld, _, w in lv_pairs) / lws
        w_eff = sum((vl / ld) * w for ld, vl, w in lv_pairs) / lws
        if w_load > 0 and w_eff >= 0:
            unit = 'min' if lg == 'NBA' else 'snaps'
            two_stage = dict(load=round(w_load, 1), rate=round(w_eff, 3), proj=round(w_load * w_eff * comb_mult, 2), unit=unit)

    conf = 'high' if n >= 30 and eff_n >= 10 else ('medium' if n >= 15 else 'low')
    return dict(
        games=n,
        eff_n=round(eff_n, 1),
        sample=sample_summary(rows, weights, cut),
        model_prob=round(model_prob, 4),
        base_prob=round(base_prob, 4),
        hidden_delta=round(hidden_delta, 4),
        ci95=ci95,
        factors=factors,
        two_stage=two_stage,
        raw_rate=round(raw_rate, 4),
        last10_rate=round(last10_rate, 4),
        last10_n=len(l10),
        club_rate=round(club_rate, 4),
        club_n=len(club_hits),
        club=cur_club,
        opponent=opponent,
        opp_mult=round(opp_mult, 3),
        usage_mult=round(usage_mult, 3),
        w_mean=round(adj_mean, 2),
        confidence=conf,
        rows=rows,
    )


# ---------- Correlated Gaussian-copula combo simulator ----------

def prior_corr(a, b):
    """Conservative domain prior correlation on raw stat values for legs in the same game."""
    if a['lg'] != b['lg']:
        return 0.0
    same_player = bool(a.get('pid') and b.get('pid') and a['pid'] == b['pid'])
    same_game = bool(a.get('game') and b.get('game') and a['game'] == b['game'])
    if not same_player and not same_game:
        return 0.0
    same_team = (a['club'] == b['club'])
    s1, s2 = {a['stat'], b['stat']}, (a['stat'], b['stat'])
    if same_player:
        if s1 == {'ml', 'spread'}: return 0.82
        if s1 == {'passyd', 'passtd'}: return 0.52
        if s1 == {'passyd', 'comp'}: return 0.80
        if s1 == {'comp', 'att'}: return 0.82
        if s1 == {'passyd', 'att'}: return 0.62
        if s1 == {'def_sacks', 'qb_hits'}: return 0.68
        if s1 == {'def_sacks', 'tfl'}: return 0.62
        if s1 == {'tackles', 'tkl_solo'}: return 0.82
        if s1 == {'fgm_k', 'kick_pts'}: return 0.90
        if s1 == {'patm', 'kick_pts'}: return 0.45
        if s1 == {'stl', 'stocks'} or s1 == {'blk', 'stocks'}: return 0.68
        if s1 == {'dd', 'pts'} or s1 == {'dd', 'reb'} or s1 == {'dd', 'ast'}: return 0.45
        if s1 == {'reb', 'dreb'}: return 0.88
        if s1 == {'fgm', 'pts'}: return 0.88
        if s1 == {'rushyd', 'rush'}: return 0.72
        if s1 == {'rushyd', 'rushrec'}: return 0.78
        if s1 == {'recyd', 'rushrec'}: return 0.72
        if s1 == {'recyd', 'catches'}: return 0.78
        if s1 == {'recyd', 'targets'}: return 0.70
        if s1 == {'recyd', 'anytd'} or s1 == {'recyd', 'rectd'}: return 0.28
        if s1 == {'rushyd', 'anytd'} or s1 == {'rushyd', 'rushtd'}: return 0.25
        if s1 == {'pts', 'triples'}: return 0.55
        if s1 == {'pts', 'pra'} or s1 == {'pts', 'pr'} or s1 == {'pts', 'pa'}: return 0.85
        if s1 == {'reb', 'pra'} or s1 == {'ast', 'pra'}: return 0.55
        # NHL same-player
        if s1 == {'goals', 'nhl_pts'}: return 0.68
        if s1 == {'goals', 'sog'}: return 0.38
        if s1 == {'nhl_pts', 'nhl_ast'}: return 0.72
        if s1 == {'nhl_pts', 'nhl_ppp'}: return 0.50
        if s1 == {'nhl_ast', 'nhl_ppp'}: return 0.44
        # MLB same-player
        if s1 == {'mlb_hr', 'mlb_tb'}: return 0.78
        if s1 == {'mlb_hr', 'mlb_rbi'}: return 0.58
        if s1 == {'mlb_hr', 'mlb_h'}: return 0.45
        if s1 == {'mlb_h', 'mlb_tb'}: return 0.80
        if s1 == {'mlb_h', 'mlb_hrr'}: return 0.75
        if s1 == {'mlb_runs', 'mlb_hrr'}: return 0.62
        if s1 == {'mlb_rbi', 'mlb_hrr'}: return 0.62
        if s1 == {'mlb_k', 'mlb_outs'}: return 0.55
        if s1 == {'mlb_ha', 'mlb_outs'}: return -0.20
        if s1 == {'mlb_ha', 'mlb_er'}: return 0.60
        return 0.35
    if same_team:
        # Team moneyline/spread paired with same-team player props
        if s1 & {'ml', 'spread'}:
            other = (s1 - {'ml', 'spread'})
            if other & {'passtd', 'passyd', 'rushyd', 'rush', 'anytd', 'rushtd', 'rectd'}: return 0.24
            if other & {'pts', 'pra', 'triples'}: return 0.16
            if other & {'goals', 'nhl_pts', 'saves'}: return 0.22
            if other & {'mlb_h', 'mlb_hr', 'mlb_rbi', 'mlb_runs', 'mlb_hrr'}: return 0.18
            if other & {'mlb_k', 'mlb_outs'}: return 0.18
        if ('passyd' in s1 or 'passtd' in s1) and (s1 & {'recyd', 'catches', 'targets', 'rectd', 'anytd'}):
            return 0.30 if 'recyd' in s1 or 'catches' in s1 else 0.25
        if s1 <= {'rushyd', 'rush', 'rushrec'} and a['pos'] == 'RB' and b['pos'] == 'RB':
            return -0.22
        if s1 <= {'recyd', 'catches', 'targets'} and a['lg'] == 'NFL':
            return -0.05
        if a['lg'] == 'NBA' and s1 <= {'pts', 'triples'}:
            return -0.08
        if a['lg'] == 'NHL' and s1 <= {'goals', 'nhl_pts', 'nhl_ast', 'nhl_ppp'}:
            return 0.18
        if a['lg'] == 'MLB' and s1 <= {'mlb_h', 'mlb_hr', 'mlb_rbi', 'mlb_runs', 'mlb_hrr'}:
            return 0.15
        return 0.0
    # Same-game total paired with player props or opposing team bets
    if 'total' in s1:
        other = s1 - {'total'}
        if other & {'passyd', 'passtd', 'recyd', 'rushyd', 'anytd', 'pts', 'pra', 'goals', 'nhl_pts', 'mlb_h', 'mlb_hr', 'mlb_rbi', 'mlb_runs', 'mlb_hrr'}:
            return 0.26
        if other & {'saves'}: return 0.18
        if other & {'mlb_k', 'mlb_er'}: return 0.20 if 'mlb_er' in other else -0.18
        return 0.0
    # Opposing team moneylines/spreads in same game are strictly anti-correlated!
    if s1 <= {'ml', 'spread'}:
        return -0.82 if s1 == {'ml', 'spread'} else -0.92
    # Opposing teams in same game (shootout effect)
    if a['lg'] == 'NFL' and s1 <= {'passyd', 'passtd', 'recyd'}:
        return 0.10
    if a['lg'] == 'NFL' and ('passyd' in s1 and 'rushyd' in s1):
        return -0.08
    if a['lg'] == 'NBA' and s1 <= {'pts', 'pra', 'triples'}:
        return 0.08
    return 0.0


def simulate_combo(db, leg_specs, side='yes', allowed_misses=0, n_sims=4000, seed=42):
    """Gaussian-copula Monte Carlo using shrunk empirical Spearman + domain priors.

    leg_specs: list of dicts with keys:
      label, lg, pid, stat, side ('over'/'under'/'yes'/'no'), threshold, cut, club, game, pos, model_prob, rows
    """
    usable = [l for l in leg_specs if l.get('model_prob') is not None]
    if not usable:
        return None
    k = len(usable)
    probs = [l['model_prob'] for l in usable]
    indep = math.prod(probs)
    if side == 'no':
        indep_parent = 1.0 - indep
    else:
        indep_parent = indep

    # Key empirical game logs by (day, sorted_matchup) — NEVER correlate unrelated teams sharing a calendar date!
    maps = [
        {(r[0], '|'.join(sorted([str(r[1]), str(r[2])]))): float(r[4]) for r in (l.get('rows') or [])}
        for l in usable
    ]
    signs = [1.0 if l['side'] in ('over', 'yes') else -1.0 for l in usable]
    R = [[1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]
    pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = usable[i], usable[j]
            # Never correlate a leg with a duplicate of itself!
            if (a.get('pid'), a.get('stat'), a.get('side'), a.get('threshold')) == (b.get('pid'), b.get('stat'), b.get('side'), b.get('threshold')):
                continue
            same_lg = (a.get('lg') == b.get('lg'))
            same_player = bool(a.get('pid') and b.get('pid') and a['pid'] == b['pid'])
            same_game = bool(same_lg and a.get('game') and b.get('game') and a['game'] == b['game'])
            # Strict independence for legs in different games or different sports!
            if not same_lg or (not same_player and not same_game):
                continue
            prior_r = prior_corr(a, b)
            common = set(maps[i]) & set(maps[j])
            emp_n = len(common)
            if emp_n >= 10:
                xs = [maps[i][gk] for gk in common]
                ys = [maps[j][gk] for gk in common]
                emp_r = spearman(xs, ys)
                # Shrink empirical Spearman toward domain prior (25 pseudo-games)
                raw_r = (emp_n * emp_r + 25.0 * prior_r) / (emp_n + 25.0)
                src = f'data ({emp_n}g) + prior'
            else:
                raw_r = prior_r
                src = 'domain prior' if prior_r != 0 else ''
            signed_r = max(-0.92, min(0.92, raw_r * signs[i] * signs[j]))
            R[i][j] = R[j][i] = signed_r
            if abs(signed_r) >= 0.12:
                pairs.append(dict(
                    pair=f"{a['label']} ↔ {b['label']}",
                    corr=round(signed_r, 2),
                    source=src,
                ))
    pairs.sort(key=lambda x: abs(x['corr']), reverse=True)

    if k == 1:
        corr_prob = probs[0] if side == 'yes' else (1.0 - probs[0])
    else:
        L = cholesky_safe(R)
        z_cut = [norm_ppf(p) for p in probs]
        rng = random.Random(seed)
        miss_cap = int(allowed_misses or 0)
        hits = 0
        total_misses = 0
        for _ in range(n_sims):
            g = [rng.gauss(0.0, 1.0) for _ in range(k)]
            misses = 0
            for i in range(k):
                zi = 0.0
                row = L[i]
                for j in range(i + 1):
                    zi += row[j] * g[j]
                if zi >= z_cut[i]:
                    misses += 1
            total_misses += misses
            if misses <= miss_cap:
                hits += 1
        raw_corr = hits / n_sims
        corr_prob = (1.0 - raw_corr) if side == 'no' else raw_corr

    # If market probabilities were provided for every usable leg, simulate them through the SAME copula
    mkt_out = {}
    if all(l.get('market_prob') is not None for l in usable):
        mp = [float(l['market_prob']) for l in usable]
        m_indep = math.prod(mp)
        m_indep_p = (1.0 - m_indep) if side == 'no' else m_indep
        if k == 1:
            m_corr_p = mp[0] if side == 'yes' else (1.0 - mp[0])
        else:
            mz_cut = [norm_ppf(p) for p in mp]
            rng_m = random.Random(seed)
            miss_cap = int(allowed_misses or 0)
            mhits = 0
            for _ in range(n_sims):
                g = [rng_m.gauss(0.0, 1.0) for _ in range(k)]
                misses = 0
                for i in range(k):
                    zi = 0.0
                    row = L[i]
                    for j in range(i + 1):
                        zi += row[j] * g[j]
                    if zi >= mz_cut[i]:
                        misses += 1
                if misses <= miss_cap:
                    mhits += 1
            m_raw = mhits / n_sims
            m_corr_p = (1.0 - m_raw) if side == 'no' else m_raw
        mkt_out = dict(
            market_indep_prob=round(m_indep_p, 5),
            market_corr_prob=round(m_corr_p, 5),
            combo_edge=round(corr_prob - m_corr_p, 5),
            blended_prob=round(0.5 * corr_prob + 0.5 * m_corr_p, 5),
        )

    # Build mutually independent correlated clusters via connected components (no overlapping duplicate groups!)
    groups = []
    if k >= 2:
        adj = defaultdict(set)
        for i in range(k):
            for j in range(i + 1, k):
                if abs(R[i][j]) >= 0.08:
                    adj[i].add(j)
                    adj[j].add(i)
        visited = set()
        for start in range(k):
            if start in visited or not adj[start]:
                continue
            stack = [start]
            comp = []
            while stack:
                u = stack.pop()
                if u in visited:
                    continue
                visited.add(u)
                comp.append(u)
                for v in adj[u]:
                    if v not in visited:
                        stack.append(v)
            comp.sort()
            if len(comp) < 2:
                continue
            sub_k = len(comp)
            sub_p = [probs[i] for i in comp]
            sub_indep = math.prod(sub_p)
            sub_R = [[R[a][b] for b in comp] for a in comp]
            sub_L = cholesky_safe(sub_R)
            sub_z = [norm_ppf(p) for p in sub_p]
            rng_s = random.Random(seed + sum(comp))
            s_hits = 0
            n_g = min(n_sims, 4000)
            for _ in range(n_g):
                g = [rng_s.gauss(0.0, 1.0) for _ in range(sub_k)]
                ok = True
                for a in range(sub_k):
                    zi = 0.0
                    row = sub_L[a]
                    for b in range(a + 1):
                        zi += row[b] * g[b]
                    if zi >= sub_z[a]:
                        ok = False
                        break
                if ok:
                    s_hits += 1
            sub_corr = s_hits / n_g
            # Clean matchup label (e.g. "DAL vs PHX" instead of overlapping "DAL stack" + "PHX stack"!)
            games_in = sorted({usable[i].get('game') for i in comp if usable[i].get('game')})
            clubs_in = sorted({usable[i].get('club') for i in comp if usable[i].get('club')})
            if len(games_in) == 1 and '|' in games_in[0]:
                t1, t2 = games_in[0].split('|', 1)
                title = f'{t1} vs {t2}'
            elif len(clubs_in) == 1:
                title = f'{clubs_in[0]}'
            else:
                title = ' & '.join(clubs_in[:2])
            comp_set = set(comp)
            comp_labels = [usable[i]['label'] for i in comp]
            comp_pairs = []
            for a_i in range(len(comp)):
                for b_i in range(a_i + 1, len(comp)):
                    u, v = comp[a_i], comp[b_i]
                    if abs(R[u][v]) >= 0.12:
                        comp_pairs.append(dict(
                            pair=f"{usable[u]['label']} ↔ {usable[v]['label']}",
                            corr=round(R[u][v], 2),
                        ))
            comp_pairs.sort(key=lambda x: abs(x['corr']), reverse=True)
            # Collect any team key_outs attached to specs in this game cluster
            outs_map = {}
            for i in comp:
                for tc, olist in (usable[i].get('outs_map') or {}).items():
                    if olist and tc not in outs_map:
                        outs_map[tc] = olist
            groups.append(dict(
                label=f'{title} ({sub_k} legs)',
                matchup=title,
                lg=usable[comp[0]].get('lg'),
                legs=sub_k,
                leg_labels=comp_labels,
                correlated_prob=round(sub_corr, 4),
                independent_prob=round(sub_indep, 4),
                lift=round(sub_corr / sub_indep, 2) if sub_indep > 1e-6 else None,
                pairs=comp_pairs[:6],
                key_outs=outs_map,
            ))
        groups.sort(key=lambda g: g['legs'], reverse=True)

    # Expected misses (analytical, exact under marginals)
    exp_misses = sum(1.0 - p for p in probs)
    lift = round(corr_prob / indep_parent, 2) if indep_parent > 1e-6 else None
    res = dict(
        correlated_prob=round(corr_prob, 5),
        independent_prob=round(indep_parent, 5),
        corr_lift=lift,
        expected_misses=round(exp_misses, 2),
        n_sims=n_sims if k > 1 else 0,
        used_legs=k,
        total_legs=len(leg_specs),
        top_pairs=pairs[:6],
        groups=groups,
    )
    res.update(mkt_out)
    return res


# ---------- Strict walk-forward out-of-sample backtest ----------

def _synth_line(vals, stat):
    """Leak-free player-relative synthetic sportsbook line (rolling prior median, rounded to .5)."""
    sv = sorted(float(v) for v in vals)
    med = sv[len(sv) // 2]
    if stat in COUNT_STATS:
        return max(0.5, math.floor(med) + 0.5)
    return max(0.5, math.floor(med) + 0.5)


def backtest(db, lg='NFL', limit_games=1200, params=None, events=None, relative_lines=True):
    """Walk-forward test comparing raw 50g rate vs tuned 28-feature model on realistic player lines."""
    sample_stats = (
        ['passyd', 'rushyd', 'recyd', 'passtd', 'anytd', 'longrush']
        if lg == 'NFL'
        else ['pts', 'reb', 'ast', 'triples']
    )
    if events is None:
        events = []
        for stat in sample_stats:
            expr = players.STAT_SQL[stat]
            cond = 'att >= 15' if stat in ('passyd', 'passtd') else ('rush >= 6' if stat in ('rushyd', 'longrush') else ('targets >= 3' if stat in ('recyd', 'anytd') else 'load >= 20'))
            rows = db.execute(
                f"SELECT day, pid, opponent, {expr} FROM box WHERE lg=? AND day>='2026-09-01' AND {cond} AND {expr} IS NOT NULL ORDER BY day DESC LIMIT ?",
                (lg, limit_games // len(sample_stats)),
            ).fetchall()
            for r in rows:
                events.append((stat, None, *r))
    raw_b, mod_b, raw_ll, mod_ll, n = 0.0, 0.0, 0.0, 0.0, 0
    for stat, line, day, pid, opp, actual in events:
        hr = fetch_rows(db, lg, pid, stat, day, limit=50)
        if len(hr) < 20:
            continue
        use_line = _synth_line([r[4] for r in hr], stat) if (relative_lines or line is None) else line
        fit = fit_leg(db, lg, pid, stat, 'over', use_line, day, opponent=opp, rows=hr, params=params)
        y = 1.0 if actual > use_line else 0.0
        pr = min(max(fit['raw_rate'], 0.02), 0.98)
        pm = min(max(fit['model_prob'], 0.02), 0.98)
        raw_b += (pr - y) ** 2
        mod_b += (pm - y) ** 2
        raw_ll += -(y * math.log(pr) + (1.0 - y) * math.log(1.0 - pr))
        mod_ll += -(y * math.log(pm) + (1.0 - y) * math.log(1.0 - pm))
        n += 1
    if not n:
        return dict(league=lg, n=0)
    return dict(
        league=lg, n=n,
        raw_brier=round(raw_b / n, 4), model_brier=round(mod_b / n, 4),
        raw_logloss=round(raw_ll / n, 4), model_logloss=round(mod_ll / n, 4),
    )


def tune(db, limit_games=6000):
    """Multi-season (2022–present) 3-split chronological tuning with position-specific defense & Platt/PAV gating."""
    out = {}
    for lg in ('NFL', 'NBA'):
        sample_stats = (
            ['passyd', 'rushyd', 'recyd', 'passtd', 'anytd', 'longrush']
            if lg == 'NFL'
            else ['pts', 'reb', 'ast', 'triples']
        )
        per_stat = limit_games // len(sample_stats)
        events = []
        for stat in sample_stats:
            expr = players.STAT_SQL[stat]
            cond = 'att >= 15' if stat in ('passyd', 'passtd') else ('rush >= 6' if stat in ('rushyd', 'longrush') else ('targets >= 3' if stat in ('recyd', 'anytd') else 'load >= 20'))
            # Sample evenly across 2022-01-01 .. present (high sample power + full weather/schedule coverage)
            all_rows = db.execute(
                f"SELECT day, pid, opponent, pos, {expr} FROM box WHERE lg=? AND day>='2022-01-01' AND {cond} AND {expr} IS NOT NULL ORDER BY day ASC",
                (lg,),
            ).fetchall()
            if len(all_rows) > per_stat:
                step = len(all_rows) / per_stat
                all_rows = [all_rows[int(i * step)] for i in range(per_stat)]
            for r in all_rows:
                events.append((stat, *r))
        # Sort strictly chronologically for leak-free 3-split validation
        events.sort(key=lambda e: e[1])
        cache = []
        for stat, day, pid, opp, pos, actual in events:
            hr = fetch_rows(db, lg, pid, stat, day, limit=50)
            if len(hr) >= 20:
                line = _synth_line([r[4] for r in hr], stat)
                opp_m = opponent_multiplier(db, lg, stat, opp, day, pos=pos)
                h_vec, _ = hidden_context(db, lg, hr[0][1], opp, day, stat, 'over', hr, opp_mult=opp_m, pid=pid)
                cache.append((stat, line, day, pid, opp, pos, opp_m, actual, hr, h_vec))
        n = len(cache)
        if n < 120:
            out[lg] = dict(DEFAULT_PARAMS[lg], tuned_at=dt.datetime.now(dt.timezone.utc).date().isoformat(), n=n)
            continue
        i_val = (3 * n) // 5
        i_cal = (4 * n) // 5
        train_s, val_s, cal_s = cache[:i_val], cache[i_val:i_cal], cache[i_cal:]

        def _base_p(row, pr):
            stat, line, _, _, _, _, om, _, hr, _ = row
            cur_club = hr[0][1]
            hl, cd, bp = float(pr['half_life']), float(pr['club_decay']), float(pr['blend_param'])
            vals = [float(r[4]) for r in hr]
            ws = [0.5 ** (i / hl) * (cd if r[1] != cur_club else 1.0) for i, r in enumerate(hr)]
            wsum = sum(ws)
            wm = sum(v * w for v, w in zip(vals, ws)) / wsum
            wv = sum(w * (v - wm) ** 2 for v, w in zip(vals, ws)) / wsum
            hv_hit = [1.0 if v > line else 0.0 for v in vals]
            w_emp = sum(h * w for h, w in zip(hv_hit, ws)) / wsum
            adj_m, adj_v = max(0.0, wm * om), max(wv * om * om, 0.01)
            if stat in COUNT_STATS:
                p_par = negbin_sf(int(math.floor(line)), adj_m, adj_v)
            else:
                p_par = hurdle_over_prob(line, [v * om for v in vals], ws)
            blend = bp * p_par + (1.0 - bp) * w_emp
            eff_n = (wsum * wsum) / max(sum(w * w for w in ws), 1e-9)
            ps = float(pr.get('prior_strength', 2.5))
            return max(0.01, min(0.99, (eff_n * blend + ps * 0.5) / (eff_n + ps)))

        # 1. Tune base decay params on train split (zero repeated SQL!)
        best = dict(DEFAULT_PARAMS[lg])
        best_base = 999.0
        for hl in ((6.0, 9.0, 12.0) if lg == 'NFL' else (8.0, 12.0, 16.0)):
            for cd in (0.25, 0.40, 0.60):
                for bp in (0.50, 0.65, 0.80):
                    cand = dict(half_life=hl, club_decay=cd, blend_param=bp, prior_strength=2.5)
                    ll = 0.0
                    for row in train_s:
                        pm = min(max(_base_p(row, cand), 0.02), 0.98)
                        y = 1.0 if row[7] > row[1] else 0.0
                        ll += -(y * math.log(pm) + (1.0 - y) * math.log(1.0 - pm))
                    score = ll / len(train_s)
                    if score < best_base:
                        best_base = score
                        best = cand

        # 2. Fit ContextualSelector Ridge residual on train residuals, gate penalty λ on val split
        tr_bps = [_base_p(row, best) for row in train_s]
        va_bps = [_base_p(row, best) for row in val_s]
        ca_bps = [_base_p(row, best) for row in cal_s]
        X_tr = [row[9] for row in train_s]
        r_tr = [(1.0 if row[7] > row[1] else 0.0) - bp for row, bp in zip(train_s, tr_bps)]

        def val_ll(ridge_m):
            ll = 0.0
            for row, bp in zip(val_s, va_bps):
                p = max(0.02, min(0.98, bp + (predict_ridge(ridge_m, row[9]) if ridge_m else 0.0)))
                y = 1.0 if row[7] > row[1] else 0.0
                ll += -(y * math.log(p) + (1.0 - y) * math.log(1.0 - p))
            return ll / len(val_s)

        base_val_ll = val_ll(None)
        best_ridge = None
        best_val_ll = base_val_ll
        for lam in (50.0, 200.0, 600.0, 1500.0, 4000.0):
            rm = fit_ridge(X_tr, r_tr, lam)
            sc = val_ll(rm)
            if sc < best_val_ll - 1e-4:
                best_val_ll = sc
                best_ridge = rm

        # 3. Held-out calibration: pick best of uncalibrated vs Platt scaling vs smoothed min-bucket PAV
        cal_pts = []
        cal_pre = 0.0
        for row, bp in zip(cal_s, ca_bps):
            p = max(0.02, min(0.98, bp + (predict_ridge(best_ridge, row[9]) if best_ridge else 0.0)))
            y = 1.0 if row[7] > row[1] else 0.0
            cal_pts.append((p, y))
            cal_pre += -(y * math.log(p) + (1.0 - y) * math.log(1.0 - p))

        def score_ll(fn):
            return sum(-(y * math.log(max(0.02, min(0.98, fn(p)))) + (1.0 - y) * math.log(max(0.02, min(0.98, 1.0 - fn(p))))) for p, y in cal_pts)

        # Evaluate on second half of cal_s? Even cleaner: 2-fold CV inside cal_s to prevent in-sample calibration bias!
        mid_c = len(cal_pts) // 2
        platt_m = fit_platt(cal_pts[:mid_c], l2=1.0)
        blocks_m = pool_isotonic(cal_pts[:mid_c], min_n=max(20, len(cal_pts[:mid_c]) // 10))
        eval_pts = cal_pts[mid_c:]
        ev_raw = sum(-(y * math.log(max(0.02, min(0.98, p))) + (1.0 - y) * math.log(max(0.02, min(0.98, 1.0 - p)))) for p, y in eval_pts)
        ev_platt = sum(-(y * math.log(max(0.02, min(0.98, apply_platt(p, platt_m)))) + (1.0 - y) * math.log(max(0.02, min(0.98, 1.0 - apply_platt(p, platt_m))))) for p, y in eval_pts) if platt_m else ev_raw
        ev_pav = sum(-(y * math.log(max(0.02, min(0.98, apply_isotonic(p, blocks_m)))) + (1.0 - y) * math.log(max(0.02, min(0.98, 1.0 - apply_isotonic(p, blocks_m))))) for p, y in eval_pts) if blocks_m else ev_raw

        cal_kind = 'none'
        final_platt = None
        final_blocks = None
        best_ev = ev_raw
        if platt_m and ev_platt < best_ev - 1e-4:
            cal_kind = 'platt'
            best_ev = ev_platt
            final_platt = fit_platt(cal_pts, l2=1.0)
        if blocks_m and ev_pav < best_ev - 1e-4:
            cal_kind = 'pav'
            best_ev = ev_pav
            final_platt = None
            final_blocks = pool_isotonic(cal_pts, min_n=max(20, len(cal_pts) // 10))

        # Track non-zero feature count so we never silently ship dead features
        nz_feats = sum(1 for v in (best_ridge['scale'] if best_ridge else []) if abs(v - 1.0) > 1e-5)

        best['ridge'] = best_ridge
        best['platt'] = final_platt
        best['calibration'] = final_blocks
        best['cal_kind'] = cal_kind
        best['n_hidden'] = len(HIDDEN_NAMES)
        best['ridge_gain'] = round(base_val_ll - best_val_ll, 4)
        best['cal_logloss_pre'] = round(ev_raw / max(1, len(eval_pts)), 4)
        best['cal_logloss_post'] = round(best_ev / max(1, len(eval_pts)), 4)
        best['tuned_at'] = dt.datetime.now(dt.timezone.utc).date().isoformat()
        best['n'] = n
        out[lg] = best
        print(lg, f'tuned (train={len(train_s)}, val={len(val_s)}, cal={len(cal_s)}, hidden={len(HIDDEN_NAMES)}, active_vars={nz_feats}):',
              {k: best[k] for k in ('half_life', 'club_decay', 'blend_param', 'ridge_gain', 'cal_kind', 'cal_logloss_pre', 'cal_logloss_post')},
              'ridge_active=' + str(best_ridge is not None), flush=True)
    PARAMS_FILE.write_text(json.dumps(out, indent=2) + '\n')
    return out


if __name__ == '__main__':
    import sys
    disk = sqlite3.connect(players.ROOT / 'history.sqlite')
    db = sqlite3.connect(':memory:')
    disk.backup(db)
    disk.close()
    if '--tune' in sys.argv:
        tune(db)
    elif '--backtest' in sys.argv:
        for lg in ('NFL', 'NBA'):
            print(json.dumps(backtest(db, lg, limit_games=500)))
    db.close()
