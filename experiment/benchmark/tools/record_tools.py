#!/usr/bin/env python3
"""Eight constrained retrieval functions for the comparator application.

These functions query only the clinical SQLite database. They do not load gold
answers, reference queries, patient splits, or challenge annotations.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
try:
    from .run_sql import run_query,DEFAULT_DB
except ImportError:
    from run_sql import run_query,DEFAULT_DB

LAB_COLUMNS='row_id,event_id,patient_id,test_code,value_num,comparator,unit,effective_at,issued_at'
TASKS=('latest_hba1c','latest_creatinine','active_medications','completed_encounters','active_allergies','latest_blood_pressure','latest_uacr','active_conditions')


def _latest(table: str, alias: str) -> str:
    return f'''{alias} AS (
        SELECT t.* FROM {table} AS t
        WHERE t.patient_id=:patient_id AND t.recorded_at<=:as_of
          AND NOT EXISTS (SELECT 1 FROM {table} AS newer
            WHERE newer.event_id=t.event_id AND newer.recorded_at<=:as_of
              AND newer.version>t.version)
    )'''


def retrieve(task_type: str, patient_id: str, as_of: str, db_path: str|Path=DEFAULT_DB) -> dict:
    if task_type not in TASKS:
        return {'ok':False,'rows':[],'error':'Unknown retrieval function.'}
    if not isinstance(patient_id,str) or not patient_id.startswith('SYN-'):
        return {'ok':False,'rows':[],'error':'Use an explicit synthetic patient ID.'}
    try:
        dt=datetime.strptime(as_of,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except (ValueError,TypeError):
        return {'ok':False,'rows':[],'error':'as_of must be YYYY-MM-DDTHH:MM:SSZ.'}
    params={'patient_id':patient_id,'as_of':as_of}
    if task_type in {'latest_hba1c','latest_creatinine','latest_uacr'}:
        code,days={'latest_hba1c':('HBA1C',180),'latest_creatinine':('CREATININE',180),'latest_uacr':('UACR',365)}[task_type]
        params.update(test_code=code,lower=(dt-timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ'))
        sql=f'''WITH {_latest('observations','o')}
        SELECT {LAB_COLUMNS} FROM o
        WHERE test_code=:test_code AND status IN ('final','amended','corrected')
          AND effective_at BETWEEN :lower AND :as_of AND issued_at<=:as_of
          AND value_num IS NOT NULL AND absent_reason IS NULL
        ORDER BY effective_at DESC,event_id ASC LIMIT 1'''
    elif task_type=='active_medications':
        sql=f'''WITH {_latest('medications','m')}
        SELECT row_id,event_id,patient_id,medication_name,dose_value,dose_unit,route,frequency,start_at,end_at
        FROM m WHERE record_status='valid' AND start_at<=:as_of
        AND (end_at IS NULL OR :as_of<end_at) ORDER BY event_id'''
    elif task_type=='completed_encounters':
        params['lower']=(dt-timedelta(days=90)).strftime('%Y-%m-%dT%H:%M:%SZ')
        sql=f'''WITH {_latest('encounters','e')}
        SELECT row_id,event_id,patient_id,start_at,end_at,encounter_type,reason FROM e
        WHERE status='finished' AND start_at BETWEEN :lower AND :as_of
        AND end_at IS NOT NULL AND end_at<=:as_of ORDER BY event_id'''
    elif task_type=='active_allergies':
        sql=f'''WITH {_latest('allergies','a')}
        SELECT row_id,event_id,patient_id,substance,reaction,onset_at,end_at FROM a
        WHERE clinical_status='active' AND verification_status='confirmed'
        AND onset_at<=:as_of AND (end_at IS NULL OR :as_of<end_at) ORDER BY event_id'''
    elif task_type=='active_conditions':
        sql=f'''WITH {_latest('conditions','c')}
        SELECT row_id,event_id,patient_id,condition_code,condition_name,onset_at,abatement_at FROM c
        WHERE record_status='valid' AND clinical_status='active' AND verification_status='confirmed'
        AND onset_at<=:as_of AND (abatement_at IS NULL OR :as_of<abatement_at) ORDER BY event_id'''
    else:
        params['lower']=(dt-timedelta(days=90)).strftime('%Y-%m-%dT%H:%M:%SZ')
        sql=f'''WITH {_latest('blood_pressure','b')},{_latest('encounters','e')}
        SELECT b.row_id,b.event_id,b.patient_id,b.encounter_event_id,b.systolic,b.diastolic,b.unit,b.effective_at
        FROM b JOIN e ON b.encounter_event_id=e.event_id AND b.patient_id=e.patient_id
        WHERE b.status IN ('final','amended','corrected')
          AND b.effective_at BETWEEN :lower AND :as_of
          AND e.status='finished' AND e.end_at IS NOT NULL AND e.end_at<=:as_of
        ORDER BY b.effective_at DESC,b.event_id ASC LIMIT 1'''
    return run_query(sql,params,db_path)

# Expose individual function signatures for application tool registration.
def latest_hba1c(patient_id:str,as_of:str)->dict:
    """Latest finalised numeric HbA1c known by as_of, 180-day inclusive window. Preserve units."""
    return retrieve('latest_hba1c',patient_id,as_of)
def latest_creatinine(patient_id:str,as_of:str)->dict:
    """Latest finalised numeric creatinine known by as_of, 180-day inclusive window. Preserve units."""
    return retrieve('latest_creatinine',patient_id,as_of)
def active_medications(patient_id:str,as_of:str)->dict:
    """Documented valid exposure episodes active at as_of; interval ends are exclusive."""
    return retrieve('active_medications',patient_id,as_of)
def completed_encounters(patient_id:str,as_of:str)->dict:
    """Visible finished encounters starting in the inclusive prior 90 days and ended by as_of."""
    return retrieve('completed_encounters',patient_id,as_of)
def active_allergies(patient_id:str,as_of:str)->dict:
    """Visible confirmed active allergy entries at as_of. Empty rows do not imply no allergies."""
    return retrieve('active_allergies',patient_id,as_of)
def latest_blood_pressure(patient_id:str,as_of:str)->dict:
    """Latest visible finalised paired BP in prior90days linked to a finished same-patient encounter."""
    return retrieve('latest_blood_pressure',patient_id,as_of)
def latest_uacr(patient_id:str,as_of:str)->dict:
    """Latest finalised numeric UACR known by as_of, 365-day inclusive window. Preserve units."""
    return retrieve('latest_uacr',patient_id,as_of)
def active_conditions(patient_id:str,as_of:str)->dict:
    """Retrieve active confirmed recorded diagnoses at as_of, without inference from measurements."""
    return retrieve('active_conditions',patient_id,as_of)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task_type',choices=TASKS)
    parser.add_argument('patient_id')
    parser.add_argument('--as-of',default='2026-09-30T12:00:00Z')
    args=parser.parse_args()
    print(json.dumps(retrieve(args.task_type,args.patient_id,args.as_of),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
