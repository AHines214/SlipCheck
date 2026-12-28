# SlipCheck combined forecast study

The combined forecast reduced Brier score by **0.000171** against the frozen workload blend. The paired 95% interval spans −0.000661 to +0.000295. This is a small, uncertain gain. Keep serving the existing live model and collect fresh pregame predictions for the candidate without referee inputs.

## What changed

The reference combines logistic, XGBoost and neural workload forecasts. A regularized second stage adjusts the reference using lagged teammate and opponent graph features, a neural graph prediction, workload scenarios and pregame context. The scenarios sum Markov paths directly to avoid simulation noise. They model limited workloads and early exits using proxies, not observed in-game injuries.

The NBA study uses [dated evidence](CONTEXT.md) for availability and crew assignments. Historical foul and free throw estimates for officials, teams and players shrink toward broader baselines. Injury reports must precede the one-hour pregame cutoff. Archived assignments covered 465 of 465 games, but the assumed 9 a.m. Eastern release cannot establish what each original posting showed. NFL availability uses recent team history only. NFL forecasts have no referee input.

The optional read-only MCP tool exposes the underlying evidence. The experiment uses structured retrieval. It does not evaluate generated text or Bellman–Ford shortest paths.

## Results on the same 15,169 outcomes

Lower Brier is better. Accuracy classifies at 50%. Each removal retains the other components and refits the adjustment. Removing a base learner renormalizes remaining weights. Removing neural predictions retains graph features. Removing interactions drops explicit product terms.

| Forecast | Brier | Accuracy |
|---|---:|---:|
| Workload reference | 0.232961 | 60.498% |
| Full combination | 0.232790 | 60.676% |
| Without referees | **0.232605** | 60.545% |
| Without injuries | 0.233083 | 60.380% |
| Without both context groups | 0.232902 | 60.472% |
| Without graph | 0.232862 | 60.657% |
| Without workload scenarios | 0.232774 | 60.617% |
| Without explicit interactions | 0.232781 | 60.610% |
| Without logistic base | 0.233274 | 60.749% |
| Without neural predictions | 0.232784 | 60.676% |
| Without trees | 0.232947 | 60.525% |

Removing injury information hurt the full model on this sample. Removing crew information helped. Even the lowest Brier score has a difference interval spanning zero (−0.000728 to +0.000016 against the reference). Choosing the best row after comparing variants can overstate its advantage.

For the NBA alone, adding injuries and referees together changed Brier by −0.000111 versus neither (95% interval −0.000658 to +0.000396). The interaction contrast, both minus injury-only minus referee-only plus neither, was +0.000004 (−0.000031 to +0.000037). There is no clear evidence of extra benefit from combining those two inputs.

## Evaluation limits

Base training used September 2023 through August 2025. Blend selection used September 2025 through June 2026. The adjustment fit used September 1 through November 21, 2026. Evaluation ran November 22 through December 26, 2026 across 33 game dates, with 14,282 NBA and 887 NFL outcomes. Intervals resample game dates in pairs across models 3,000 times. Multiple outcomes share a game or player. Earlier research already examined this season.

Lines are synthetic, using the floored median of up to 20 prior appearances plus 0.5. Grading requires positive workload. These results cannot establish live performance, profitability, or accuracy on actual sportsbook lines. Brier score measures mean squared probability error. It is not a percentage of incorrect picks.

## Reproduce

Use Python 3.12 in a clean checkout. The study used the historical database pack from commit 5221f9c. Automatic pack refreshes and revisions to external archives can change the numbers. See [archive setup](CONTEXT.md) for PowerShell and source details.

    python -m pip install numpy==2.3.5 scipy==1.16.3 xgboost==3.1.2 tzdata
    python -c "import players; players.bootstrap()"
    pwsh ./context_download.ps1
    python context_feed.py build
    python hybrid_study.py prepare --rebuild
    python hybrid_study.py graph
    python hybrid_study.py context
    python hybrid_study.py evaluate

Compare precision-results/ablation.json with the [saved report](hybrid_report.json) for market-level results, input coverage, log loss and intervals. Raw archives and intermediate predictions stay local.
