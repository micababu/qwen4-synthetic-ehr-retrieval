# Reading the results

The cohort field is `dev` for the first 10 charts, `test` for the 30 held-out charts and `all` for descriptive totals across the 40. An attempt number is unique only within a cohort. Join attempts by `cohort` and `attempt`, or by `task_id`, `wording` and `workflow`.

| File | Unit and interpretation |
|---|---|
| [Summary](summary.csv) | One row per workflow and cohort. Times are seconds. The `both` count divided by `pairs` gives the main score. `correct` divided by `attempts` scores the two wordings separately. |
| [Patients](patients.csv) | One row per synthetic patient. Scores are out of eight pairs. |
| [Families](families.csv) | One row per question family and cohort. Scores count pairs where both requests passed. |
| [Pairs](pairs.csv) | One row per patient and task. Values are `both`, `original`, `paraphrase` or `neither`, indicating which versions passed. |
| [Attempts](attempts.csv) | One row per planned evaluation. Includes the outcome, expected and returned row IDs, latency and token counts. A blank returned count means no successful execution. |
| [Paired comparisons](contrasts.csv) | Wins and losses for two workflows on the same pairs. The last two columns give the minimum and maximum change in percentage points when omitting one chart at a time. |
| [Abstentions](abstentions.csv) | Requests that the dictionary could not route and the corresponding saved model choices. |
| [SQL diagnostics](sql_diagnostics.csv) | Original and exploratory scores after removing a code fence, dropping extra columns or doing both. |
| [Checks](checks.json) | Total run times, tool replays, ID checks and exploratory replay counts. |

A successful execution can still contain the wrong records. The `exact_ids` flag ignores field values and extra columns. An attempt with the right IDs but an invalid set of fields can fail the final score. Empty reference answers, false empty results, execution failures and abstentions are recorded separately. The `route_correct` field applies only to the two function workflows.

[Methods](../METHODS.md) · [Study overview](../README.md)
