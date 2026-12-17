"""Recompute published outcomes without executing model SQL. Python 3.9+."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARMS = ("rules", "qwen_function", "qwen_sql")
WORDS = ("original", "paraphrase")


def read(name):
    with (ROOT / "results" / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def require(condition, label):
    if not condition:
        raise ValueError(f"Mismatch in {label}")


def exact(rows, gold):
    # The archived numerical tolerance and exact comparison agreed on these runs.
    if rows is None or any("row_id" not in row for row in rows):
        return False
    by_id = {row["row_id"]: row for row in rows}
    return len(by_id) == len(rows) == len(gold) and all(
        by_id.get(row["row_id"]) == row for row in gold
    )


def main():
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    db, _ = json.JSONDecoder().raw_decode(html.split("const db=", 1)[1])
    items = {x["task"]: x for x in db["items"]}
    attempts = read("attempts.csv")
    pairs = read("pairs.csv")
    require(len(items) == len(pairs) == len({p["task_id"] for p in pairs}) == 320, "tasks")
    require(len(attempts) == len({(a["cohort"], a["attempt"]) for a in attempts}) == 1920, "attempts")
    require(db["checks"] == json.loads((ROOT / "results/checks.json").read_text()), "checks")
    observed = {}
    for a in attempts:
        task, word, arm = a["task_id"], a["wording"], a["workflow"]
        item = items[task]
        require(item["patient"] == a["patient"] and item["cohort"] == a["cohort"], task)
        run = item["runs"][word + arm]
        hit = exact(run["rows"], item["gold"])
        require(str(hit) == a["correct"] and run["status"] == a["stage"], (task, word, arm))
        observed[task, word, arm] = hit
    require(len(observed) == 1920, "unique workflow requests")
    for p in pairs:
        task = p["task_id"]
        item = items[task]
        require((item["cohort"], item["patient"]) == (p["cohort"], p["patient"]), task)
        for i, arm in enumerate(ARMS):
            a, b = [observed[task, w, arm] for w in WORDS]
            status = ("both" if b else "original") if a else ("paraphrase" if b else "neither")
            require(status == item["statuses"][i] == p[arm], (task, arm))
    for file, field in [("patients.csv", "patient"), ("families.csv", "family")]:
        for row in read(file):
            subset = [p for p in pairs if p[field] == row[field] and row["cohort"] in ("all", p["cohort"])]
            require(len(subset) == int(row["pairs"]), row[field])
            for arm in ARMS:
                require(sum(p[arm] == "both" for p in subset) == int(row[arm]), (field, arm))
    summaries = read("summary.csv")
    require(len(summaries) == len(db["summary"]) == 9, "summary size")
    for s, embedded in zip(summaries, db["summary"]):
        cohort, arm = s["cohort"], s["workflow"]
        subset = [p for p in pairs if cohort in ("all", p["cohort"])]
        n = {"dev": 10, "test": 30, "all": 40}[cohort]
        require(len({p["patient"] for p in subset}) == n and len(subset) == n * 8, cohort)
        both = sum(p[arm] == "both" for p in subset)
        correct = sum(observed[p["task_id"], w, arm] for p in subset for w in WORDS)
        for key, value in dict(patients=n, pairs=n * 8, both=both, correct=correct, attempts=n * 16).items():
            require(int(s[key]) == embedded[key] == value, (cohort, arm, key))
        print(f"{cohort:4} {arm:14} {both:3}/{n*8} pairs, {correct:3}/{n*16} requests")
    print("Verified 40 charts, 320 paired tasks and 1,920 attempts.")


if __name__ == "__main__":
    main()
