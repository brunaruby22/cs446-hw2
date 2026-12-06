import math
from typing import List


def compute_value(op: str, values: List[float]) -> float:
    if not values:
        raise ValueError("Values list cannot be empty")

    if op == "sum":
        res = float(sum(values))
    elif op == "avg":
        res = float(sum(values)) / len(values)
    elif op == "min":
        res = float(min(values))
    elif op == "max":
        res = float(max(values))
    elif op == "multiply":
        res = 1.0
        for v in values:
            res *= v
    else:
        raise ValueError(f"Unknown operation: {op}")

    if not math.isfinite(res):
        raise FloatingPointError("Result is not finite")

    return res