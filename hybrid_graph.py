"""Pregame inductive graph features from prior box scores and the schedule.

No ID embeddings are trained. Messages pass from players to their past team
appearance sets, and from those sets to a projected player. The last *observed*
lineup is a proxy for the next one. Sharing a box score does not imply sharing
court time or a direct defensive assignment. Use a point-in-time data snapshot
for prospective evaluation; box scores here have game dates, not revision times.

The output is a superset of eligible precision_study rows. Index by (day, pid).
"""
from collections import defaultdict, deque
from math import sqrt

NAMES = (
    "graph_peer_form",         # last teammates' load-weighted performance surprises
    "graph_familiarity",       # prior team appearances with most recent teammates
    "graph_lineup_fit",        # player's residual in similar vs other lineups
    "graph_missing_share",     # recent team output absent from last known roster
    "graph_opp_role",          # defense vs similar prior workload
    "graph_opp_players",       # opponent's projected players vs league residuals
    "graph_head_to_head",      # player's own residual vs opponent
)
_STATS = {"NBA": {"pts", "reb", "ast", "triples"}, "NFL": {"recyd"}}


def _shrunk(history, neutral=6):
    """Zero prior with neutral pseudo-observations; unsupported edges return zero."""
    return sum(history)/(neutral+len(history))


def build(db, lg, stat, through):
    """Return lagged graph messages for scheduled games strictly before through.

    Surprise is a clipped z score measured against 8-20 previous appearances.
    Lineup messages use 12 team games, role and opponent-player messages use
    the most recent 80 opponents and 12 games respectively, and direct matchup
    messages use up to six appearances. All windows count games, not calendar days.
    """
    if stat not in _STATS.get(lg, ()):
        raise ValueError("Unsupported league or statistic")
    games = defaultdict(list)
    for day, a, b in db.execute(
            "SELECT day,away,home FROM schedule WHERE lg=? AND day<? ORDER BY day",
            (lg, str(through))):
        games[day].extend(((a, b), (b, a)))
    box = iter(db.execute(
        f"SELECT day,club,opponent,pid,{stat},load FROM box "
        f"WHERE lg=? AND day<? AND load>0 AND {stat} IS NOT NULL "
        "ORDER BY day,club,pid", (lg, str(through))))
    row = next(box, None)
    latest = {}
    teams = defaultdict(lambda: deque(maxlen=12))
    player = defaultdict(lambda: deque(maxlen=20))
    versus = defaultdict(lambda: deque(maxlen=6))
    role_defense = defaultdict(lambda: deque(maxlen=80))
    defenders = defaultdict(lambda: deque(maxlen=12))
    output = {}

    def role(pid):
        h = player[pid]
        # Lagged rotation status. Do not infer role from minutes in the target game.
        threshold = 26 if lg == "NBA" else 40
        return bool(h and sum(v[1] for v in h) >= threshold * len(h))

    def project(day, club, opp):
        roster = latest.get(club)
        if not roster:
            return
        rivals = latest.get(opp, {})
        opp_msg = sum(w*_shrunk(defenders[p]) for p, (w, _) in rivals.items())
        opp_msg /= max(1, sum(w for w, _ in rivals.values()))
        minutes = sum(w for w, _ in roster.values())
        form = sum(w*z for w, z in roster.values())
        snapshots = []
        total = missing = 0.
        for members, values, residuals in teams[club]:
            overlap = len(members & roster.keys())
            snapshots.append((members, overlap, residuals))
            total += sum(values.values())
            missing += sum(v for p, v in values.items() if p not in roster)
        for pid, (w, z) in roster.items():
            # Project co-appearance edges without materializing a dense graph.
            overlap_sum = weighted = original = 0.
            count = 0
            for members, overlap, residuals in snapshots:
                if pid not in members:
                    continue
                similarity = (overlap-1)/max(1, len(roster)-1)
                r = residuals.get(pid, 0.)
                overlap_sum += similarity
                weighted += similarity*r
                original += r
                count += 1
            fit = (weighted - overlap_sum*original/max(1, count))/(count+4)
            output[day, pid] = (
                (form-w*z)/max(1, minutes-w),
                overlap_sum/max(1, len(snapshots)),
                fit,
                missing/max(1, total),
                _shrunk(role_defense[opp, role(pid)], 20),
                opp_msg,
                _shrunk(versus[pid, opp]),
            )

    for day in games:
        while row is not None and row[0] < day:
            played = row[0]
            lineups = defaultdict(dict)
            values = defaultdict(dict)
            allowed = defaultdict(list)
            residuals = defaultdict(dict)
            seen = set()
            while row is not None and row[0] == played:
                _, club, opp, pid, value, load = row
                row = next(box, None)
                if pid in seen:
                    continue
                seen.add(pid)
                h = player[pid]
                z = 0.
                if len(h) >= 8:
                    mu = sum(v for v, _ in h)/len(h)
                    sd = sqrt(sum((v-mu)**2 for v, _ in h)/len(h))
                    z = max(-3., min(3., (value-mu)/max(1., sd)))
                    residuals[club][pid] = z
                    role_defense[opp, role(pid)].append(z)
                    versus[pid, opp].append(z)
                    allowed[opp].append(z)
                h.append((value, load))
                lineups[club][pid] = load, z
                values[club][pid] = value
            for club, roster in lineups.items():
                latest[club] = roster
                teams[club].append((set(roster), values[club], residuals[club]))
                if allowed[club]:
                    msg = _shrunk(allowed[club], 3)
                    for pid in roster:
                        defenders[pid].append(msg)
        for team, opp in games[day]:
            project(day, team, opp)
    return output
