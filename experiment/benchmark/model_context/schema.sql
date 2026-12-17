-- Custom synthetic-record schema. This is not a FHIR implementation.
PRAGMA foreign_keys=ON;
CREATE TABLE patients (
 patient_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, birth_date TEXT NOT NULL,
 administrative_sex TEXT NOT NULL CHECK(administrative_sex IN ('female','male')),
 synthetic INTEGER NOT NULL CHECK(synthetic=1)
);
CREATE TABLE encounters (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), recorded_at TEXT NOT NULL,
 status TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT, encounter_type TEXT NOT NULL,
 reason TEXT NOT NULL, UNIQUE(event_id,version)
);
CREATE TABLE observations (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), encounter_event_id TEXT,
 recorded_at TEXT NOT NULL, effective_at TEXT NOT NULL, issued_at TEXT NOT NULL,
 status TEXT NOT NULL, test_code TEXT NOT NULL, test_name TEXT NOT NULL,
 value_num REAL, comparator TEXT, unit TEXT, absent_reason TEXT,
 UNIQUE(event_id,version), CHECK(value_num IS NULL OR absent_reason IS NULL)
);
CREATE TABLE medications (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), recorded_at TEXT NOT NULL,
 record_status TEXT NOT NULL CHECK(record_status IN ('valid','entered-in-error')),
 medication_name TEXT NOT NULL, dose_value REAL NOT NULL, dose_unit TEXT NOT NULL,
 route TEXT NOT NULL, frequency TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT,
 UNIQUE(event_id,version), CHECK(end_at IS NULL OR start_at<end_at)
);
CREATE TABLE conditions (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), recorded_at TEXT NOT NULL,
 record_status TEXT NOT NULL CHECK(record_status IN ('valid','entered-in-error')),
 clinical_status TEXT NOT NULL, verification_status TEXT NOT NULL,
 condition_code TEXT NOT NULL, condition_name TEXT NOT NULL, onset_at TEXT NOT NULL,
 abatement_at TEXT, UNIQUE(event_id,version), CHECK(abatement_at IS NULL OR onset_at<abatement_at)
);
CREATE TABLE allergies (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), recorded_at TEXT NOT NULL,
 clinical_status TEXT NOT NULL, verification_status TEXT NOT NULL,
 substance TEXT NOT NULL, reaction TEXT NOT NULL, onset_at TEXT NOT NULL, end_at TEXT,
 UNIQUE(event_id,version), CHECK(end_at IS NULL OR onset_at<end_at)
);
CREATE TABLE blood_pressure (
 row_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
 patient_id TEXT NOT NULL REFERENCES patients(patient_id), encounter_event_id TEXT NOT NULL,
 recorded_at TEXT NOT NULL, effective_at TEXT NOT NULL, status TEXT NOT NULL,
 systolic INTEGER NOT NULL, diastolic INTEGER NOT NULL, unit TEXT NOT NULL,
 UNIQUE(event_id,version), CHECK(systolic>diastolic)
);
CREATE TABLE notes (
 row_id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(patient_id),
 encounter_event_id TEXT, recorded_at TEXT NOT NULL, authored_at TEXT NOT NULL,
 note_type TEXT NOT NULL, text TEXT NOT NULL
);
CREATE INDEX encounters_patient_time ON encounters(patient_id,recorded_at,start_at);
CREATE INDEX observations_patient_test ON observations(patient_id,test_code,effective_at,recorded_at);
CREATE INDEX medications_patient_time ON medications(patient_id,recorded_at,start_at,end_at);
CREATE INDEX conditions_patient_time ON conditions(patient_id,recorded_at);
CREATE INDEX allergies_patient_time ON allergies(patient_id,recorded_at);
CREATE INDEX blood_pressure_patient_time ON blood_pressure(patient_id,effective_at,recorded_at);
CREATE INDEX notes_patient_time ON notes(patient_id,recorded_at);
