# Workload ensemble | blend-v1

## Question

Can recent usage, projected minutes or snaps and role changes reduce probability error? This is an offline comparison and a prospective shadow test. The ensemble has no path to serving or automatic promotion. See **Model performance → Workload ensemble** for future paired grades.

## Historical replay

Snapshot 5221f9c. Train on September 2023 through August 2025. Select nonnegative weights on September 2025 through June 2026 using a 5 percentage point grid. Evaluate September through December 26, 2026. This evaluation period had already been examined during earlier research, so results are exploratory. The inputs freeze before each game date. Count only positive-workload appearances with recorded outcomes, prior lineup membership and usable history. Benchmark lines are the prior median rounded down plus 0.5. No contemporaneous bookmaker prices are used.

| Statistic | Examples | form-v1 Brier | Blend Brier | Neural / logistic / boosted weights |
|---|---:|---:|---:|---|
| NBA points | 7,702 | .240395 | .237635 | 0 / 75 / 25 |
| NBA rebounds | 7,689 | .233930 | .232478 | 0 / 60 / 40 |
| NBA assists | 7,152 | .229099 | .227575 | 0 / 80 / 20 |
| NBA made threes | 5,754 | .224785 | .222842 | 10 / 70 / 20 |
| NFL receiving yards | 2,389 | .242991 | .240996 | 40 / 20 / 40 |

Across 30,686 cases, Brier decreased by .001932 relative to form-v1. A 3,000-draw paired date bootstrap yielded a 95% interval of −.002532 to −.001368 for the difference. It does not cover model selection uncertainty or dependence across dates.

On a separate comparison within the same pool, 300 seeded examples per statistic were scored with the serving fit_leg function. Average Brier was .247311 for that reference and .232718 for the blend. The paired date interval for the change was −.020383 to −.008891. The reference uses published parameters potentially tuned on these dates, archived context and no remote weather calls. This is not a reconstruction of actual customer requests. Different weighting explains why these scores differ from the larger study.

## Reproduction

Use a disposable checkout with Python 3.12, NumPy, scipy 1.16.3 and xgboost 3.1.2. Use the snapshot above for the input archive, bootstrap and copy in the three precision scripts. Generated datasets are local only.

    python -c "import players; players.bootstrap()"
    python precision_study.py prepare
    python precision_study.py baseline
    python precision_study.py fit

The scheduled refresh refits the two auxiliary estimators using the same fixed historical cutoff. Only form-v1 forecasts issued within the previous 30 minutes and still more than 15 minutes before scheduled start are eligible. The comparison is independent of private picks. If training fails the optional workflow step can be retried without blocking normal score updates. Avoid changing the frozen recipe during prospective evaluation. A holdout gain does not establish profitability.
