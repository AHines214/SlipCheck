# SlipCheck Context 0.5

## Start on Windows with Ubuntu in WSL

Download SlipCheckContext.tar.gz into your betting neural network folder and open the Ubuntu terminal there. Stop any previous job with Ctrl+C if using the same terminal. Extract once.

    tar -xzf SlipCheckContext.tar.gz && cd SlipCheckContext
    bash run.sh check && bash run.sh start

Keep the terminal open. Open http://127.0.0.1:8768 on your PC. For subsequent starts, use bash run.sh start from the new folder or double-click Start-Windows.cmd in the extracted folder. This is a loopback-only service. The phone-width interface does not enable remote access.

Python 3.10+ with SQLite, lzma and system time zones is sufficient on Ubuntu 24.04. No pip installs, login or GPU required. Optional text recognition needs tesseract-ocr and its English language files. Reserve about 150 MB of space for startup. The first launch expands a compressed data snapshot and builds indexes. It leaves your previous app, imported logs and database separate. Re-import any personal logs into this version if needed. Never copy the old database over this one.

## First run

Choose Try a sample matchup to inspect the offline San Antonio versus Chicago example. For live markets paste a public Kalshi URL. The app sends only validated market identifiers to Kalshi. A link with no parent side defaults to showing the listed combination. Switching to No changes only the parent. Confirm that selections and settlement terms match the original before interpreting any results.

- Context compares both teams. Use the status filter to see all 80 fields, including unavailable and inapplicable ones. Open the team tabs to check the opposing team. No estimated flight connections, exact arrival times or private family data are invented.
- Players & workload shows participants from the last five available team games. Select a player to see up to 50 recorded appearances. This is historical participation, not the expected lineup. A name change, ambiguous ID, recent transfer or incomplete stat feed may prevent a match.
- Recent games & venues shows prior results. NFL temperatures and wind are historical observations where available. The optional outdoor forecast button sends approximate venue coordinates to Open-Meteo. It uses the nearest scheduled UTC hour, not field-specific sensor readings. Precipitation is the previous hour total. It never feeds the historical research.
- Database coverage shows totals, source lags and gaps. Feature research shows exploratory validation scores. There is no trained ticket predictor, betting recommendation, joint win estimate or trading code.
- The screenshot/manual page handles NBA made threes. For example, select 2026-12-18 and enter Desmond Bane over 2.5 made threes. Review the extracted text before continuing. Custom CSV rows with an exact name override the bundled NBA history for that person if eligible rows exist.

## Data and limitations

The included team and player snapshot was prepared December 18, 2026. Only regular-season scores are included. NBA data runs through Dec 16. NFL scores run through Dec 17 and player records through Dec 14. San Francisco at the Chargers on Dec 17 has no player rows in this snapshot. Team coverage means at least one record, not a guarantee of a complete roster. NBA uses played flags including appearances rounded to zero minutes. NFL uses positive offensive, defensive or special-teams snaps. Some participants lack a separate stat row. Missing yards or catches remain null and are excluded from rates. Rate displays require 20 usable appearances. They are descriptive, not a settlement replay. Overtime, injury refunds and non-participation are governed by each contract.

Public Kalshi count thresholds are matched by series, exact normalized name, last recorded team, date and threshold. Supported identifiers include KXNBA3PT, KXNBAPTS, KXNBAREB, KXNBAAST, KXNFLPASSYDS, KXNFLRECYDS, KXNFLREC and KXNFLRUSHYDS where present. Unknown or conflicting inputs do not receive a guessed rate. Other betting platforms and iOS share extensions remain future work.

The schedule uses starting years. Regular seasons beginning 2021 through 2025 are complete for team scores. Results from the season starting in 2026 are partial. All historical queries use prior calendar dates only and stop at the current UTC day. Matchup workloads count prior records within the game-date window. For future games, intervening games have not been played yet. Workload omits playoffs and cup finals. Dated archives can be revised and lack exact first-publication timestamps. These are retrospective comparisons, not fully point-in-time training data.

## Commands

- bash run.sh refresh updates scores, active-season player logs, schedules and current public availability summaries. Stop the server first, back up history.sqlite, and restart afterwards. League updates run independently and may fail if upstream formats change. Check each printed result and the coverage panel. Availability is shown only when the exact prior calendar day's snapshot exists. A missed day stays missing. No background task is installed.
- bash run.sh research reruns the offline screening and updates screen.json. Reload the page to read it.
- bash run.sh import filename.csv adds your own NBA made-three logs with the columns shown in fixture.csv. Use ISO game and publication dates, unique names and full-game records. Do not import the synthetic example.
- bash run.sh demo uses synthetic data for manual entry only. bash run.sh replay still scores only manual imports. The check command uses a synthetic replay as one smoke test. It is not a model accuracy result.

## Research design

research.py generates 35 candidates per league from seven additional home-minus-away indicators and 28 pairwise interactions. The baseline is a logistic regression on smoothed season win-rate difference with intercept. Each candidate is fit separately with fixed L2 regularization and training-only scaling. Inputs are collected before updating the day's games. Games with fewer than three prior season games on either side, ties, neutral venues and trips from an unknown neutral location are excluded. Train on starting years 2021–23, compare Brier score and log loss in 2024, leave 2025 out. A lower score on one validation period after multiple comparisons can be chance. Candidate selection is not promoted into live estimates. No neural network weights are shipped.
