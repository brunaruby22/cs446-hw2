import math
import time
from typing import List, Union

def compute_value(op: str, values: List[float]) -> float:
    if not values:
        raise ValueError("Values list cannot be empty")
    
    # The spec says result is compared numerically, and 64-bit float used.
    # We need to check if result is finite.
    
    res: float = 0.0
    if op == "sum":
        res = sum(values)
    elif op == "avg":
        res = sum(values) / len(values)
    elif op == "min":
        res = min(values)
    elif op == "max":
        res = max(values)
    elif op == "multiply":
        res = 1.0
        for v in values:
            res *= v
    else:
        raise ValueError(f"Unknown operation: {op}")
    
    if not math.isfinite(res):
        raise FloatingPointError("Result is not finite")
        
    return res
