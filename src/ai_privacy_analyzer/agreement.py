"""Agreement rules for comparing two outputs of the cleaning pipeline.

Used for the repeatability (local run vs local run) and replicability (local
run vs Docker Release image) comparisons. The first output is the reference.

- Keys, list lengths, list order, strings, integers, booleans, raw values
  and nulls must match exactly. A missing value (null) never equals 0.
- Only derived decimal values (the keys in DERIVED_FLOAT_KEYS) may differ, by
  at most max(ABS_TOL, REL_TOL * abs(expected)).

Usage:
    python -m ai_privacy_analyzer.agreement reference.json candidate.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DERIVED_FLOAT_KEYS = frozenset({"mean", "std", "median", "total"})
ABS_TOL = 1e-9
REL_TOL = 1e-9


# 判斷一個計算出來的小數是否在容許誤差 max(1e-9, 1e-9*|期望值|) 之內。
def within_tolerance(actual: float, expected: float) -> bool:
    """Return True when a derived value agrees with its reference value."""
    return abs(actual - expected) <= max(ABS_TOL, REL_TOL * abs(expected))


# 判斷值是不是數字（int 或 float），但排除 True/False。
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# 逐層比對兩份 JSON 輸出，列出每一個不一致的位置與原因。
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


# 3R 比對指令：一致就印出 AGREE（exit 0），否則列出差異（exit 1）。
def main(argv: list[str] | None = None) -> int:
    """Compare two JSON outputs: print AGREE (exit 0) or every mismatch (exit 1)."""
    parser = argparse.ArgumentParser(
        prog="python -m ai_privacy_analyzer.agreement",
        description="Compare a candidate output with a reference output.",
    )
    parser.add_argument("reference", type=Path, help="reference JSON output")
    parser.add_argument("candidate", type=Path, help="candidate JSON output")
    args = parser.parse_args(argv)

    try:
        reference = json.loads(args.reference.read_text(encoding="utf-8"))
        candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        sys.stderr.write(f"Cannot read outputs: {error}\n")
        return 2

    problems = find_mismatches(reference, candidate)
    if problems:
        sys.stdout.write("".join(f"{line}\n" for line in problems))
        sys.stdout.write(f"DISAGREE: {len(problems)} mismatch(es)\n")
        return 1
    sys.stdout.write("AGREE\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
