"""Check exact JSON results without executing the candidate or printing its values."""

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def invalid_number(_):
    raise ValueError("JSON must contain only finite numbers")


def decode(data):
    return json.loads(
        data.decode("utf-8-sig"),
        object_pairs_hook=unique,
        parse_int=Decimal,
        parse_float=Decimal,
        parse_constant=invalid_number,
    )


def validate(plan):
    if not isinstance(plan, list) or not plan:
        raise ValueError("Expected a nonempty JSON array of cases")
    seen = set()
    for i, row in enumerate(plan, 1):
        if not isinstance(row, dict) or set(row) != {"id", "split", "expected", "evidence"}:
            raise ValueError(f"Case {i} needs exactly id, split, expected and evidence")
        for name in ("id", "evidence"):
            if not isinstance(row[name], str) or not row[name].strip():
                raise ValueError(f"Case {i} needs a nonempty {name}")
        if row["id"] in seen or row["split"] not in ("baseline", "holdout"):
            raise ValueError(f"Case {i} has a duplicate id or invalid split")
        seen.add(row["id"])
    if not any(row["split"] == "baseline" for row in plan):
        raise ValueError("Include at least one baseline case")


def matches(want, got):
    # JSON numbers have one type. Booleans must never compare equal to 0 or 1.
    if type(want) is not type(got):
        return False
    if isinstance(want, dict):
        return want.keys() == got.keys() and all(matches(v, got[k]) for k, v in want.items())
    if isinstance(want, list):
        return len(want) == len(got) and all(matches(a, b) for a, b in zip(want, got))
    return want == got


def compare(plan, actual):
    if not isinstance(actual, dict):
        raise ValueError("Actual results must be an object keyed by case id")
    report = {}
    for split in ("baseline", "holdout"):
        rows = [r for r in plan if r["split"] == split]
        missing = [r["id"] for r in rows if r["id"] not in actual]
        failed = [r["id"] for r in rows if r["id"] in actual and not matches(r["expected"], actual[r["id"]])]
        report[split] = dict(
            status=("fail" if missing or failed else "pass") if rows else "untested",
            total=len(rows),
            passed=len(rows) - len(missing) - len(failed),
            missing=missing,
            mismatched=failed,
        )
    report["unexpected"] = sorted(set(actual) - {r["id"] for r in plan})
    report["all_supplied_match"] = not report["unexpected"] and all(
        report[k]["status"] != "fail" for k in ("baseline", "holdout")
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("actual", type=Path, nargs="?")
    parser.add_argument("--inputs", type=Path, help="Also bind a JSON object of input fixtures keyed by case id")
    parser.add_argument("--sha256", help="Reject a change to the frozen plan or input fixtures")
    parser.add_argument("--require-holdout", action="store_true")
    args = parser.parse_args()
    try:
        data = args.cases.read_bytes()
        digest = sha256(data).hexdigest()
        raw_inputs = None
        if args.inputs is not None:
            raw_inputs = args.inputs.read_bytes()
            digest = sha256(b"rea-case-v1\0" + sha256(data).digest() + sha256(raw_inputs).digest()).hexdigest()
        if args.sha256 is not None and digest != args.sha256.lower():
            raise ValueError("SHA-256 changed. Check the plan and original inputs.")
        plan = decode(data)
        validate(plan)
        if raw_inputs is not None:
            inputs = decode(raw_inputs)
            if not isinstance(inputs, dict) or set(inputs) != {row["id"] for row in plan}:
                raise ValueError("The input IDs must match the plan exactly")
        if args.require_holdout and not any(r["split"] == "holdout" for r in plan):
            raise ValueError("No holdout cases supplied")
        if args.actual is None:
            print(digest)
            return 0
        got = decode(args.actual.read_bytes())
        report = compare(plan, got)
        report["plan_sha256"] = sha256(data).hexdigest()
        if raw_inputs is not None:
            report["inputs_sha256"] = sha256(raw_inputs).hexdigest()
            report["combined_sha256"] = digest
        print(json.dumps(report, indent=2))
        return 0 if report["all_supplied_match"] else 1
    except (OSError, ValueError, ArithmeticError, RecursionError) as error:
        print(f"Comparison not run. {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
