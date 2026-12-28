# NBA offline model comparison

Run `python -m pip install numpy` in a research environment, then `python nba_shadow.py`. No new runtime dependency is needed for the application. This offline script uses an in-memory database and does not change forecasts. Run as its own process, since it temporarily disables injury adjustments and resets the SRS cache.

## Question

Can a small neural network improve on calibration alone? A fixed blend gives 75% weight to the logistic calibration of the original model and 25% to the neural network. The blend was specified after examining 2024 and 2025 and before inspecting the partial 2026 outcomes.

## Evaluation

Train once on 3,533 games from seasons starting in 2021–23. At each game, use only earlier dates for team results, requiring ten games for each team. Compute the home win probability with the original moneyline logic. Historical injury snapshots are unavailable, so disable injury effects. Use only that probability for logistic calibration. The eight-unit tanh network also uses the gaps in margins, win rates, recent win rates and rest. Fit feature scaling only on training data. No odds or profits are evaluated.

Each cell shows Brier score / log loss. Lower is better. Snapshot at 28ee0b5.

| Season starting | Games | Original | Logistic | Neural | Blend |
|---|---:|---|---|---|---|
| 2024 | 1230 | .214649 / .622539 | .209496 / .606129 | .209914 / .607832 | .209325 / .605993 |
| 2025 | 1230 | .208095 / .610602 | .205088 / .597419 | .207579 / .603232 | .205453 / .598230 |
| 2026 through Dec 16 | 395 | .230733 / .665196 | .219907 / .628435 | .222204 / .634173 | .220181 / .629147 |

The blend beats the neural network and raw baseline in each window. Logistic calibration alone wins two windows, including the fresh partial season. Differences between the blend and calibration are small. Prioritize calibration for prospective testing, preserve the live model and avoid tuning again on these samples. The partial season is a retrospective check, not evidence of profitability or player-prop performance.
