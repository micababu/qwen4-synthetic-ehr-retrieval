# Can Qwen4 retrieve the right patient record twice?

On **30 held-out synthetic charts**, Qwen4-35B-A3B chose a record function that returned the exact answer in both wordings for **238 of 240 tasks**. A dictionary choosing from the same functions passed 228. When Qwen wrote SQL, it passed 45.

[**Open the interactive report**](https://micababu.github.io/qwen4-synthetic-ehr-retrieval/) · [Download HTML](https://github.com/micababu/qwen4-synthetic-ehr-retrieval/raw/refs/heads/main/docs/index.html) · [Methods](METHODS.md) · [Results and timings](results/summary.csv)

Choose **All charts · 40**, select a workflow and click any cell to compare both requests, the selected function or generated SQL, the returned records and the reference answer. For offline use, save the HTML file and open it in a browser.

![Held-out results by question family. The dictionary passed 228 of 240 pairs, Qwen selecting functions passed 238, and Qwen generating SQL passed 45.](figures/held-out.svg)

## What counted as a pass?

Each of 40 fictional patients had eight tasks. Each task had a detailed request and a shorter version. A workflow earned one point only if **both** versions produced the required records, IDs, values, units and timestamps. All failures stayed in the denominator.

| Workflow | Development · 10 charts | Held-out · 30 charts | All 40 charts |
|---|---:|---:|---:|
| Dictionary + functions | 76/80 | 228/240 | 304/320 |
| Qwen + functions | 80/80 | **238/240** | **318/320** |
| Qwen + SQL | 17/80 | 45/240 | 62/320 |

The three workflows made **1,920 attempts**. The report keeps the ten development charts separate from the 30 held-out charts. The extension reused each of the 80 short phrasings three times, so it tests new charts with familiar language.

## Two cases worth opening

- **SYN-0032, medications and blood pressure.** Both failures in the Qwen function workflow came from this chart. One response put backticks around a valid name. The other also added an unknown prefix. The application rejected both before retrieval.
- **SYN-0007, allergies.** The generated SQL ran successfully and returned no rows. The reference contained one qualifying allergy entry.

The dictionary abstained on 12 of 480 held-out requests. Substituting the saved Qwen function responses for just those requests would have produced 480 correct answers with 12 model calls. This was a **retrospective simulation**. The dictionary made no confident wrong choices here, so the simulation cannot show how a fallback handles that failure.

## Inspect the evidence

[By patient](results/patients.csv) · [By task family](results/families.csv) · [All 320 pairs](results/pairs.csv) · [All 1,920 attempts](results/attempts.csv) · [Data guide](results/README.md)

Run `python3 verify.py` from the repository root to check the published results against the rows embedded in the report. No model or extra packages are needed.

This follow-up to the [MedGemma experiment](https://github.com/micababu/medgemma-synthetic-ehr-retrieval) compares three applications with different responsibilities. The studies used different hardware and prompts. These results do not establish clinical safety or a ranking of the two models.

Michał Babula · 17 December 2026
