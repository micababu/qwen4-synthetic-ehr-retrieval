"""Score outputs with the archived scorer. Keep exploratory replays separate."""

import csv
import json
import math
import re
import statistics
from collections import Counter

from benchmark.tools.score_predictions import score_one
from prepare import ARMS, WORDS, require
from workflow import TASKS, run_query


def write_csv(out, name, rows):
    with (out / (name + ".csv")).open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def evaluate_journal(i, d, questions, gold):
    job = d["job"]
    t = questions[job["task_id"]]
    g = gold[job["task_id"]]
    pid = job["patient"]
    family = job["family"]
    arm = job["workflow"]
    require((pid, family) == (t["patient_id"], t["task_type"]), "Unexpected task")
    result = d.get("result", {})
    valid = result.get("ok", False) and "error" not in d
    rows = result.get("rows", []) if valid else []
    body = {"task_id": t["task_id"], "rows": rows}
    s = score_one(t, g, [body] if valid else [])
    exact = s["correct"]
    outcome = d.get("error", s["status"])
    if outcome == "invalid_schema" and s["record_set_correct"]:
        outcome = "schema_with_right_ids"
    # Exploratory decomposition only. No repair is included in accuracy.
    keep = set(t["required_columns"])
    reduced = [{k: v for k, v in row.items() if k in keep} for row in rows]
    projected = (
        valid
        and score_one(t, g, [{"task_id": t["task_id"], "rows": reduced}])["correct"]
    )
    response = d.get("response", {})
    usage = response.get("usage", {})
    choice = response.get("choices", [{}])[0]
    route_ok = None if arm == "qwen_sql" else d.get("plan") == family
    require(
        all(row.get("patient_id", pid) == pid for row in rows), "Unexpected patient ID"
    )
    return {
        "attempt": i,
        "patient": pid,
        "family": family,
        "task_id": t["task_id"],
        "wording": job["wording"],
        "workflow": arm,
        "correct": exact,
        "stage": outcome,
        "executed": valid,
        "schema": s["schema_valid"],
        "exact_ids": s["record_set_correct"],
        "projected_correct": projected,
        "route_correct": route_ok,
        "true_empty": not g["rows"],
        "returned_empty": valid and not rows,
        "false_empty": valid and not rows and bool(g["rows"]),
        "wrong_empty_schema": valid
        and not rows
        and set(result.get("columns", [])) != keep,
        "seconds": d.get("seconds", 0),
        "tokens": usage.get("completion_tokens", 0),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "at_cap": choice.get("finish_reason") == "length",
        "reasoning": bool(choice.get("message", {}).get("reasoning_content")),
        "expected_count": len(g["rows"]),
        "returned_count": len(rows) if valid else None,
        "expected_ids": " ".join(sorted(r["row_id"] for r in g["rows"])),
        "returned_ids": " ".join(sorted(str(r.get("row_id", "?")) for r in rows)),
    }


def pairs(data, q):
    index = {(r["task_id"], r["wording"], r["workflow"]): r for r in data}
    require(len(index) == len(data) == 6 * len(q), "Incomplete results")
    paired = []
    for t in q:
        x = {
            "patient": t["patient_id"],
            "family": t["task_type"],
            "task_id": t["task_id"],
        }
        for arm in ARMS:
            a, b = [index[t["task_id"], w, arm] for w in WORDS]
            x[arm] = (
                ("both" if b["correct"] else "original")
                if a["correct"]
                else ("paraphrase" if b["correct"] else "neither")
            )
        paired.append(x)
    return paired


def comparisons(paired, patients):
    out = []
    for left, right in [(ARMS[1], ARMS[0]), (ARMS[2], ARMS[1])]:

        def delta(rows, left=left, right=right):
            return (
                sum((r[left] == "both") - (r[right] == "both") for r in rows)
                / len(rows)
                * 100
            )

        loo = [delta([r for r in paired if r["patient"] != p]) for p in patients]
        out.append(
            {
                "left": left,
                "right": right,
                "both": sum(r[left] == r[right] == "both" for r in paired),
                "left_only": sum(
                    r[left] == "both" and r[right] != "both" for r in paired
                ),
                "right_only": sum(
                    r[left] != "both" and r[right] == "both" for r in paired
                ),
                "neither": sum(
                    r[left] != "both" and r[right] != "both" for r in paired
                ),
                "delta_pp": delta(paired),
                "loo_min_pp": min(loo),
                "loo_max_pp": max(loo),
            }
        )
    return out


def compute(rows, pairs, scope):
    n = len(pairs)
    pp = {r["patient"] for r in pairs}
    assert len(pp) * 8 == n
    result = []
    for arm in ARMS:
        a = [r for r in rows if r["workflow"] == arm]
        counts = Counter(r[arm] for r in pairs)
        passed = Counter(r["patient"] for r in pairs if r[arm] == "both")
        times = sorted(float(r["seconds"]) for r in a)

        def count(k, subset=a):
            return sum(bool(r[k]) for r in subset)

        assert (
            count("correct")
            == counts["both"] * 2 + counts["original"] + counts["paraphrase"]
        )
        result.append(
            {
                "cohort": scope,
                "workflow": arm,
                "patients": len(pp),
                "pairs": n,
                "both": counts["both"],
                "pair_percent": 100 * counts["both"] / n,
                "perfect_charts": sum(passed[p] == 8 for p in pp),
                "original": counts["both"] + counts["original"],
                "paraphrase": counts["both"] + counts["paraphrase"],
                "original_only": counts["original"],
                "paraphrase_only": counts["paraphrase"],
                "neither": counts["neither"],
                "attempts": len(a),
                "executed": count("executed"),
                "schema": count("schema"),
                "correct_ids": count("exact_ids"),
                "correct": count("correct"),
                "route_correct": None if arm == "qwen_sql" else count("route_correct"),
                "true_empty": count("true_empty"),
                "empty_correct": sum(r["true_empty"] and r["correct"] for r in a),
                "false_empty": count("false_empty"),
                "empty_column_flags": count("wrong_empty_schema"),
                "caps": count("at_cap"),
                "tokens": sum(int(r["tokens"]) for r in a),
                "seconds": sum(times),
                "median_s": statistics.median(times),
                "p95_s": times[math.ceil(0.95 * len(times)) - 1],
            }
        )
    return result


def diagnose(data, j, questions, gold, charts):
    output = []
    for r in data:
        if r["workflow"] != "qwen_sql":
            continue
        d = j[r["attempt"]]
        t = questions[r["task_id"]]
        g = gold[r["task_id"]]
        stmt = d.get("plan") or ""
        fenced = re.fullmatch(
            r"```(?:sqlite|sql)?\s*((?:WITH|SELECT)\b.+?)\s*```",
            stmt,
            re.IGNORECASE | re.DOTALL,
        )
        res = d.get("result", {})
        if fenced:
            params = {
                "patient_id": r["patient"],
                "as_of": t["as_of"],
                "days90": "2026-07-02T12:00:00Z",
                "days180": "2026-04-03T12:00:00Z",
                "days365": "2025-09-30T12:00:00Z",
            }
            res = run_query(fenced[1], params, charts / (r["patient"] + ".sqlite"))
        ok = res.get("ok", False)

        def grade(rows, t=t, g=g, ok=ok):
            return score_one(
                t, g, [{"task_id": t["task_id"], "rows": rows}] if ok else []
            )

        rows = res.get("rows", [])
        exact = grade(rows)
        projection = grade(
            [
                {k: v for k, v in row.items() if k in t["required_columns"]}
                for row in rows
            ]
        )
        if not fenced:
            assert (
                exact["correct"] == r["correct"]
                and projection["correct"] == r["projected_correct"]
            )
        require(
            all(row.get("patient_id", r["patient"]) == r["patient"] for row in rows),
            "Unexpected patient ID",
        )
        output.append(
            {
                "attempt": r["attempt"],
                "task_id": r["task_id"],
                "wording": r["wording"],
                "family": r["family"],
                "primary": r["correct"],
                "fenced": bool(fenced),
                "after_unwrap": exact["correct"],
                "after_projection": r["projected_correct"],
                "after_both": projection["correct"],
                "columns_match": ok
                and set(res["columns"]) == set(t["required_columns"]),
                "strictly_typed": projection["correct"]
                and (bool(rows) or set(t["required_columns"]) <= set(res["columns"])),
                "underlying_error": res.get("error", ""),
            }
        )
    return output


def breakdown(paired, field, labels):
    for value in labels:
        subset = [r for r in paired if r[field] == value]
        yield {
            field: value,
            "pairs": len(subset),
            **{a: sum(r[a] == "both" for r in subset) for a in ARMS},
        }


def summarise(records, questions, gold, charts, out):
    tables = {
        k: []
        for k in (
            "attempts",
            "pairs",
            "patients",
            "families",
            "contrasts",
            "summary",
            "sql_diagnostics",
            "abstentions",
        )
    }
    checks = {}
    for group in ("test", "dev", "all"):
        if group != "all":
            journals = {
                d["job"]["attempt"]: d for d in records if d["job"]["cohort"] == group
            }
            rows = [
                evaluate_journal(i, d, questions, gold) for i, d in journals.items()
            ]
            task_ids = {r["task_id"] for r in rows}
            paired = pairs(rows, [q for k, q in questions.items() if k in task_ids])
            patients = sorted({r["patient"] for r in paired})
            for name, values in [
                ("attempts", rows),
                ("pairs", paired),
                ("patients", breakdown(paired, "patient", patients)),
                ("contrasts", comparisons(paired, patients)),
                ("sql_diagnostics", diagnose(rows, journals, questions, gold, charts)),
            ]:
                tables[name].extend(dict(cohort=group, **v) for v in values)
            lookup = {
                (r["task_id"], r["wording"]): r
                for r in rows
                if r["workflow"] == "qwen_function"
            }
            for r in rows:
                if r["workflow"] == "rules" and r["stage"] == "ValueError: abstain":
                    other = lookup[r["task_id"], r["wording"]]
                    tables["abstentions"].append(
                        {
                            "cohort": group,
                            "patient": r["patient"],
                            "family": r["family"],
                            "wording": r["wording"],
                            "request": journals[r["attempt"]]["job"]["question"].split(
                                " Apply the catalog"
                            )[0],
                            "chosen": journals[other["attempt"]].get("plan"),
                            "function_correct": other["correct"],
                        }
                    )
        else:
            rows, paired = tables["attempts"], tables["pairs"]
        tables["families"].extend(
            dict(cohort=group, **v) for v in breakdown(paired, "family", TASKS)
        )
        scores = compute(rows, paired, group)
        tables["summary"].extend(scores)
        fallback = [a for a in tables["abstentions"] if group in ("all", a["cohort"])]
        checks[group] = {
            "fallback_calls": len(fallback),
            "fallback_right": scores[0]["correct"]
            + sum(a["function_correct"] for a in fallback),
            "format_replay": sum(
                d["after_both"]
                for d in tables["sql_diagnostics"]
                if group in ("all", d["cohort"])
            ),
            "wins": sum(
                p["qwen_function"] == "both" and p["rules"] != "both" for p in paired
            ),
            "losses": sum(
                p["rules"] == "both" and p["qwen_function"] != "both" for p in paired
            ),
        }
    tables["patients"].sort(key=lambda row: row["patient"])
    for name, rows in tables.items():
        write_csv(out, name, rows)
    (out / "simulations.json").write_text(json.dumps(checks, indent=2) + "\n")
    for s in scores:
        print(
            f"{s['workflow']:16} {s['both']:3}/{s['pairs']} questions ({s['pair_percent']:.1f}%)   "
            f"{s['correct']:3}/{s['attempts']} individual requests"
        )
