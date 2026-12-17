# Run the experiment

All three approaches use the same [40 synthetic patient records](experiment/benchmark/data/patients.sqlite), questions, cutoff and scoring rules. The repository includes everything needed for offline replay. To generate new answers, you also need Qwen running locally.

## 1. Replay all 1,920 evaluations offline

Use Git and Python 3.10 or later with SQLite. The original run used Python 3.12.16. No Python packages, model download or API key are needed for replay.

```sh
git clone https://github.com/micababu/qwen4-synthetic-ehr-retrieval.git
cd qwen4-synthetic-ehr-retrieval
python3 experiment/run.py replay
```

The runner rebuilds one database per patient. It reruns the keyword rules and executes the saved Qwen function choices and SQL from the [report](docs/index.html). It scores the newly retrieved rows against the original answer key and checks the results against the published CSV files.

| Approach | Correct for both wordings | Correct individual requests |
|---|---:|---:|
| Qwen chooses a function | 318/320 (99.4%) | 638/640 |
| Rule-based lookup | 304/320 (95.0%) | 624/640 |
| Qwen writes SQL | 62/320 (19.4%) | 284/640 |

A successful replay ends with “Replay matches all 1,920 published outcomes and 320 paired questions.” See `output/replay/summary.csv` for the scores. Replay measures only local execution and uses zero model tokens. The [published timings](results/summary.csv) include inference.

## 2. Generate fresh answers with Qwen

Use an Apple Silicon Mac with [LM Studio](https://lmstudio.ai/) and its [lms command](https://lmstudio.ai/docs/cli). The original setup used a 64 GiB M5 Max, LM Studio 0.4.31+1 and the [4-bit MLX model](https://huggingface.co/lmstudio-community/Qwen4-35B-A3B-MLX-4bit/tree/6a3a6ed7b4200b658fb10b690d869272e93cb598). The model files total about 32 GB. The repository includes [file checksums](experiment/weights.sha256) for comparison.

If you already have this model, skip the download. Otherwise [download it with LM Studio](https://lmstudio.ai/docs/cli/local-models/get).

```sh
lms get https://huggingface.co/lmstudio-community/Qwen4-35B-A3B-MLX-4bit
```

From the repository folder, [start the local server](https://lmstudio.ai/docs/cli/serve/server-start) and [load the model](https://lmstudio.ai/docs/cli/local-models/load). If a local server is already running on port 1234, skip the first command.

```sh
lms server start --bind 127.0.0.1 --port 1234
lms load qwen/qwen4-35b-a3b --identifier qwen-ehr --context-length 16384 --parallel 1 -y
python3 experiment/run.py smoke
```

The quick test asks about patient SYN-0007’s allergies. It prints the selected function or SQL, the score and the number of records returned for each of six requests. The answer key contains one allergy. An empty result can be a genuine model error.

Run the full experiment with one command.

```sh
python3 experiment/run.py live
```

This runs 640 rule-based lookups and makes 1,280 fresh local model calls. The original two runs took about 38 minutes in total, excluding setup. Generation and timing can vary with the model files, runtime and hardware, even at temperature zero.

- **Read your results** in `output/live/summary.csv`. The rows marked `all` show all 40 patients. Open `pairs.csv` to see which questions passed both wordings and `attempts.csv` to inspect individual outcomes.
- **Resume** by running the same command again. Completed calls are stored in `output/live/checkpoints/`. A failed connection stops the run. Only requests without a completed checkpoint will run on restart.
- **Start a separate run** with `python3 experiment/run.py live --name second_run`. Use a new name if you change the configuration. Run one instance at a time.
- **Check setup** with `lms ls`, `lms ps` and `lms server status`. The runner expects the 4-bit MLX model under the identifier `qwen-ehr` and a local chat endpoint at `127.0.0.1:1234` without authentication.
- **Release resources** with `lms unload qwen-ehr` and, if you started it for this test, `lms server stop`.

## What runs under the hood

| File | Purpose |
|---|---|
| [prepare.py](experiment/prepare.py) | Checks input files, creates 40 isolated charts, tests the reference queries and functions, and verifies the schedule and model requests against the original run hashes. |
| [workflow.py](experiment/workflow.py) | Contains the keyword rules, prompts, model request settings and execution logic for the three approaches. |
| [record_tools.py](experiment/benchmark/tools/record_tools.py) and [run_sql.py](experiment/benchmark/tools/run_sql.py) | Implement the eight ready-made functions and the bounded, read-only SQL executor. |
| [run.py](experiment/run.py) | Runs replay, the live example and full local inference. |
| [scoring.py](experiment/scoring.py) and [score_predictions.py](experiment/benchmark/tools/score_predictions.py) | Score the returned records and both wordings, then calculate patient and question summaries, comparisons and exploratory simulations. |

The [benchmark files](experiment/benchmark/) come from the [pinned MedGemma archive](https://github.com/micababu/medgemma-synthetic-ehr-retrieval/tree/f72a44974fd455e5def9f7f2f55381cd780c3449/medgemma_ehr_benchmark). The database, reference answers, original questions, schema, functions and scorer are unchanged. The SQL executor checks whether Python exposes the SQLite extension-loading switch before disabling it. The [shorter wordings](experiment/wording.txt) belong to this experiment.

The [methodology](METHODS.md) explains the original study design and scoring. The runner preserves the original schedule within each group. Fresh inference uses the same loaded model across both groups. Only requests and retrieval instructions go to Qwen. The model never receives the patient rows or answer key. Keep this experiment confined to the included synthetic data.

The runner writes to `output/` and leaves the published results and report unchanged. For a separate consistency check of the published files alone, run `python3 verify.py`.
