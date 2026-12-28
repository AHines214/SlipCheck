# SlipCheck Context 0.5

Local NBA/NFL context, player workload, and historical replay tool running on `http://127.0.0.1:8768`.

**Requirements:** Python 3.10+ (standard library only — `sqlite3`, `lzma`, `zoneinfo`). No `pip install`, login, or GPU required. Reserve about 150 MB of disk space for the first launch, which expands `pack.db.xz` into `history.sqlite` and builds indexes.

## Run locally on macOS

1. Open **Terminal**, clone the repo, and enter the folder:
   ```bash
   git clone https://github.com/AHines214/SlipCheck.git
   cd SlipCheck
   ```
2. Verify Python (`3.10+`), bootstrap the database, and run tests:
   ```bash
   bash run.sh check
   ```
3. Start the local server:
   ```bash
   bash run.sh start
   ```
4. Open **http://127.0.0.1:8768** in your browser. Keep Terminal open while using the app (`Ctrl+C` to stop).
5. *(Optional)* For screenshot OCR, install Tesseract: `brew install tesseract`.

## Run locally on Windows

### Option A: Native Windows (PowerShell / Command Prompt)

1. Install **Python 3.10+** (from python.org or Microsoft Store) and **Git**, then open **PowerShell**:
   ```powershell
   git clone https://github.com/AHines214/SlipCheck.git
   cd SlipCheck
   ```
2. Bootstrap the database and run the test suite:
   ```powershell
   python -c "import players; players.bootstrap()"
   python -m unittest
   ```
3. Start the local server:
   ```powershell
   python app.py
   ```
4. Open **http://127.0.0.1:8768** in your browser. Keep PowerShell open while using the app (`Ctrl+C` to stop).

### Option B: Windows with WSL (Ubuntu 24.04)

1. Open your Ubuntu WSL terminal, clone the repo, and run:
   ```bash
   git clone https://github.com/AHines214/SlipCheck.git
   cd SlipCheck
   bash run.sh check && bash run.sh start
   ```
2. Open **http://127.0.0.1:8768** in your Windows browser.
3. For subsequent starts, run `bash run.sh start` or double-click `Start-Windows.cmd` (configured for `Ubuntu-24.04`).
4. *(Optional)* For screenshot OCR in WSL: `sudo apt-get update && sudo apt-get install -y tesseract-ocr tesseract-ocr-eng`.

> **Note:** This is a loopback-only service (`127.0.0.1:8768`). Do not copy an older `history.sqlite` over this version's database.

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

## Player history and replay checks

The sample panel shows the latest recorded game before the analysis date and the newest ten available values. Effective sample size is the square of the sum of recency and team weights divided by their sum of squares. It describes weight concentration, not forecast accuracy. The panel opens automatically below ten effective games or for a gap longer than ten days in the NBA or 21 days in the NFL. These are display thresholds only. A long gap can reflect rest, offseason or incomplete data.

Run `bash run.sh check` and `node test_sample_ui.cjs` to check the server, replay and panel logic. The player snapshot excludes same-day and future names and positions.

## Model performance

Open **Model performance** below the slip form or GET /monitor. The public sample is independent of browser Track record. Hosted analysis no longer logs submitted legs to the local scoreboard. The monitor contains public player aggregates and anonymous POST counts, p95 time and server errors over the last 500 requests since process start.

### Forecast ledger

The scheduled refresh runs forecast_lab.py before repacking the database. SQLite keeps model weights, ledger rows, feature snapshots and activation history across Render deployments. The refresh uses a rolling 24-hour horizon, an initial 30-minute start buffer and a final 15-minute issuance check. Each player, stat and date gets at most one forecast. Lines are the floor of the median of up to 20 prior appearances plus 0.5. These are public benchmark overs, not actual ticket prices or return estimates. The sample selects players in the last lineup with 12 prior appearances, recent workload of at least 10, positive median and a gap of at most 30 days.

Grading requires a final result and matching player appearance with positive workload at least eight hours after scheduled start. Missing results expire after seven days. Rescheduled or nonparticipating cases can be voided. No private tickets or user identifiers go into these tables.

### Models and release policy

Five 12-unit tanh networks share training examples across players within a statistic. They use player-specific prior form, opportunity and workload, team lineup turnover, opponent residuals, rest and venue. Team availability counts and dates are archived separately. They are excluded from neural training because historical reports lack reliable publication timestamps. The constant comparison uses the training prevalence. Train from September 2023 through August 2025 with prior history for features, validate from September 2025 through June 2026. Set a new VERSION to train a new generation and keep existing weights. NumPy is required only when training a missing generation.

Only prospectively issued forecasts with the same baseline fingerprint qualify. A baseline retune can reset eligible counts. Require 20 graded dates and at least 100 outcomes in each chronological half. Both halves must improve Brier by at least 0.002, improve log loss and clear a two-standard-error daily gain heuristic. Limit accuracy regression to one percentage point and absolute bias regression to two points. This repeated check is an operational heuristic, not a formal significance test. Active selections revert on failing the gate. Only matching pregame overs at the identical line, date, player, team and opponent can use the promoted probability. Usage-adjusted slip forecasts retain their baseline. Set SLIPCHECK_BASELINE_ONLY=1 to bypass neural serving.

The dashboard flags stale refreshes after 12 hours and input shifts over 0.75 training standard deviations in the latest 200 samples once at least 30 exist. Small groups are descriptive only. The most recent 100 outcomes are compared with the full history. Bias is average predicted probability minus observed over rate.

## Combined forecast research

See the [time-split ablation study](HYBRID.md) for the impact of injury reports, referee history, player graphs and workload scenarios. The experiment runs offline and leaves live forecasts unchanged.
