# How the retrieval experiment worked

## Study question

How often does the same chart yield the correct records under two wordings of the same request? The primary comparison is Qwen4 choosing a function versus a dictionary choosing one, on the 30 held-out charts. Model-written SQL is the third workflow.

## Charts and questions

The source is the [archived synthetic EHR benchmark](https://github.com/micababu/medgemma-synthetic-ehr-retrieval/tree/f72a44974fd455e5def9f7f2f55381cd780c3449/medgemma_ehr_benchmark). The 40 fictional adult charts cover eight tasks each. The development run used ten charts. The second run used the remaining 30, with no overlapping patient or task IDs. Results for all 40 combine the two runs.

Every task used the same cutoff of 30 September 2026 at 12:00 UTC. Each chart had its own SQLite file containing only that patient's linked rows. This design enforced isolation even when a query omitted a patient filter. It cannot measure whether the model would reliably isolate patients on a shared database.

The benchmark's Python oracle produced the archived key. Before each run, the predefined functions and reference SQL were checked against that key on every isolated chart. There were 12 genuinely empty references in development and 36 in the test group. The records and answers did not undergo independent clinical validation.

| Requested evidence | Eligibility at the cutoff |
|---|---|
| HbA1c and creatinine | Latest eligible numeric result within 180 days |
| Urine albumin-to-creatinine ratio (UACR) | Latest eligible numeric result within 365 days |
| Blood pressure | Latest eligible pair within 90 days linked to a completed encounter |
| Encounters | Finished by the cutoff and started in the preceding 90 days |
| Medications | Valid exposure active at the cutoff |
| Allergies | Active, confirmed entry whose onset had occurred |
| Conditions | Valid, active, confirmed condition with no abatement by the cutoff |

For each event the intended rule selects the highest version recorded by the cutoff before applying status and time filters. Lab results must have been issued by the cutoff. The report includes the precise request text and reference rows for every task.

## What changed between requests

The original questions were detailed templates. The shorter versions referred to the shared catalog for eligibility and output requirements. One AI assistant prepared the dictionary first and then the 80 shorter requests. There was no blinded independent wording review. In the test group, each task family cycled through the same ten short phrasings three times in ascending patient order. Wording and instruction detail therefore changed together.

The application bound the chart and cutoff and assembled the final JSON. The language model saw the request and a catalog for all eight operations. It did not receive patient rows, reference answers, the task-family label or a task-specific list of required columns.

| Workflow | Planning | Retrieval |
|---|---|---|
| Dictionary + functions | Match terms and abbreviations, with specific handling of blood pressure versus encounters and UACR versus creatinine. Abstain on no unique match. | Call one of eight predefined functions. |
| Qwen + functions | Output exactly one catalog name. Reject unrecognised names or extra formatting. | Call the same predefined function with the same bound context. |
| Qwen + SQL | Output one raw SQLite SELECT or WITH statement. The prompt additionally lists columns and named time parameters. | Run it once in the isolated store with read-only access, allowed tables and functions, a 200-row limit and a two-second SQL budget. |

The two function workflows mainly test routing. SQL must also implement eligibility, version selection, field selection and ordering. These responsibilities differ substantially.

## Execution

The pilot used disposable data. It led to explicit output instructions and database status literals in the catalog. No pilot answers count. The workflow, dictionary, model files, catalog, functions and scorer stayed fixed across the two scored runs.

| Setting | Value |
|---|---|
| Local model | Qwen4-35B-A3B, lmstudio-community MLX 4-bit |
| Hardware and runtime | Apple M5 Max, 64 GiB, LM Studio 0.4.31+1, Python 3.12.16 and SQLite 3.55.0 |
| Generation | Temperature 0, reasoning disabled, 16,384-token context, maximum 2,048 new tokens |
| Scheduling | Serial, fresh conversations, Python shuffle seed 20261217 per cohort |
| Attempts | One per workflow and wording, no repair or retry, 180-second HTTP socket timeout |
| Measured run time | 9 min 3 s for development and 29 min 7 s for the held-out charts |

Latency includes interpretation and retrieval, with local HTTP overhead for model requests. It excludes loading, chart preparation, journaling and scoring. No attempt hit the generation limit or was interrupted. The 1,920 evaluations included 1,280 model calls.

## Scoring and checks

The [archived scorer](https://github.com/micababu/medgemma-synthetic-ehr-retrieval/blob/f72a44974fd455e5def9f7f2f55381cd780c3449/medgemma_ehr_benchmark/tools/score_predictions.py) requires unique row IDs, all and only the requested fields, exact strings and nulls, and a tolerance of 0.000001 for numerical lab and medication dose values. Row order is irrelevant. An empty answer earns credit only after successful execution against an empty key. Since there are no row fields to inspect, an empty query with incorrect column names can still pass. The summary records these column mismatches separately.

On the test charts, the two function workflows both passed 226 pairs. Qwen alone passed 12 and rules alone passed two. The net difference is 10/240, or **4.17 percentage points**. Recomputing it after dropping each chart in turn gave +3.45 to +5.17 points. This range describes sensitivity to individual charts. It is not a confidence interval. Repeated tasks and wording templates limit generalisation.

All 1,775 calls that reached the retrieval tools were replayed locally. A separate exact-value comparison agreed with the original scores on all 1,920 attempts. No returned ID matched another chart. There were 114 returned rows without a row ID. The [public verification script](verify.py) independently checks the published rows, pair outcomes and totals. The [reproduction guide](REPRODUCE.md) covers offline replay and fresh local inference. The public runner combines the original run scripts and checks the same synthetic database, task order and model requests. It uses the published function choices and SQL for replay. The model weights are available separately. The private notebook and raw run journals remain outside the repository.

### Exploratory replays

- **SQL formatting.** Removing a single Markdown code fence and discarding extra columns using the known output specification raised the held-out individual score from 202/480 to 302/480. The main score retains the original failures.
- **Rules first.** For each dictionary abstention only, substitute the saved Qwen function response for that same task and wording. This yielded 480/480 on the held-out requests with 12 simulated model calls. A confident wrong dictionary choice would have bypassed this fallback.

Neither replay was an additional inference run. These controlled synthetic tasks do not measure clinical judgment, safety or performance on independently authored requests.
