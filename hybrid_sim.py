"""Player over probabilities conditional on a graded appearance.

Exact, four-period Markov mixture for research. Limited workload and early exit
are latent states, not diagnosed injuries. Low and very low loads proxy their
frequencies. The pseudo-counts, recovery and context sensitivities are fixed
hypotheses, not fitted medical or officiating effects. Test them out of sample.

The prior player games must predate kickoff. Context is optional, numeric and
as-of: ref_foul_z is a centered crew foul-rate z score, injury_out is a count
of unavailable teammates. Missing context makes no adjustment. Do not use a
player's own no-show as a loss. This is a marginal, not a parlay simulator.
"""
from math import floor, isfinite, sqrt
from statistics import median


def _clip(x, low, high):
    return min(high, max(low, x))


def _transitions(low, very_low, n, foul_z):
    """Empirical Bayes proxies for a three-state chain.

    Beta(2,18) and Beta(0.5,19.5) smooth per-game low-load frequencies.
    Convert them to per-boundary hazards over three quarter boundaries.
    The reduced-workload state includes possible foul trouble.
    """
    limited = 1 - (1 - (low + 2) / (n + 20)) ** (1 / 3)
    limited = _clip(limited * (1 + .15 * foul_z), 0, .6)
    exit_rate = 1 - (1 - (very_low + .5) / (n + 20)) ** (1 / 3)
    return (
        ((1 - exit_rate) * (1 - limited), (1 - exit_rate) * limited, exit_rate),
        ((1 - exit_rate) * .4, (1 - exit_rate) * .6, exit_rate),
        (0., 0., 1.),
    )


def _volume(matrix):
    """Sum all paths by state and accrued workload in eighths of a full game."""
    mass = {(0, 2): 1.}
    for _ in range(3):
        new = {}
        for (state, units), p in mass.items():
            for nxt, transition in enumerate(matrix[state]):
                if transition:
                    key = nxt, units + (2 - nxt)
                    new[key] = new.get(key, 0.) + p * transition
        mass = new
    totals = [0.] * 9
    for (_, units), p in mass.items():
        totals[units] += p
    return [(i / 8, p) for i, p in enumerate(totals) if p]


def _three_tail(attempts, threshold, alpha, beta):
    """Beta-binomial predictive tail; integrate conversion uncertainty exactly."""
    if threshold < 0:
        return 1.
    if attempts <= threshold:
        return 0.
    p = 1.
    for i in range(attempts):
        p *= (beta + i) / (alpha + beta + i)
    cdf = p
    for k in range(threshold):
        p *= (attempts - k) / (k + 1) * (alpha + k) / (beta + attempts - k - 1)
        cdf += p
    return _clip(1 - cdf, 0., 1.)


def simulate(hist, line, lg, stat, context=None, seed=42):
    """Return P(stat > line), with ties excluded from the over event.

    Rows: (day, club, stat, positive minutes/snaps, attempts/targets[, starter]),
    oldest first. Exact summation makes the seed unnecessary. For threes use
    shot attempts with a Beta(2,4) conversion prior. For other markets shift
    each historical outcome by expected production on the change in exposure,
    retaining empirical residuals. Fractional values use stochastic rounding
    integrated analytically. Rebounds and assists use minutes, not shot volume.
    """
    if stat not in {"NBA": ("pts", "triples", "ast", "reb"), "NFL": ("recyd",)}.get(lg, ()):
        raise ValueError("Unsupported league or statistic")
    rows = list(hist)[-20:]
    if len(rows) < 12 or not isfinite(line):
        raise ValueError("Need 12 prior appearances and a finite line")
    if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected strictly chronological history")
    vals = [float(r[2]) for r in rows]
    loads = [float(r[3]) for r in rows]
    usage = [float(r[4] or 0) for r in rows]
    if (not all(isfinite(v) for v in vals + loads + usage)
            or min(loads) <= 0 or min(usage) < 0):
        raise ValueError("Invalid history")
    context = context or {}
    foul = float(context.get("ref_foul_z") or 0) if lg == "NBA" else 0.
    out = float(context.get("injury_out") or 0)
    foul = _clip(foul, -3, 3) if isfinite(foul) else 0.
    out = _clip(out, 0, 5) if isfinite(out) else 0.
    n = len(rows)
    typical = median(loads)
    very_low = sum(t < .35 * typical for t in loads)
    low = sum(t < .7 * typical for t in loads) - very_low
    paths = _volume(_transitions(low, very_low, n, foul))
    # Normalize against neutral exposure so history's existing low loads are
    # not counted again as a downward shift in mean workload.
    neutral = _volume(_transitions(low, very_low, n, 0.)) if foul else paths
    norm = sum(v * p for v, p in neutral)
    weights = [2 ** ((i + 1 - n) / 10) for i in range(n)]
    mass = sum(weights)

    def average(values):
        return sum(v * w for v, w in zip(values, weights)) / mass

    workload = .6 * average(loads) + .4 * sum(loads[-4:]) / 4
    workload = min(48 if lg == "NBA" else 100, workload * (1 + .012 * out))
    exposure = loads
    opportunity = workload
    if stat in ("pts", "triples", "recyd") and sum(usage) > 0:
        exposure = usage
        rate = .75 * average(usage) / average(loads) + .25 * sum(usage[-4:]) / sum(loads[-4:])
        opportunity = workload * rate * (1 + .01 * out)
    if stat == "pts":
        opportunity *= 1 + .012 * foul
    center = average(exposure)
    efficiency = average(vals) / center
    threshold = floor(line)
    threes = stat == "triples" and sum(usage) > 0 and all(
        0 <= v <= u for v, u in zip(vals, usage))
    if threes:
        a = 2 + mass * average(vals)
        b = 4 + mass * (average(usage) - average(vals))
        cache = {}

        def tail(k):
            if k not in cache:
                cache[k] = _three_tail(k, threshold, a, b)
            return cache[k]

    total = 0.
    for volume, probability in paths:
        target = opportunity * volume / norm
        hits = 0.
        for value, observed, weight in zip(vals, exposure, weights):
            if threes:
                expected = max(0., target + (observed - center) * sqrt(volume))
                k = floor(expected)
                hit = tail(k) + (expected - k) * (tail(k + 1) - tail(k))
            else:
                shifted = value + efficiency * (target - observed)
                # Retain half of ordinary intra-game variation in opportunity.
                shifted += .5 * efficiency * (observed - center) * volume
                hit = _clip(shifted - threshold, 0., 1.)
            hits += weight * hit
        total += probability * hits / mass
    return _clip(total, .001, .999)
