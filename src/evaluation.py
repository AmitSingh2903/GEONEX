"""Numerical scoring primitives for future sensitivity analysis."""

import math
from pathlib import Path

import yaml

from .spatial_engine import distance_km

CONFIG_PATH = Path(__file__).resolve().parents[1] / "configs/evaluation.yaml"


def read_config(path=CONFIG_PATH):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def distance_tolerance(reference_km, rule):
    return max(rule["absolute_floor_km"], reference_km * rule["relative_fraction"])


def score_distance(predicted_km, reference_km, rule):
    if any(not math.isfinite(x) or x < 0 for x in (predicted_km, reference_km)):
        raise ValueError("Distances must be finite and nonnegative")
    signed = predicted_km - reference_km
    tolerance = distance_tolerance(reference_km, rule)
    return dict(parsed_prediction=predicted_km, reference_value=reference_km,
                raw_error_km=abs(signed), signed_error_km=signed,
                relative_error=abs(signed) / reference_km if reference_km else None,
                applied_tolerance_km=tolerance, within_tolerance=abs(signed) <= tolerance)


def score_coordinates(predicted, reference, rule):
    error = distance_km(predicted, reference)
    return dict(parsed_prediction=vars(predicted), reference_value=vars(reference), raw_error_km=error,
                applied_tolerance_km=rule["maximum_km"], within_tolerance=error <= rule["maximum_km"])
