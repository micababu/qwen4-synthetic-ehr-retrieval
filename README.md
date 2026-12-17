# 40 synthetic patients. 1,920 evaluations.

How often can a search find the right patient records when you ask the same question two ways?

[**Open the interactive report**](https://micababu.github.io/qwen4-synthetic-ehr-retrieval/) · [**Run the experiment**](REPRODUCE.md) · [Download the offline report](https://github.com/micababu/qwen4-synthetic-ehr-retrieval/raw/refs/heads/main/docs/index.html) · [Technical methodology](METHODS.md) · [Results and timings](results/summary.csv)

I ran Qwen4-35B-A3B locally on my Mac. All three approaches used the same patient records, questions and scoring rules.

## Three ways to search a patient chart

A **function** is a piece of code that does one job. For example, the allergy function finds a patient’s active, confirmed allergies. The first two approaches chose from the same eight ready-made functions.

| Approach | How it works | Both answers correct | Success rate |
|---|---|---:|---:|
| **Qwen chooses a function** | Qwen reads the question and picks a ready-made search. | 318/320 | **99.4%** |
| **Rule-based lookup** | Keywords such as “allergies” or “hypersensitivity” tell the software which function to run. | 304/320 | **95.0%** |
| **Qwen writes SQL** | Qwen writes its own search instructions in SQL, the language used to query the database. | 62/320 | **19.4%** |

**40 patients × 8 questions × 2 wordings × 3 approaches = 1,920 evaluations.** Each approach faced 320 questions. A question counted as correct only when both versions returned exactly the required records and fields.

## How a search missed an allergy

The chart contained an amoxicillin allergy. Both the rules and Qwen chose the allergy function and found the entry. When Qwen wrote its own query, it required the word “hypersensitivity” to appear in the substance or reaction field. The query ran successfully and returned nothing.

In the [report](https://micababu.github.io/qwen4-synthetic-ehr-retrieval/), choose **False empty result** and expand **Reference records**. Switch between the three approaches to compare their answers for the same patient and wording. You can also select any cell in the patient table to inspect both versions of a question.

## What the results tell us

Giving Qwen a choice of ready-made searches worked best here. Writing SQL required it to implement the rules for dates, record status and output fields itself. Some answers failed because of formatting. In seven cases, the query ran and returned an empty list even though matching records existed.

These combined results describe this set of synthetic charts and repeated question wordings. The experiment tested record retrieval. It did not assess clinical safety. The [technical methodology](METHODS.md) explains how the patients and questions were selected and which comparison was planned in advance.

## Run it yourself

The repository includes the [40 synthetic patients](experiment/benchmark/data/patients.sqlite), [code for all three approaches](experiment/workflow.py), prompts and scoring tools. Replay all 1,920 evaluations with Python 3.10 or later. No model download is needed for replay.

```sh
git clone https://github.com/micababu/qwen4-synthetic-ehr-retrieval.git
cd qwen4-synthetic-ehr-retrieval
python3 experiment/run.py replay
```

Replay reruns the rules and executes Qwen’s saved choices against the patient records. To generate new answers with Qwen, follow the [local model setup and run instructions](REPRODUCE.md#2-generate-fresh-answers-with-qwen).

## Inspect the evidence

[By patient](results/patients.csv) · [By question type](results/families.csv) · [All 320 questions](results/pairs.csv) · [All 1,920 evaluations](results/attempts.csv) · [Data guide](results/README.md)

Run `python3 verify.py` from the repository root to check the published results against the rows embedded in the report. No model or extra packages are needed.

This study follows my [MedGemma experiment](https://github.com/micababu/medgemma-synthetic-ehr-retrieval). The hardware and prompts differed between studies, so their scores cannot rank the two models.

Michał Babula · 17 December 2026
