#!/usr/bin/env python3
"""Score structured retrieval answers against the held-out answer key.

Every planned task remains in the denominator. This scores structured record
retrieval, not free-text summaries, diagnostic accuracy or clinical safety.

Prediction JSONL lines may be direct {"task_id": "...", "rows": [...]} objects
or runner envelopes {"task_id": "...", "raw_response": "<model JSON>"}.
A raw response must be one JSON object with exactly task_id and rows; Markdown
fences, extra prose, extra answer keys and duplicate JSON keys are rejected.
Do not expose this script, the answer key or reference SQL to the tested model.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path


class DuplicateJSONKey(ValueError):
    pass


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateJSONKey(f"Duplicate JSON key: {key}")
        obj[key] = value
    return obj


def parse_json(text: str):
    return json.loads(text, object_pairs_hook=unique_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"Invalid JSON constant: {value}")))


def read_jsonl(path: Path, strict: bool = True) -> tuple[list[dict], list[dict]]:
    records, failures = [], []
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                value = parse_json(line)
                if not isinstance(value, dict):
                    raise ValueError("JSONL record is not an object")
                records.append(value)
            except (ValueError, TypeError) as exc:
                if strict:
                    raise ValueError(f"{path}:{number}: {exc}") from exc
                failures.append({"line": number, "error": str(exc)})
    return records, failures


def is_number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def equal_field(key: str, actual, expected) -> bool:
    if is_number(expected):
        if not is_number(actual):
            return False
        if key in ("value_num", "dose_value"):
            return abs(actual - expected) <= 1e-6
        return actual == expected
    # JSON booleans must not masquerade as 0 or 1; strings and null are exact.
    return type(actual) is type(expected) and actual == expected


def validate_answer(body, task: dict) -> tuple[bool, list[str]]:
    errors = []
    if not isinstance(body, dict):
        return False, ["Answer must be a JSON object"]
    if set(body) != {"task_id", "rows"}:
        errors.append("Answer keys must be exactly task_id and rows")
    if body.get("task_id") != task["task_id"]:
        errors.append("Answer task_id differs from the planned task")
    rows = body.get("rows")
    if not isinstance(rows, list):
        return False, errors + ["rows must be a list"]
    required = set(task["required_columns"])
    row_ids = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"rows[{index}] is not an object")
            continue
        if set(row) != required:
            errors.append(f"rows[{index}] keys differ from required_columns")
        if not isinstance(row.get("row_id"), str):
            errors.append(f"rows[{index}].row_id must be a string")
        else:
            row_ids.append(row["row_id"])
        for name in ("value_num", "dose_value", "systolic", "diastolic"):
            if name in required and name in row and not is_number(row[name]):
                errors.append(f"rows[{index}].{name} must be a finite JSON number")
    if len(set(row_ids)) != len(row_ids):
        errors.append("Duplicate row_id in answer")
    return not errors, errors


def inspect_record_ids(body, expected_rows: list[dict]) -> bool:
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        return False
    rows = body["rows"]
    if any(not isinstance(row, dict) or not isinstance(row.get("row_id"), str) for row in rows):
        return False
    actual = [row["row_id"] for row in rows]
    expected = [row["row_id"] for row in expected_rows]
    return len(actual) == len(set(actual)) and set(actual) == set(expected)


def fields_match(body: dict, expected_rows: list[dict]) -> tuple[bool, list[dict]]:
    expected = {r["row_id"]: r for r in expected_rows}
    differences = []
    for actual in body["rows"]:
        reference = expected[actual["row_id"]]
        for key, expected_value in reference.items():
            if not equal_field(key, actual[key], expected_value):
                differences.append({"row_id": actual["row_id"], "field": key,
                                    "expected": expected_value, "actual": actual[key]})
    return not differences, differences


def score_one(task: dict, gold: dict, predictions: list[dict]) -> dict:
    result = {"task_id": task["task_id"], "patient_id": task["patient_id"], "task_type": task["task_type"],
              "expected_empty": len(gold["rows"]) == 0, "attempt_records": len(predictions),
              "json_parse_valid": False, "schema_valid": False, "record_set_correct": False,
              "correct": False, "status": None, "errors": []}
    if not predictions:
        result["status"] = "missing_output"
        return result
    if len(predictions) != 1:
        result["status"] = "duplicate_task_outputs"
        result["errors"] = ["Submit exactly one final answer per task; do not silently select a favourable retry"]
        return result
    record = predictions[0]
    if record.get("error") is not None or record.get("status") in ("error", "timeout", "failed"):
        result["status"] = "runner_error"
        result["errors"] = [str(record.get("error", record.get("status")))]
        return result
    if "raw_response" in record:
        try:
            if not isinstance(record["raw_response"], str):
                raise ValueError("raw_response must be text")
            body = parse_json(record["raw_response"])
        except (ValueError, TypeError) as exc:
            result["status"] = "invalid_json"
            result["errors"] = [str(exc)]
            return result
    else:
        body = record
    result["json_parse_valid"] = True
    if not isinstance(body, dict) or body.get("task_id") != task["task_id"]:
        result["status"] = "invalid_schema"
        result["errors"] = ["Answer is not an object with the correct task_id"]
        return result
    valid, errors = validate_answer(body, task)
    result["schema_valid"] = valid
    result["record_set_correct"] = inspect_record_ids(body, gold["rows"])
    if not valid:
        result["status"] = "invalid_schema"
        result["errors"] = errors
        return result
    if not result["record_set_correct"]:
        result["status"] = "wrong_record_set"
        result["actual_row_ids"] = [r["row_id"] for r in body["rows"]]
        result["expected_row_ids"] = [r["row_id"] for r in gold["rows"]]
        return result
    matching, differences = fields_match(body, gold["rows"])
    result["correct"] = matching
    result["status"] = "correct" if matching else "wrong_fields"
    if differences:
        result["field_differences"] = differences
    return result


def summary(rows: list[dict]) -> dict:
    n = len(rows)
    def metric(name):
        count = sum(bool(r[name]) for r in rows)
        return {"count": count, "denominator": n, "proportion": count/n if n else None}
    return {"planned_tasks": n, "outputs_present": sum(r["attempt_records"] > 0 for r in rows),
            "json_parse_valid": metric("json_parse_valid"), "schema_valid": metric("schema_valid"),
            "correct_record_set": metric("record_set_correct"), "correct_complete_answer": metric("correct"),
            "outcome_counts": dict(sorted(Counter(r["status"] for r in rows).items()))}


def score_records(tasks: list[dict], gold: list[dict], predictions: list[dict], malformed_lines=None) -> dict:
    task_lookup = {r["task_id"]: r for r in tasks}
    gold_lookup = {r["task_id"]: r for r in gold}
    if len(task_lookup) != len(tasks):
        raise ValueError("Duplicate task IDs in questions")
    if len(gold_lookup) != len(gold) or set(task_lookup) != set(gold_lookup):
        raise ValueError("Gold task IDs must match the questions exactly, with no duplicates")
    grouped = defaultdict(list)
    unknown = []
    oracle_examples = 0
    for record in predictions:
        ident = record.get("task_id")
        if record.get("provenance") == "ORACLE_EXAMPLE_NOT_MODEL_OUTPUT":
            oracle_examples += 1
        if not isinstance(ident, str) or ident not in task_lookup:
            unknown.append(ident)
        else:
            grouped[ident].append(record)
    results = [score_one(task, gold_lookup[task["task_id"]], grouped[task["task_id"]]) for task in tasks]
    report = {"scoring_version": "synthetic-ehr-v1", "scope": "Structured retrieval correctness; no free-text or clinical-validity scoring",
              "denominator_policy": "All planned questions; missing, malformed, duplicate and failed outputs remain failures",
              "numeric_absolute_tolerance": 1e-6, "units_and_timestamps": "Exact stored values; no automatic conversion",
              "summary": summary(results), "prediction_records_received": len(predictions),
              "unknown_task_ids": unknown, "malformed_prediction_lines": malformed_lines or [],
              "oracle_example_records": oracle_examples,
              "warning": "Contains explicitly labelled oracle examples, not model results" if oracle_examples else None,
              "by_task_type": {kind: summary([r for r in results if r["task_type"] == kind]) for kind in sorted({r["task_type"] for r in results})},
              "by_patient": {pid: summary([r for r in results if r["patient_id"] == pid]) for pid in sorted({r["patient_id"] for r in results})},
              "by_expected_answer": {"empty": summary([r for r in results if r["expected_empty"]]),
                                     "nonempty": summary([r for r in results if not r["expected_empty"]])},
              "tasks": results}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    tasks, _ = read_jsonl(args.questions)
    gold, _ = read_jsonl(args.gold)
    predictions, malformed = read_jsonl(args.predictions, strict=False)
    report = score_records(tasks, gold, predictions, malformed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"summary": report["summary"], "unknown_task_ids": len(report["unknown_task_ids"]),
                      "malformed_prediction_lines": len(malformed), "warning": report["warning"]}, indent=2))


if __name__ == "__main__":
    main()
