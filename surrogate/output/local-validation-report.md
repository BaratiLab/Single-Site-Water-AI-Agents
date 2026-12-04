# c35 local trust-region surrogate v3 experiment

The local model is **rejected**, and its unregistered prospective batch must
not be launched.

## Validation

- Local training rows: 40
- Temporal provenance groups: 6
- Selected/nearest gate MAE ratio: 0.9878
- Worst-gate Spearman: 0.1310
- Actual passing rows: 3
- Passing rows recovered in top 10: 0
- Passing rows recovered in top 20: 0

All three predeclared exploratory checks failed. Nearest-neighbor was selected
for six of seven final targets, showing that the other learners added almost no
stable local information.

## Frozen prospective batch

- Points: 32
- Projected Tier A cost: 3040 ps
- Model-predicted passes: 27
- Registered: no
- Simulation authorized: no
- Recommended for launch: **no**

The high predicted pass count is not credible because temporal validation yielded
36 false positives among 40 local rows and could not rank the true passes. The
batch is retained solely as reproducible evidence of what was tested.

Batch SHA-256: `3b39f85e8b152c6b60550d0e75254d71643e66ff79651c1d527fa51258751d23`
