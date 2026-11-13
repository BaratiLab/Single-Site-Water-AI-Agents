"""Small, auditable EOS regressions without a mandatory NumPy dependency."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    aug = [list(map(float, a[i])) + [float(b[i])] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda row: abs(aug[row][col]))
        if abs(aug[pivot][col]) < 1e-14:
            raise ValueError("singular EOS design matrix")
        aug[col], aug[pivot] = aug[pivot], aug[col]
        scale = aug[col][col]
        aug[col] = [v / scale for v in aug[col]]
        for row in range(n):
            if row != col:
                factor = aug[row][col]
                aug[row] = [x - factor * y for x, y in zip(aug[row], aug[col])]
    return [aug[i][-1] for i in range(n)]


@dataclass(frozen=True)
class EOSFit:
    estimator: str
    coefficients: list[float]
    residual_sum_squares: float
    residual_degrees_of_freedom: int
    intercept_bar: float
    kappa_bar_inverse: float
    alpha_K_inverse: float

    def as_dict(self) -> dict:
        return asdict(self)


def fit(states: list[dict], estimator: str = "global-linear", rho0: float = 0.99705, temperature0: float = 298.15) -> EOSFit:
    if estimator not in {"global-linear", "quadratic"}:
        raise ValueError("supported fit estimators are global-linear and quadratic")
    rows, pressure = [], []
    for state in states:
        dr = float(state["density_g_cm3"]) - rho0
        dt = float(state["temperature_K"]) - temperature0
        row = [1.0, dr, dt]
        if estimator == "quadratic":
            row += [dr * dr, dr * dt, dt * dt]
        rows.append(row)
        pressure.append(float(state["pressure_bar"]))
    p = len(rows[0]) if rows else 0
    if len(rows) <= p:
        raise ValueError(f"EOS fit requires more than {p} states for residual degrees of freedom")
    xtx = [[sum(row[i] * row[j] for row in rows) for j in range(p)] for i in range(p)]
    xty = [sum(row[i] * y for row, y in zip(rows, pressure)) for i in range(p)]
    beta = _solve(xtx, xty)
    residuals = [y - sum(c * x for c, x in zip(beta, row)) for row, y in zip(rows, pressure)]
    if beta[1] == 0:
        raise ValueError("zero density slope")
    kappa = 1.0 / (rho0 * beta[1])
    return EOSFit(estimator, beta, sum(x * x for x in residuals), len(rows) - p, beta[0], kappa, beta[2] * kappa)


def discrepancy(direct_bar: float, fitted_bar: float, direct_se: float, fitted_se: float) -> dict[str, float]:
    delta = float(direct_bar) - float(fitted_bar)
    combined = math.hypot(float(direct_se), float(fitted_se))
    return {"delta_bar": delta, "combined_standard_error_bar": combined, "z_score": delta / combined if combined else math.inf}
