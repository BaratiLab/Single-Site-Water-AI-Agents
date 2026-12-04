# Symbolic-response protocol-deviation audit

The original checkpoint `c0a518fe7681316c49ddd962ab72103323302593b40a2dc801931df162bf9428` is preserved. One conditional `a=+1` continuation reached 2,200 ps at 288.15 K because the controller omitted the required projected-resolvability check at the 2,000 ps boundary. The excess 200 ps for each of three replicas is diagnostic-only and excluded below.

## Corrected 2 ns decision

| amplitude | expansion response | 95% half-width | pressure | pressure gate | projected resolvable by 4 ns |
|---:|---:|---:|---:|:---:|:---:|
| -1 | 6.9343416e-06 | 7.0801254e-05 | -59.782 | False | False |
| +1 | -1.2310002e-05 | 6.5755977e-05 | 35.233 | True | False |

Neither sign proceeds. `a=-1` fails pressure and has a sub-threshold unresolved response. `a=+1` remains unresolved, and even optimistic 4 ns scaling cannot overcome the locked-parent uncertainty floor. No `±2`, calibration, or Tier B work is authorized.

Audit SHA-256: `0b54c840fe3a3d95566edc11cd5164c4204765de5401308a1a7efe77f8469208`.
