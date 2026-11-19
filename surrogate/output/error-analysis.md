# c35 Tier A surrogate v1 error analysis

The v1 surrogate remains **rejected**. This analysis changes neither the model
nor its acceptance thresholds and does not mutate the campaign.

## Main result

The rejection is not explained by a large coefficient-distribution shift. The
limiting problem is prediction and ranking of the pressure-screen response, while
the tree ensemble also loses important local RDF accuracy relative to nearest
neighbor.

| Target | Tree MAE | Neighbor MAE | Ratio | Tree rank correlation |
|---|---:|---:|---:|---:|
| central_pressure_abs_error_bar | 0.6854 | 0.7196 | 0.953 | 0.604 |
| pressure_screen_relative_to_c34 | 0.6204 | 0.6392 | 0.971 | 0.634 |
| cohesion_relative_error | 0.4504 | 0.4849 | 0.929 | 0.890 |
| rdf_rmse | 0.2618 | 0.1939 | 1.350 | 0.861 |
| nve_range_kj_mol_bead | 0.0944 | 0.0915 | 1.032 | 0.540 |
| minimum_pair_distance_A | 0.0136 | 0.0131 | 1.037 | 0.752 |

## Boundary coverage

All 384 locked rows fail. None is within twice the frozen
worst-property gate; only two are within three times the gate. Pressure
screen is the worst property for every locked row. The locked test is
therefore valid evidence of poor global ranking, but it cannot demonstrate
whether the model enriches the extremely narrow pass boundary.

## Information discarded by v1

All 2255 of 2255 registered Tier A evidence files
are present. They contain signed pressure at all three densities, pressure targets,
coordination, cohesion, and other diagnostics. V1 learned only absolute/aggregate
gate metrics, losing the direction of pressure corrections.

## Requirements for a v2

- Use signed pressure residuals at all three densities as targets; derive aggregate gates only after prediction.
- Select property-specific learners inside nested provenance-group cross-validation rather than forcing one learner on every property.
- Treat generations 9 and 10 as exposed; they cannot serve as a new locked test.
- Freeze v2 before collecting a prospective independently constructed validation batch containing deliberate boundary-region cases.
- Do not authorize candidate advice unless the prospective batch meets predeclared ranking, error, calibration, and enrichment criteria.

No v2 candidate advice is authorized by this report.
