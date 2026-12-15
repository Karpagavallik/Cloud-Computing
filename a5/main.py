"""
COMM034 Coursework - A5: Firestore -> BigQuery pipeline (Cloud Run function)

Triggered two ways (both are HTTP POST to this function):
  * Cloud Scheduler, every hour, body {"trigger": "scheduled"}
  * Manually/on demand, body {"trigger": "manual"}  (for testing)

Transfer strategy: INCREMENTAL, using a high-water mark.
  - Every run is recorded in BigQuery table `pipeline_runs`.
  - A run copies only Firestore documents changed since the start time
    of the last successful run (lower bound) up to this run's start time
    (upper bound), so no record is missed or copied twice.
  - The very first run has no previous run, so it loads everything.

Schema transformation (Firestore document  ->  BigQuery tables)
  analyses/<sha256>  ->  file_analyses   one row per file (stats flattened)
                     ->  word_counts     one row per (file, word)   top 50
                     ->  start_words     one row per (file, word)   top 30
  requests/<auto-id> ->  requests        one row per request (append only)
"""

import datetime as dt
import os
import uuid

import functions_framework
from flask import jsonify
from google.api_core.exceptions import NotFound
from google.cloud import bigquery, firestore
from google.cloud.firestore_v1.base_query import FieldFilter

# Set by Terraform (A6); defaults match the manually created setup
DATASET = os.environ.get("BQ_DATASET", "text_analysis")
LOCATION = os.environ.get("BQ_LOCATION", "europe-west2")
FIRESTORE_DATABASE = os.environ.get("FIRESTORE_DATABASE", "(default)")
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)

# ---------------------------------------------------------------------------
# BigQuery table schemas
# ---------------------------------------------------------------------------
S = bigquery.SchemaField
SCHEMAS = {
    "file_analyses": [
        S("sha256", "STRING", "REQUIRED"), S("original_filename", "STRING"),
        S("filenames", "STRING", "REPEATED"), S("size_bytes", "INTEGER"),
        S("sentence_count", "INTEGER"), S("mean_sentence_length", "FLOAT"),
        S("median_sentence_length", "FLOAT"), S("std_dev_sentence_length", "FLOAT"),
        S("hit_count", "INTEGER"), S("created_at", "TIMESTAMP"),
        S("last_seen", "TIMESTAMP"), S("loaded_at", "TIMESTAMP"),
    ],
    "word_counts": [
        S("sha256", "STRING", "REQUIRED"), S("rank", "INTEGER"),
        S("word", "STRING"), S("count", "INTEGER"),
    ],
    "start_words": [
        S("sha256", "STRING", "REQUIRED"), S("rank", "INTEGER"),
        S("word", "STRING"), S("count", "INTEGER"),
    ],
    "requests": [
        S("request_id", "STRING", "REQUIRED"), S("sha256", "STRING"),
        S("filename", "STRING"), S("cached", "BOOLEAN"),
        S("elapsed_ms", "FLOAT"), S("requested_at", "TIMESTAMP"),
    ],
    "pipeline_runs": [
        S("run_id", "STRING", "REQUIRED"), S("trigger", "STRING"),
        S("status", "STRING"), S("window_start", "TIMESTAMP"),
        S("window_end", "TIMESTAMP"), S("finished_at", "TIMESTAMP"),
        S("files_loaded", "INTEGER"), S("new_files", "INTEGER"),
        S("requests_loaded", "INTEGER"), S("error", "STRING"),
    ],
}


def iso(value):
    """Firestore timestamp / datetime -> ISO string that BigQuery accepts."""
    return value.isoformat() if isinstance(value, dt.datetime) else None


# ---------------------------------------------------------------------------
# Transform: Firestore dicts -> BigQuery rows   (pure functions, easy to test)
# ---------------------------------------------------------------------------
def transform_analysis(doc_id, d, loaded_at):
    lengths = d.get("lengths", {})
    file_row = {
        "sha256": doc_id,
        "original_filename": d.get("original_filename"),
        "filenames": d.get("filenames", []),
        "size_bytes": d.get("size_bytes"),
        "sentence_count": lengths.get("sentence_count"),
        "mean_sentence_length": lengths.get("mean"),
        "median_sentence_length": lengths.get("median"),
        "std_dev_sentence_length": lengths.get("std_dev"),
        "hit_count": d.get("hit_count", 0),
        "created_at": iso(d.get("created_at")),
        "last_seen": iso(d.get("last_seen")),
        "loaded_at": loaded_at,
    }
    words = [{"sha256": doc_id, "rank": i, "word": w["word"], "count": w["count"]}
             for i, w in enumerate(d.get("words", []), 1)]
    starts = [{"sha256": doc_id, "rank": i, "word": w["word"], "count": w["count"]}
              for i, w in enumerate(d.get("starts", []), 1)]
    return file_row, words, starts


def transform_request(doc_id, d):
    return {
        "request_id": doc_id,
        "sha256": d.get("sha256"),
        "filename": d.get("filename"),
        "cached": d.get("cached"),
        "elapsed_ms": d.get("elapsed_ms"),
        "requested_at": iso(d.get("requested_at")),
    }


# ---------------------------------------------------------------------------
# BigQuery helpers
# ---------------------------------------------------------------------------
def table_id(bq, name):
    return f"{bq.project}.{DATASET}.{name}"


def ensure_tables(bq):
    """Create the dataset and tables if they do not exist yet (safe to re-run)."""
    try:                                   # with Terraform the dataset already exists,
        bq.get_dataset(f"{bq.project}.{DATASET}")   # and the pipeline's service account
    except NotFound:                       # is not allowed to create datasets
        ds = bigquery.Dataset(f"{bq.project}.{DATASET}")
        ds.location = LOCATION
        bq.create_dataset(ds)
    for name, schema in SCHEMAS.items():
        bq.create_table(bigquery.Table(table_id(bq, name), schema=schema), exists_ok=True)


def load_rows(bq, name, rows, truncate=False):
    """Batch load (free) instead of streaming inserts (charged, and rows in the
    streaming buffer cannot be changed by MERGE)."""
    if not rows:
        return 0
    cfg = bigquery.LoadJobConfig(
        schema=SCHEMAS[name.replace("_staging", "")],
        write_disposition="WRITE_TRUNCATE" if truncate else "WRITE_APPEND",
    )
    bq.load_table_from_json(rows, table_id(bq, name), job_config=cfg).result()
    return len(rows)


def last_successful_run(bq):
    sql = (f"SELECT MAX(window_end) AS w FROM `{table_id(bq, 'pipeline_runs')}` "
           f"WHERE status = 'success'")
    row = list(bq.query(sql).result())[0]
    return row["w"] or EPOCH


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------
def run_pipeline(trigger):
    db = firestore.Client(database=FIRESTORE_DATABASE)
    bq = bigquery.Client()
    ensure_tables(bq)

    run_id = str(uuid.uuid4())
    window_end = dt.datetime.now(dt.timezone.utc)
    window_start = last_successful_run(bq)
    now = window_end.isoformat()
    summary = {"run_id": run_id, "trigger": trigger,
               "window_start": window_start.isoformat(), "window_end": now}

    try:
        # ---- Extract: only documents changed inside the window
        changed = (db.collection("analyses")
                   .where(filter=FieldFilter("last_seen", ">", window_start))
                   .where(filter=FieldFilter("last_seen", "<=", window_end))
                   .stream())
        new_reqs = (db.collection("requests")
                    .where(filter=FieldFilter("requested_at", ">", window_start))
                    .where(filter=FieldFilter("requested_at", "<=", window_end))
                    .stream())

        # ---- Transform
        files, words, starts = [], [], []
        for doc in changed:
            f, w, s = transform_analysis(doc.id, doc.to_dict(), now)
            files.append(f)
            words += w
            starts += s
        reqs = [transform_request(doc.id, doc.to_dict()) for doc in new_reqs]

        # ---- Load
        # 1) files: stage, then MERGE (update changed rows, insert new ones)
        new_files = 0
        if files:
            load_rows(bq, "file_analyses_staging", files, truncate=True)
            new_files = list(bq.query(f"""
                SELECT COUNT(*) AS n FROM `{table_id(bq, 'file_analyses_staging')}`
                WHERE sha256 NOT IN (SELECT sha256 FROM `{table_id(bq, 'file_analyses')}`)
            """).result())[0]["n"]
            bq.query(f"""
                MERGE `{table_id(bq, 'file_analyses')}` T
                USING `{table_id(bq, 'file_analyses_staging')}` S
                ON T.sha256 = S.sha256
                WHEN MATCHED THEN UPDATE SET
                  filenames = S.filenames, hit_count = S.hit_count,
                  last_seen = S.last_seen, loaded_at = S.loaded_at
                WHEN NOT MATCHED THEN INSERT ROW
            """).result()

        # 2) words / starts never change for a hash, so only add missing files
        for name, rows in (("word_counts", words), ("start_words", starts)):
            if rows:
                load_rows(bq, f"{name}_staging", rows, truncate=True)
                bq.query(f"""
                    INSERT INTO `{table_id(bq, name)}`
                    SELECT * FROM `{table_id(bq, name + '_staging')}`
                    WHERE sha256 NOT IN (SELECT DISTINCT sha256 FROM `{table_id(bq, name)}`)
                """).result()

        # 3) requests are append-only events
        load_rows(bq, "requests", reqs)

        summary.update(status="success", files_loaded=len(files),
                       new_files=new_files, requests_loaded=len(reqs), error=None)
    except Exception as exc:
        summary.update(status="failed", files_loaded=0, new_files=0,
                       requests_loaded=0, error=str(exc)[:1000])

    summary["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    load_rows(bq, "pipeline_runs", [summary])
    return summary


@functions_framework.http
def run_etl(request):
    body = request.get_json(silent=True) or {}
    trigger = body.get("trigger") or request.args.get("trigger") or "manual"
    summary = run_pipeline(trigger)
    return jsonify(summary), (200 if summary["status"] == "success" else 500)
