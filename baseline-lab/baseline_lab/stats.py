"""Statistics helpers for benchmark acceptance rules (blueprint S3.7)."""
from __future__ import annotations

import math
import statistics
from typing import Optional


def summarize(values: list[float]) -> Optional[dict]:
    """n / median / mean / sd / cv / min / max for a sample of timings."""
    if not values:
        return None
    n = len(values)
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if n > 1 else 0.0
    cv = (sd / mean) if mean else None
    return {
        "n": n,
        "median": statistics.median(values),
        "mean": mean,
        "sd": sd,
        "cv": cv,
        "min": min(values),
        "max": max(values),
    }


def cv_ok(summary: Optional[dict], limit: float = 0.10) -> Optional[bool]:
    """CV <= 10% acceptance (blueprint MVP criterion #1). None if unknown."""
    if not summary or summary.get("cv") is None:
        return None
    return summary["cv"] <= limit


def significant(a: Optional[dict], b: Optional[dict]) -> Optional[bool]:
    """True only if |mean diff| > 2 * pooled SD (blueprint acceptance rule #4).

    Returns None when either sample is missing or empty.
    """
    if not a or not b or a["n"] < 2 or b["n"] < 2:
        return None
    pooled = math.sqrt((a["sd"] ** 2 + b["sd"] ** 2) / 2.0)
    if pooled == 0.0:
        return a["mean"] != b["mean"]
    return abs(a["mean"] - b["mean"]) > 2.0 * pooled


def pct_delta(old: float, new: float) -> Optional[float]:
    if old == 0:
        return None
    return (new - old) / old * 100.0
