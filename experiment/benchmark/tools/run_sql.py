#!/usr/bin/env python3
"""Read-only SQL executor for the synthetic benchmark. No model or network dependency."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sqlite3
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / 'data' / 'patients.sqlite'
ALLOWED_TABLES = {'patients','encounters','observations','medications','conditions','allergies','blood_pressure','notes'}
ALLOWED_FUNCTIONS = {'abs','avg','coalesce','count','date','datetime','dense_rank','first_value','format','glob','ifnull','julianday','lag','last_value','lead','length','like','lower','ltrim','max','min','nullif','printf','rank','replace','round','row_number','rtrim','strftime','substr','substring','sum','time','total','trim','typeof','unixepoch','upper'}


def run_query(sql: str, parameters: dict | list | tuple | None = None,
              db_path: str | Path = DEFAULT_DB, row_limit: int = 200,
              timeout_seconds: float = 2.0) -> dict:
    """Return query status and rows. Allow a single read query, bounded by time/rows.

    This is a local synthetic-data experiment boundary, not a production security
    sandbox. The model must receive this function only, never unrestricted shell
    or filesystem access. Evaluation files are not accessible through SQLite.
    """
    started=time.perf_counter()
    if not isinstance(sql,str) or not sql.strip() or len(sql)>20000:
        return {'ok':False,'rows':[],'error':'Expected one SQL statement of 1–20,000 characters.'}
    if not 1<=row_limit<=1000 or not 0<timeout_seconds<=30:
        return {'ok':False,'rows':[],'error':'Invalid executor limits.'}
    path=Path(db_path).resolve()
    if not path.is_file():
        return {'ok':False,'rows':[],'error':'Database not found. Run tools/build_dataset.py first.'}
    connection=sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    connection.row_factory=sqlite3.Row
    if hasattr(connection, 'enable_load_extension'):
        connection.enable_load_extension(False)
    connection.execute('PRAGMA query_only=ON')
    deadline=time.perf_counter()+timeout_seconds
    connection.set_progress_handler(lambda: int(time.perf_counter()>deadline),1000)

    def authorise(action,arg1,arg2,database,trigger):
        if action in {sqlite3.SQLITE_SELECT,sqlite3.SQLITE_RECURSIVE}:
            return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_READ:
            return sqlite3.SQLITE_OK if arg1 in ALLOWED_TABLES else sqlite3.SQLITE_DENY
        if action==sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK if (arg2 or arg1 or '').lower() in ALLOWED_FUNCTIONS else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY
    connection.set_authorizer(authorise)
    try:
        cursor=connection.execute(sql, parameters or ())
        names=[x[0] for x in cursor.description or []]
        if len(set(names)) != len(names):
            return {'ok':False,'rows':[],'error':'Duplicate output column names; use unique aliases.'}
        fetched=cursor.fetchmany(row_limit+1)
        if len(fetched)>row_limit:
            return {'ok':False,'rows':[],'error':f'Query exceeded {row_limit} rows. Narrow the query.',
                    'truncated':True,'elapsed_seconds':round(time.perf_counter()-started,6)}
        return {'ok':True,'columns':names,'rows':[dict(r) for r in fetched],
                'row_count':len(fetched),'truncated':False,
                'elapsed_seconds':round(time.perf_counter()-started,6)}
    except (sqlite3.Error,TypeError,ValueError) as exc:
        return {'ok':False,'rows':[],'error':str(exc),
                'elapsed_seconds':round(time.perf_counter()-started,6)}
    finally:
        connection.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--sql')
    source.add_argument('--sql-file',type=Path)
    parser.add_argument('--parameters',default='{}',help='JSON parameters, e.g. {"patient_id":"SYN-0001"}.')
    parser.add_argument('--database',type=Path,default=DEFAULT_DB)
    args=parser.parse_args()
    query=args.sql if args.sql is not None else args.sql_file.read_text()
    print(json.dumps(run_query(query,json.loads(args.parameters),args.database),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
