"""Agreement rules for comparing two outputs of the cleaning pipeline.

Used for the repeatability (local run vs local run) and replicability (local
run vs Docker Release image) comparisons. The first output is the reference.

- Keys, list lengths, list order, strings, integers, booleans, raw values
  and nulls must match exactly. A missing value (null) never equals 0.
- Only derived decimal values (the keys in DERIVED_FLOAT_KEYS) may differ, by
  at most max(ABS_TOL, REL_TOL * abs(expected)).
"""

from __future__ import annotations

from typing import Any

DERIVED_FLOAT_KEYS = frozenset({"mean", "std", "median", "total"})
ABS_TOL = 1e-9
REL_TOL = 1e-9


def within_tolerance(actual: float, expected: float) -> bool:
    """Return True when a derived value agrees with its reference value."""
    return abs(actual - expected) <= max(ABS_TOL, REL_TOL * abs(expected))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def find_mismatches(reference: Any, candidate: Any, path: str = "$") -> list[str]:
    """Return a description of every place where candidate disagrees."""
    if isinstance(reference, dict) and isinstance(candidate, dict):
        problems: list[str] = []
        ref_keys, cand_keys = set(reference), set(candidate)
        for key in sorted(ref_keys - cand_keys):
            problems.append(f"{path}.{key}: missing from candidate")
        for key in sorted(cand_keys - ref_keys):
            problems.append(f"{path}.{key}: not in reference")
        for key in sorted(ref_keys & cand_keys):
            child = f"{path}.{key}"
            if key in DERIVED_FLOAT_KEYS and (
                _is_number(reference[key]) and _is_number(candidate[key])
            ):
                if not within_tolerance(float(candidate[key]), float(reference[key])):
                    problems.append(
                        f"{child}: {candidate[key]!r} differs from "
                        f"{reference[key]!r} beyond tolerance"
                    )
            else:
                problems.extend(find_mismatches(reference[key], candidate[key], child))
        return problems

    if isinstance(reference, list) and isinstance(candidate, list):
        if len(reference) != len(candidate):
            return [f"{path}: length {len(candidate)} differs from {len(reference)}"]
        problems = []
        for index, (ref_item, cand_item) in enumerate(zip(reference, candidate)):
            problems.extend(find_mismatches(ref_item, cand_item, f"{path}[{index}]"))
        return problems

    if type(reference) is not type(candidate) or reference != candidate:
        return [f"{path}: {candidate!r} differs from {reference!r}"]
    return []
