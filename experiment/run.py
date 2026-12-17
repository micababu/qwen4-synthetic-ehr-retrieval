"""Reproduce the 40-chart benchmark with saved plans or fresh local inference."""

import argparse
import csv
import hashlib
import json
import platform
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from prepare import prepare, require
from scoring import evaluate_journal, summarise
from workflow import ROOT, evaluate, infer

REPO = ROOT.parent


def archive():
    # Keep only model plans. The answer key comes from the source benchmark.
    html = (REPO / "docs/index.html").read_text(encoding="utf-8")
    data, _ = json.JSONDecoder().raw_decode(html.split("const db=", 1)[1])
    return {
        (item["task"], word, arm): item["runs"][word + arm]["plan"]
        for item in data["items"]
        for arm in ("qwen_sql", "qwen_function")
        for word in ("original", "paraphrase")
    }


def local_model():
    try:
        models = json.loads(subprocess.check_output(["lms", "ps", "--json"]))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit("Cannot read LM Studio status. See REPRODUCE.md.") from error
    settings = {
        "identifier": "qwen-ehr",
        "modelKey": "qwen/qwen4-35b-a3b",
        "contextLength": 16384,
        "parallel": 1,
    }
    for model in models:
        if (
            all(model.get(k) == v for k, v in settings.items())
            and model.get("quantization", {}).get("bits") == 4
            and model.get("engine") == "mlx-llm"
        ):
            return {
                k: model.get(k)
                for k in (*settings, "engine", "selectedVariant", "quantization")
            }
    raise SystemExit(
        "Load the 4-bit MLX model as qwen-ehr with 16,384 context and parallel 1. See REPRODUCE.md."
    )


def run_one(job, charts, plans):
    def replay(request):
        plan = plans[job["task_id"], job["wording"], job["workflow"]]
        return {"choices": [{"finish_reason": "stop", "message": {"content": plan}}]}

    d = evaluate(
        job["workflow"],
        job["question"],
        job["patient"],
        job["at"],
        charts / (job["patient"] + ".sqlite"),
        generate=infer if plans is None else replay,
    )
    return dict(job=job, **d)


def example(jobs, charts, questions, gold):
    local_model()
    sample = [
        j
        for j in jobs
        if j["patient"] == "SYN-0007" and j["family"] == "active_allergies"
    ]
    require(len(sample) == 6, "Expected two wordings and three approaches")
    print("SYN-0007 • Active allergies • 1 expected record")
    for j in sample:
        d = run_one(j, charts, None)
        score = evaluate_journal(j["attempt"], d, questions, gold)
        print(
            j["workflow"],
            j["wording"],
            score["stage"],
            "rows returned",
            score["returned_count"],
        )
        print(d.get("plan") or "No plan returned")


def live_run(jobs, charts, out):
    model = local_model()
    # Use one atomic checkpoint per completed attempt. Resume the same run only.
    files = sorted(ROOT.glob("*.py")) + [ROOT / "inputs.sha256"]
    info = {
        "model": model,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    }
    manifest = out / "manifest.json"
    if manifest.exists():
        require(
            json.loads(manifest.read_text()) == info,
            "Configuration changed. Choose a new --name for a separate run.",
        )
    else:
        manifest.write_text(json.dumps(info, indent=2))
    checkpoints = out / "checkpoints"
    checkpoints.mkdir(exist_ok=True)
    records = []
    for i, job in enumerate(jobs, 1):
        path = checkpoints / f"{i:04}.json"
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            require(d["job"] == job, "Checkpoint does not match the schedule")
        else:
            d = run_one(job, charts, None)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        records.append(d)
        if i % 40 == 0:
            print(f"{i}/{len(jobs)} completed", flush=True)
    return records


def compare(out):
    # Replayed inference has no token usage. Timings are local execution only.
    skip = {
        "seconds",
        "tokens",
        "prompt_tokens",
        "median_s",
        "p95_s",
        "underlying_error",
    }
    for name in (
        "attempts",
        "pairs",
        "summary",
        "families",
        "patients",
        "contrasts",
        "abstentions",
        "sql_diagnostics",
    ):

        def read(root, name=name):
            with (root / (name + ".csv")).open(encoding="utf-8", newline="") as f:
                return [
                    {k: v for k, v in row.items() if k not in skip}
                    for row in csv.DictReader(f)
                ]

        actual, expected = read(out), read(REPO / "results")
        require(len(actual) == len(expected), f"Row count mismatch in {name}")
        for i, (a, b) in enumerate(zip(actual, expected), 1):
            require(
                a == b, f"{name} row {i} differs: {[k for k in a if a[k] != b.get(k)]}"
            )
    checks = json.loads((REPO / "results/checks.json").read_text())
    for group, values in json.loads((out / "simulations.json").read_text()).items():
        require(
            all(checks[group][k] == v for k, v in values.items()), "Simulation mismatch"
        )
    print("Replay matches all 1,920 published outcomes and 320 paired questions.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=("replay", "live", "smoke"),
        default="replay",
        nargs="?",
        help="offline replay (default), fresh local inference, or six live example requests",
    )
    parser.add_argument(
        "--name", default="live", help="separate live run directory under output/"
    )
    args = parser.parse_args()
    if (
        not args.name.isidentifier()
        or args.name == "replay"
        or (args.mode != "live" and args.name != "live")
    ):
        parser.error(
            "Use --name only for live runs. Choose a simple identifier other than replay."
        )
    out = REPO / "output" / ("replay" if args.mode == "replay" else args.name)
    with tempfile.TemporaryDirectory() as temp:
        charts = Path(temp)
        jobs, questions, gold = prepare(charts)
        print(
            "Verified 40 isolated charts, 320 references, 1,920 scheduled evaluations and 1,280 prompts.",
            flush=True,
        )
        if args.mode == "smoke":
            example(jobs, charts, questions, gold)
            return
        out.mkdir(parents=True, exist_ok=True)
        if args.mode == "replay":
            print(
                "Offline replay using saved model plans. No inference or inference timing."
            )
            plans = archive()
            records = [run_one(job, charts, plans) for job in jobs]
        else:
            records = live_run(jobs, charts, out)
        summarise(records, questions, gold, charts, out)
        print("Results written to", out)
        if args.mode == "replay":
            compare(out)


if __name__ == "__main__":
    main()
