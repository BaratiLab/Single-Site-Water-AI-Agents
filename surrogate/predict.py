"""Inspect one advisory prediction without registering a candidate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib

from .model import SurrogateModel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coefficients", type=Path,
                        help="JSON object containing all eight active coefficients")
    parser.add_argument("--model", type=Path,
                        default=Path(__file__).with_name("output") / "tier-a-surrogate.joblib")
    parser.add_argument("--allow-rejected-diagnostic", action="store_true",
                        help="inspect a rejected model without authorizing candidate advice")
    args = parser.parse_args(argv)
    model = joblib.load(args.model)
    if not isinstance(model, SurrogateModel):
        raise TypeError("artifact is not a c35 surrogate model")
    if not model.accepted_for_candidate_advice and not args.allow_rejected_diagnostic:
        raise RuntimeError(
            "model failed locked validation; use --allow-rejected-diagnostic only for inspection")
    coefficients = json.loads(args.coefficients.read_text())
    print(json.dumps(model.predict_coefficients(coefficients), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
