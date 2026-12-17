"""Rebuild the original schedules and isolated chart databases."""

import hashlib
import json
import random
import sqlite3
from contextlib import closing

from benchmark.tools.score_predictions import score_one
from workflow import ROOT, SOURCE, TASKS, payload, retrieve, run_query

ARMS = ("rules", "qwen_function", "qwen_sql")
WORDS = ("original", "paraphrase")
TABLES = (
    "patients",
    "encounters",
    "observations",
    "medications",
    "conditions",
    "allergies",
    "blood_pressure",
    "notes",
)
SUFFIX = " Apply the catalog definition, including its time window where applicable, eligibility, version and tie rules. Return all required fields unchanged. Return no rows if none qualify."
# SHA-256 of the original schedules and canonical request bodies, in send order.
LOCKS = {
    "dev": (
        "2b2ffe105753f3809199cf77a4354a76e435b83f21d8a8bda2471d869e75a414",
        "1188b8aa6bec9652aff979b143991ba10f43fda4907301a74f4a679da97c51b5",
    ),
    "test": (
        "52276b873d3834d4c631bbe7e865fc776b77e4bc32447d7e0aed8f530c79708d",
        "5082d8d11d9c8f534cf84f31a815546bfd9dc41c4f8b0f9d3aebe33367755056",
    ),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_inputs():
    for line in (ROOT / "inputs.sha256").read_text().splitlines():
        expected, name = line.split("  ", 1)
        require(
            hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected,
            f"Input checksum mismatch for {name}",
        )


def tasks_for(group, kind):
    path = SOURCE / "evaluation" / f"{kind}_{group}.jsonl"
    records = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    result = {r["task_id"]: r for r in records}
    require(
        len(records) == len(result) == {"dev": 80, "test": 240}[group],
        f"Incorrect task count in {path.name}",
    )
    return result


def make_schedule(group, tasks):
    phrases = {}
    for line in (ROOT / "wording.txt").read_text(encoding="utf-8").splitlines():
        if line in TASKS:
            family = line
            phrases[family] = []
        else:
            phrases[family].append(line)
    patients = sorted({t["patient_id"] for t in tasks.values()})
    by_case = {(t["patient_id"], t["task_type"]): t for t in tasks.values()}
    jobs = []
    for i, patient in enumerate(patients):
        for family in sorted(TASKS):
            task = by_case[patient, family]
            for word in WORDS:
                question = (
                    task["question"]
                    if word == "original"
                    else phrases[family][i % 10] + SUFFIX
                )
                for arm in ARMS:
                    jobs.append(
                        {
                            "slot": f"{patient}/{family}",
                            "patient": patient,
                            "family": family,
                            "wording": word,
                            "workflow": arm,
                            "task_id": task["task_id"],
                            "at": task["as_of"],
                            "question": question,
                        }
                    )
    random.Random(20261217).shuffle(jobs)
    schedule = hashlib.sha256(json.dumps(jobs, ensure_ascii=False, indent=1).encode())
    requests = hashlib.sha256()
    for j in jobs:
        if j["workflow"] != "rules":
            request = payload(j["workflow"], j["question"], j["patient"], j["at"])
            requests.update(json.dumps(request, sort_keys=True).encode() + b"\n")
    require(
        (schedule.hexdigest(), requests.hexdigest()) == LOCKS[group],
        f"Schedule or model request differs from the original {group} run",
    )
    return jobs


def isolate(directory, patients):
    schema = (SOURCE / "model_context/schema.sql").read_text(encoding="utf-8")
    uri = (SOURCE / "data/patients.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as src:
        actual = set(src.execute("SELECT patient_id,synthetic FROM patients"))
        require(
            len(patients) == 40 and actual == {(pid, 1) for pid in patients},
            "Unexpected patient set",
        )
        for pid in sorted(patients):
            path = directory / (pid + ".sqlite")
            with closing(sqlite3.connect(path)) as dst:
                dst.executescript(schema)
                for table in TABLES:
                    data = src.execute(
                        "SELECT * FROM " + table + " WHERE patient_id=?", (pid,)
                    ).fetchall()
                    if data:
                        markers = ",".join("?" * len(data[0]))
                        dst.executemany(f"INSERT INTO {table} VALUES ({markers})", data)
                    require(
                        sorted(dst.execute("SELECT * FROM " + table)) == sorted(data),
                        f"Copy mismatch in {pid}",
                    )
                dst.commit()
            require(
                run_query("SELECT patient_id FROM patients", {}, path)["rows"]
                == [{"patient_id": pid}],
                pid,
            )
            require(
                not run_query("DELETE FROM patients", {}, path)["ok"],
                "Write guard failed",
            )
            require(
                not run_query("ATTACH DATABASE ':memory:' AS other", {}, path)["ok"],
                "Attach guard failed",
            )


def prepare(directory):
    verify_inputs()
    jobs = []
    tasks = {}
    gold = {}
    patients = set()
    for group in LOCKS:
        q = tasks_for(group, "questions")
        g = tasks_for(group, "gold")
        ids = {t["patient_id"] for t in q.values()}
        require(
            q.keys() == g.keys() and not (tasks.keys() & q.keys() or patients & ids),
            group,
        )
        patients.update(ids)
        tasks.update(q)
        gold.update(g)
        for i, j in enumerate(make_schedule(group, q), 1):
            jobs.append(dict(cohort=group, attempt=i, **j))
    isolate(directory, patients)
    for key, t in tasks.items():
        g = gold[key]
        require(all(t[k] == g[k] for k in ("patient_id", "as_of", "task_type")), key)
        path = directory / (t["patient_id"] + ".sqlite")
        for answer in (
            retrieve(t["task_type"], t["patient_id"], t["as_of"], path),
            run_query(g["gold_sql"], g["gold_sql_parameters"], path),
        ):
            require(
                answer["ok"]
                and score_one(t, g, [{"task_id": key, "rows": answer["rows"]}])[
                    "correct"
                ],
                "Reference check failed for " + key,
            )
    return jobs, tasks, gold
