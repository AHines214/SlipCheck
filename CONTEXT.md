# NBA pregame evidence

This offline research adapter retrieves dated assignments and injury statuses. It uses exact event, team and cutoff matching rather than asking a language model to infer who was available. It never sends slips or names to a provider. Raw downloaded files and derived SQLite caches should stay local.

## Reproduce the archive

Start in the repository root with an initialized history.sqlite, Python 3.12, tzdata on Windows and PowerShell 7. Run the download in a clean checkout. The 2027 archive uses the season ending year.

    python -c "import players; players.bootstrap()"
    pwsh ./context_download.ps1
    python context_feed.py build
    python -m unittest test_context_feed

If specific official dates fail, rerun with -start and -end set to those ISO dates and rebuild. Start a fresh Python process after updating the cache. Do not commit context-crews.txt, context-injury.csv or context-cache.sqlite. The study snapshot contains 1,203 referee assignment sheets for games during calendar 2026 through December 26, and 24,817 team/report/game injury snapshots. Later releases may change the archive. For 465 scheduled games between October 20 and December 26, all 465 had crew IDs and 457 home teams had a submitted injury report at a one-hour cutoff.

## Time and provenance

- The [NBA assignments page](https://official.nba.com/referee-assignments/) describes an approximate 9 a.m. Eastern announcement. The [public NBA archive](https://official.nba.com/wp-json/api/v1/get-game-officials?date=2026-12-23) contains assignments by date, not the original posting time. The lookup assumes availability after 9 a.m. Eastern, flags the matching evidence as an archival proxy and returns retrieval time. Revisions or substitutions are possible. This is a sensitivity study only. For prospective tests, preserve the first live capture and require actual retrieval before prediction.
- [SportsDataverse archives NBA injury report versions](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_injury_report). The [dataset description](https://github.com/sportsdataverse/hoopR-nba-stats-data/blob/main/docs/datasets/injury_report.md) defines report_datetime as US Eastern wall time. The adapter converts to UTC and retrieves the most recent submitted team snapshot strictly before the supplied cutoff. Out includes doubtful. Missing evidence leaves zeros and an unset known flag. Name matching can miss aliases. Opponent absences default to zero when unknown.
- Prior-day personal fouls and free throws are aggregated by official across both teams. Crew means shrink toward historical league averages using 25 pseudo-team appearances. Team and player contrasts use their own historical baselines with 15 and 12 pseudo-appearances. ref_foul_z scales by a fixed four fouls, clipped to three units. These are descriptive associations with no pace or selection adjustment and do not imply bias or causation.

## Optional evidence tool

Call context_feed.evidence(db, day, team, opp, pid, name, cutoff) for numeric features and supporting source URLs. Use a timezone-aware cutoff. For a local MCP stdio client, install the Python mcp SDK separately and configure the command as python with the absolute path to context_feed.py followed by mcp. The read-only nba_evidence tool accepts those same arguments except db. It uses the local history.sqlite and cached archive and never accepts SQL or an arbitrary URL. The SDK is optional and not used by the serving path.
