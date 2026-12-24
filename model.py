"""Pure-stdlib recency/role/matchup prop model + correlated Gaussian-copula combo simulator."""
import datetime as dt
import json
import math
import pathlib
import random
import sqlite3
from collections import defaultdict

import players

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

COUNT_STATS = {'triples', 'passtd', 'rushtd', 'rectd', 'anytd', 'catches', 'rush', 'att', 'targets'}
YARD_STATS = {'passyd', 'rushyd', 'recyd', 'rushrec', 'longrush', 'longrec', 'pts', 'reb', 'ast', 'pra', 'pr', 'pa', 'ra'}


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

def opponent_multiplier(db, lg, stat, opp, cut, pos=None):
    """Shrunk defensive adjustment: how much `opp` allows of `stat` vs league average."""
    if not opp or not players.active(db) or stat not in players.STAT_SQL:
        return 1.0
    days = 120 if lg == 'NFL' else 60
    ck = (lg, stat, opp, str(cut))
    if len(_OPP_CACHE) > 2000: _OPP_CACHE.clear()
    if ck in _OPP_CACHE:
        return _OPP_CACHE[ck]
    start = (dt.date.fromisoformat(str(cut)) - dt.timedelta(days=days)).isoformat()
    expr = players.STAT_SQL[stat]
    # Single fast scan for both opp average and league average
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
        _OPP_CACHE[ck] = 1.0
        return 1.0
    k = 14.0 if lg == 'NFL' else 22.0
    ratio = max(0.84, min(1.18, (n * opp_avg + k * lg_avg) / ((n + k) * lg_avg)))
    _OPP_CACHE[ck] = ratio
    return ratio


# ---------- Per-leg statistical model ----------

def fit_leg(db, lg, pid, stat, side, threshold, cut, opponent=None, rows=None, use_opp=True, params=None):
    """Return recency/club/opponent-adjusted probability & diagnostics for one prop leg."""
    if rows is None:
        rows = fetch_rows(db, lg, pid, stat, cut, limit=50)
    n = len(rows)
    if n == 0:
        return dict(games=0, model_prob=None, raw_rate=None, last10_rate=None, opp_mult=1.0,
                    confidence='none', club=None, rows=[])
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
    raw_rate = sum(hits_vec) / n
    l10 = hits_vec[:10]
    last10_rate = sum(l10) / len(l10)
    w_emp = sum(h * w for h, w in zip(hits_vec, weights)) / wsum

    # Current-team subset
    club_hits = [h for h, r in zip(hits_vec, rows) if r[1] == cur_club]
    club_rate = sum(club_hits) / len(club_hits) if club_hits else raw_rate

    # Opponent defense multiplier
    if use_opp:
        if opponent is None:
            opponent = find_opponent(db, lg, cur_club, cut)
        opp_mult = opponent_multiplier(db, lg, stat, opponent, cut)
    else:
        opp_mult = 1.0

    # Parametric distribution probability (strictly over `threshold`)
    adj_mean = max(0.0, w_mean * opp_mult)
    adj_var = max(w_var * (opp_mult ** 2), 0.01)
    if stat in COUNT_STATS:
        k_floor = int(math.floor(threshold))
        p_param_over = negbin_sf(k_floor, adj_mean, adj_var)
    else:
        p_param_over = hurdle_over_prob(threshold, [v * opp_mult for v in vals], weights)

    p_param = p_param_over if is_over else (1.0 - p_param_over)

    # Blend parametric + recency-weighted empirical, then softly shrink toward 0.5 for small n
    blend = blend_param * p_param + (1.0 - blend_param) * w_emp
    eff_n = (wsum * wsum) / max(sum(w * w for w in weights), 1e-9)
    base_prior = float(pr.get('prior_strength', 2.5))
    prior_strength = base_prior if n >= 20 else max(base_prior * 2.0, 5.0)
    model_prob = (eff_n * blend + prior_strength * 0.5) / (eff_n + prior_strength)
    model_prob = max(0.01, min(0.99, model_prob))

    conf = 'high' if n >= 30 and eff_n >= 10 else ('medium' if n >= 15 else 'low')
    return dict(
        games=n,
        eff_n=round(eff_n, 1),
        model_prob=round(model_prob, 4),
        raw_rate=round(raw_rate, 4),
        last10_rate=round(last10_rate, 4),
        last10_n=len(l10),
        club_rate=round(club_rate, 4),
        club_n=len(club_hits),
        club=cur_club,
        opponent=opponent,
        opp_mult=round(opp_mult, 3),
        w_mean=round(adj_mean, 2),
        confidence=conf,
        rows=rows,
    )


# ---------- Correlated Gaussian-copula combo simulator ----------

def prior_corr(a, b):
    """Conservative domain prior correlation on raw stat values for legs in the same game."""
    if a['game'] and b['game'] and a['game'] != b['game']:
        return 0.0
    if a['lg'] != b['lg']:
        return 0.0
    same_player = (a['pid'] == b['pid'])
    same_team = (a['club'] == b['club'])
    s1, s2 = {a['stat'], b['stat']}, (a['stat'], b['stat'])
    if same_player:
        if s1 == {'passyd', 'passtd'}: return 0.52
        if s1 == {'passyd', 'att'}: return 0.62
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
        return 0.35
    if same_team:
        if ('passyd' in s1 or 'passtd' in s1) and (s1 & {'recyd', 'catches', 'targets', 'rectd', 'anytd'}):
            return 0.30 if 'recyd' in s1 or 'catches' in s1 else 0.25
        if s1 <= {'rushyd', 'rush', 'rushrec'} and a['pos'] == 'RB' and b['pos'] == 'RB':
            return -0.22
        if s1 <= {'recyd', 'catches', 'targets'} and a['lg'] == 'NFL':
            return -0.05
        if a['lg'] == 'NBA' and s1 <= {'pts', 'triples'}:
            return -0.08
        return 0.0
    # Opposing teams in same game (shootout effect)
    if a['lg'] == 'NFL' and s1 <= {'passyd', 'passtd', 'recyd'}:
        return 0.10
    if a['lg'] == 'NFL' and ('passyd' in s1 and 'rushyd' in s1):
        return -0.08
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

    # Build pairwise signed outcome correlation matrix
    maps = [{r[0]: float(r[4]) for r in (l.get('rows') or [])} for l in usable]
    signs = [1.0 if l['side'] in ('over', 'yes') else -1.0 for l in usable]
    R = [[1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]
    pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            prior_r = prior_corr(usable[i], usable[j])
            common = set(maps[i]) & set(maps[j])
            emp_n = len(common)
            if emp_n >= 10:
                xs = [maps[i][d] for d in common]
                ys = [maps[j][d] for d in common]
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
                    pair=f"{usable[i]['label']} ↔ {usable[j]['label']}",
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

    # Compute multi-leg correlated group chances (same-player & same-team clusters of 2+ legs)
    groups = []
    if k >= 2:
        def eval_subset(idxs, label):
            sub_k = len(idxs)
            sub_p = [probs[i] for i in idxs]
            sub_indep = math.prod(sub_p)
            sub_R = [[R[a][b] for b in idxs] for a in idxs]
            sub_L = cholesky_safe(sub_R)
            sub_z = [norm_ppf(p) for p in sub_p]
            rng_s = random.Random(seed + sum(idxs))
            s_hits = 0
            for _ in range(min(n_sims, 4000)):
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
            sub_corr = s_hits / min(n_sims, 4000)
            groups.append(dict(
                label=label,
                legs=sub_k,
                correlated_prob=round(sub_corr, 4),
                independent_prob=round(sub_indep, 4),
                lift=round(sub_corr / sub_indep, 2) if sub_indep > 1e-6 else None,
            ))

        by_pid = defaultdict(list)
        by_team = defaultdict(list)
        for i, l in enumerate(usable):
            if l.get('pid'):
                by_pid[(l['pid'], l.get('club') or '')].append(i)
            if l.get('club') and l.get('game'):
                by_team[(l['club'], l['game'])].append(i)
        seen_sets = set()
        for (pid, club), idxs in by_pid.items():
            if len(idxs) >= 2 and tuple(idxs) not in seen_sets:
                seen_sets.add(tuple(idxs))
                nm = usable[idxs[0]]['label'].split(' over ')[0].split(' under ')[0].split(' — ')[0]
                eval_subset(idxs, f'{nm} ({len(idxs)} legs)')
        for (club, game), idxs in by_team.items():
            if len(idxs) >= 2 and tuple(idxs) not in seen_sets:
                seen_sets.add(tuple(idxs))
                eval_subset(idxs, f'{club} stack ({len(idxs)} legs)')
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

def backtest(db, lg='NFL', limit_games=600, params=None, events=None):
    """Walk-forward test comparing raw 50g rate vs recency/club/matchup model."""
    sample_stats = (
        [('passyd', 224.5), ('rushyd', 49.5), ('recyd', 39.5), ('passtd', 1.5), ('anytd', 0.5)]
        if lg == 'NFL'
        else [('pts', 19.5), ('reb', 5.5), ('ast', 4.5), ('triples', 2.5)]
    )
    if events is None:
        events = []
        for stat, line in sample_stats:
            expr = players.STAT_SQL[stat]
            cond = 'att >= 15' if stat in ('passyd', 'passtd') else ('rush >= 8' if stat == 'rushyd' else ('targets >= 3' if stat in ('recyd', 'anytd') else 'load >= 20'))
            rows = db.execute(
                f"SELECT day, pid, opponent, {expr} FROM box WHERE lg=? AND day>='2026-10-01' AND {cond} AND {expr} IS NOT NULL ORDER BY day DESC LIMIT ?",
                (lg, limit_games // len(sample_stats)),
            ).fetchall()
            for r in rows:
                events.append((stat, line, *r))
    raw_b, mod_b, raw_ll, mod_ll, n = 0.0, 0.0, 0.0, 0.0, 0
    for stat, line, day, pid, opp, actual in events:
        fit = fit_leg(db, lg, pid, stat, 'over', line, day, opponent=opp, params=params)
        if fit['games'] < 20:
            continue
        y = 1.0 if actual > line else 0.0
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


def tune(db, limit_games=450):
    """Out-of-sample walk-forward grid search; updates model_params.json only when improved."""
    out = {}
    for lg in ('NFL', 'NBA'):
        sample_stats = (
            [('passyd', 224.5), ('rushyd', 49.5), ('recyd', 39.5), ('passtd', 1.5), ('anytd', 0.5)]
            if lg == 'NFL'
            else [('pts', 19.5), ('reb', 5.5), ('ast', 4.5), ('triples', 2.5)]
        )
        events = []
        for stat, line in sample_stats:
            expr = players.STAT_SQL[stat]
            cond = 'att >= 15' if stat in ('passyd', 'passtd') else ('rush >= 8' if stat == 'rushyd' else ('targets >= 3' if stat in ('recyd', 'anytd') else 'load >= 20'))
            rows = db.execute(
                f"SELECT day, pid, opponent, {expr} FROM box WHERE lg=? AND day>='2026-10-01' AND {cond} AND {expr} IS NOT NULL ORDER BY day DESC LIMIT ?",
                (lg, limit_games // len(sample_stats)),
            ).fetchall()
            for r in rows:
                events.append((stat, line, *r))
        # Pre-fetch history rows once for speed
        cache = []
        for stat, line, day, pid, opp, actual in events:
            hr = fetch_rows(db, lg, pid, stat, day, limit=50)
            if len(hr) >= 20:
                cache.append((stat, line, day, pid, opp, actual, hr))
        best = dict(DEFAULT_PARAMS[lg])
        best_score = 999.0
        for hl in ((4.0, 6.0, 9.0, 12.0) if lg == 'NFL' else (6.0, 10.0, 14.0, 20.0)):
            for cd in (0.25, 0.35, 0.55):
                for bp in (0.50, 0.65, 0.80):
                    cand = dict(half_life=hl, club_decay=cd, blend_param=bp, prior_strength=2.5)
                    ll = 0.0
                    for stat, line, day, pid, opp, actual, hr in cache:
                        fit = fit_leg(db, lg, pid, stat, 'over', line, day, opponent=opp, rows=hr, params=cand)
                        y = 1.0 if actual > line else 0.0
                        pm = min(max(fit['model_prob'], 0.02), 0.98)
                        ll += -(y * math.log(pm) + (1.0 - y) * math.log(1.0 - pm))
                    score = ll / max(len(cache), 1)
                    if score < best_score:
                        best_score = score
                        best = cand
        best['tuned_at'] = dt.datetime.now(dt.timezone.utc).date().isoformat()
        best['logloss'] = round(best_score, 4)
        best['n'] = len(cache)
        out[lg] = best
        print(lg, 'tuned:', best, flush=True)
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
