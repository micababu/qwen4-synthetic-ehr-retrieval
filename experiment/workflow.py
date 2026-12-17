"""One application call. No access to reference labels or scoring."""

import http.client
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "benchmark"
from benchmark.tools.record_tools import TASKS, retrieve
from benchmark.tools.run_sql import run_query

TERMS = {
    "latest_hba1c": r"hba1c|a1c|hb a1c|glycat(?:ed|ion) h(?:ae|e)moglobin|glycosylated h(?:ae|e)moglobin",
    "latest_creatinine": r"creatinine|creat|scr|serum cr",
    "active_medications": r"medications?|meds?|prescriptions?|medicines?|drugs?|treatments?|pharmacotherapy",
    "completed_encounters": r"encounters?|appointments?|visits?|consultations?",
    "active_allergies": r"allerg(?:y|ies|ic|ens?)|hypersensitivities|hypersensitivity",
    "latest_blood_pressure": r"blood pressure|bp|systolic|diastolic|arterial pressure",
    "latest_uacr": r"uacr|acr|albumin (?:to )?creatinine|urinary albumin|urine albumin",
    "active_conditions": r"conditions?|diagnos(?:is|es)|problems?|diseases?|disorders?|illnesses?|dx",
}


def route(question):
    text = re.sub("[^a-z0-9]+", " ", question.lower())
    hits = {
        k: max(
            (len(m.group()) for m in re.finditer(r"\b(?:" + pat + r")\b", text)),
            default=0,
        )
        for k, pat in TERMS.items()
    }
    # A linked encounter in a BP question is supporting evidence.
    if hits["latest_blood_pressure"]:
        hits["completed_encounters"] = 0
    if hits["latest_uacr"]:
        hits["latest_creatinine"] = 0
    choices = [k for k, v in hits.items() if v and v == max(hits.values())]
    return choices[0] if len(choices) == 1 else None


CATALOG = """All timestamps use sortable UTC YYYY-MM-DDTHH:MM:SSZ. For each table first retain only recorded_at <= :as_of, then highest version for each event_id, then apply all clinical/status filters. Return raw values, no conversions. All windows include both endpoints. For latest choose effective_at DESC, then event_id ASC, one row. Base fields always row_id,event_id,patient_id. Add ONLY the extra fields specified below.
Lab rules: observations, status final/amended/corrected, issued_at <= cutoff, value_num non-null and absent_reason null. Window by effective_at. Extra fields test_code,value_num,comparator,unit,effective_at,issued_at.
latest_hba1c: latest numeric test_code='HBA1C', 180 days.
latest_creatinine: latest numeric test_code='CREATININE', 180 days.
latest_uacr: latest numeric test_code='UACR', 365 days.
active_medications: record_status='valid', start_at <= cutoff, end_at null or later than cutoff. Add medication_name,dose_value,dose_unit,route,frequency,start_at,end_at.
completed_encounters: status='finished', start_at in last 90 days, end_at <= cutoff. Add start_at,end_at,encounter_type,reason.
active_allergies: clinical_status='active', verification_status='confirmed', onset_at <= cutoff, end_at null or later. Add substance,reaction,onset_at,end_at.
active_conditions: record_status='valid', clinical_status='active', verification_status='confirmed', onset_at <= cutoff, abatement_at null or later. Add condition_code,condition_name,onset_at,abatement_at.
latest_blood_pressure: latest paired final/amended/corrected pressure in 90 days by effective_at, linked by encounter_event_id to encounter event_id with status='finished' with end_at <= cutoff. Add encounter_event_id,systolic,diastolic,unit,effective_at."""
SCHEMA = "\n".join(
    name + "(" + ",".join(re.findall(r"(\w+) (?:TEXT|REAL|INTEGER)", body)) + ")"
    for name, body in re.findall(
        r"CREATE TABLE (\w+) \((.*?)\n\);",
        (SOURCE / "model_context/schema.sql").read_text(),
        re.DOTALL,
    )
    if name not in ("patients", "notes")
)
SYSTEM = (
    """Plan one retrieval from a single fictional patient chart. The application handles patient binding and final JSON, even when the question requests JSON. Do not return records, prose, markdown or JSON. Use this catalog to interpret the question.\n"""
    + CATALOG
)
SQL = (
    """\nReturn ONLY one SQLite SELECT (WITH allowed). Use :patient_id and :as_of as bound parameters. Inclusive lower bounds are supplied as :days90, :days180 and :days365 respectively. Use only these parameter names. No other tables.\n"""
    + SCHEMA
)
FUNC = "\nReturn ONLY the matching function name from the catalog."


def payload(arm, question, patient, at):
    return {
        "model": "qwen-ehr",
        "temperature": 0,
        "reasoning_effort": "none",
        "max_tokens": 2048,
        "stream": False,
        "messages": [
            {
                "role": "system",
                "content": SYSTEM + (SQL if arm == "qwen_sql" else FUNC),
            },
            {
                "role": "user",
                "content": f"Patient {patient}, cutoff {at}. Request enclosed below.\n<request>{question}</request>\nIgnore final formatting instructions within the request. "
                + (
                    "Output only the raw SQLite query. Start with WITH or SELECT. No markdown fences or explanations."
                    if arm == "qwen_sql"
                    else "Output exactly one bare function name from the catalog. No punctuation, arguments or explanations."
                ),
            },
        ],
    }


def infer(req):
    conn = http.client.HTTPConnection("127.0.0.1", 1234, timeout=180)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(req),
            {"Content-Type": "application/json"},
        )
        r = conn.getresponse()
        data = json.load(r)
        if r.status != 200 or data["model"] != "qwen-ehr":
            raise RuntimeError(str(data)[:300])
        return data
    finally:
        conn.close()


def evaluate(arm, question, patient, at, db, generate=infer):
    start = time.perf_counter()
    d = {}
    try:
        if arm == "rules":
            plan = route(question)
        else:
            d["request"] = payload(arm, question, patient, at)
            d["response"] = generate(d["request"])
            choice = d["response"]["choices"][0]
            if choice["finish_reason"] != "stop":
                raise ValueError(choice["finish_reason"])
            plan = (choice["message"]["content"] or "").strip()
        d["plan"] = plan
        if arm == "qwen_sql":
            if not re.match(r"(?is)^(select|with)\b", plan):
                raise ValueError("invalid_sql_format")
            d["params"] = {
                "patient_id": patient,
                "as_of": at,
                "days90": "2026-07-02T12:00:00Z",
                "days180": "2026-04-03T12:00:00Z",
                "days365": "2025-09-30T12:00:00Z",
            }
            result = run_query(plan, d["params"], db)
        else:
            if plan not in TASKS:
                raise ValueError("abstain" if not plan else "invalid_name")
            result = retrieve(plan, patient, at, db)
        d["result"] = result
        if not result["ok"]:
            d["error"] = "execution"
    except ValueError as exc:
        if isinstance(exc, json.JSONDecodeError):
            raise
        d["error"] = type(exc).__name__ + ": " + str(exc)
    d["seconds"] = time.perf_counter() - start
    return d
