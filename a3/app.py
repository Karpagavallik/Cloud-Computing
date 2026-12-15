"""
COMM034 Coursework - A3: Flask web app for analysing MULTIPLE text files in parallel

How it works
------------
1. The user uploads several .txt files and ticks which analyses to run.
2. Flask sends every file to the A2 Cloud Function AT THE SAME TIME, using a
   thread pool (one thread per file). Each request is a separate event, so
   Cloud Run starts extra function instances and the files are analysed
   in parallel in the cloud.
3. Flask collects the JSON results, compares the files side by side, and
   shows the timings (parallel wall-clock time vs the sum of per-file times).

Run locally:
    pip install -r requirements.txt
    set FUNCTION_URL=https://...cloudfunctions.net/analyse-text     (Windows)
    python app.py
    -> open http://127.0.0.1:8080
"""

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, render_template, request

try:                                   # only needed for the A5 report page
    from google.cloud import bigquery
except ImportError:                    # app still works for A3/A4 without it
    bigquery = None

# URL of the A2 Cloud Function (can be overridden with an environment variable)
FUNCTION_URL = os.environ.get(
    "FUNCTION_URL",
    "https://europe-west2-cloud-computing-cw-517720.cloudfunctions.net/analyse-text",
)
PROJECT_ID = os.environ.get("PROJECT_ID", "cloud-computing-cw-517720")
DATASET = os.environ.get("BQ_DATASET", "text_analysis")
ANALYSES = {"words": "Top 50 words", "starts": "Top 30 sentence starts",
            "lengths": "Sentence length stats"}
MAX_WORKERS = 16          # max files sent to the cloud at the same time

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024     # 50 MB upload limit


def analyse_one(filename, data, chosen):
    """Send ONE file to the Cloud Function and time the round trip."""
    start = time.perf_counter()
    try:
        resp = requests.post(
            FUNCTION_URL,
            params={"analyses": ",".join(chosen)},
            files={"file": (filename, data, "text/plain")},
            timeout=120,
        )
        resp.raise_for_status()
        body = resp.json()
        result, cached, error = body["results"], body.get("cached"), None
        function_ms = body.get("elapsed_ms")
    except Exception as exc:                     # keep going if one file fails
        result, cached, error, function_ms = {}, None, str(exc), None
    return {"filename": filename, "results": result, "error": error,
            "cached": cached, "function_ms": function_ms,
            "seconds": round(time.perf_counter() - start, 2)}


def analyse_many(files, chosen):
    """Send all UNIQUE files in parallel and return results in upload order.

    A4: files are hashed here too, so if the same content is uploaded twice
    in one batch (even under different names) it is only sent once; the
    copy reuses that result. Otherwise both copies would miss the cache at
    the same moment and be analysed twice.
    """
    start = time.perf_counter()
    hashes = [hashlib.sha256(data).hexdigest() for _, data in files]
    first_index = {}
    for i, h in enumerate(hashes):
        first_index.setdefault(h, i)
    unique = sorted(first_index.values())

    workers = min(MAX_WORKERS, len(unique))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {i: pool.submit(analyse_one, files[i][0], files[i][1], chosen)
                   for i in unique}
        done = {i: f.result() for i, f in futures.items()}

    results = []
    for i, (name, _) in enumerate(files):
        first = first_index[hashes[i]]
        if i == first:
            r = done[i]
        else:                                     # duplicate inside this batch
            r = dict(done[first], filename=name, cached=True, seconds=0.0,
                     duplicate_of=files[first][0])
        r["sha256"] = hashes[i]
        results.append(r)

    wall = round(time.perf_counter() - start, 2)
    sequential = round(sum(done[i]["seconds"] for i in unique), 2)
    return results, {"files": len(files), "workers": workers,
                     "parallel_seconds": wall,
                     "sum_of_file_seconds": sequential,
                     "speedup": round(sequential / wall, 1) if wall else None,
                     "cache_hits": sum(1 for r in results if r["cached"]),
                     "analysed": sum(1 for r in results if r["cached"] is False)}


def shared_top_words(results, n=10):
    """Words that appear in the top-50 list of EVERY file (for comparison)."""
    lists = [{w for w, _ in r["results"].get("words", [])}
             for r in results if r["results"].get("words")]
    if len(lists) < 2:
        return []
    common = set.intersection(*lists)
    first = results[0]["results"].get("words", [])
    return [w for w, _ in first if w in common][:n]


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", analyses=ANALYSES)


@app.route("/analyse", methods=["POST"])
def analyse():
    chosen = [a for a in request.form.getlist("analyses") if a in ANALYSES]
    uploads = [f for f in request.files.getlist("files") if f.filename]
    rejected = [f.filename for f in uploads if not f.filename.lower().endswith(".txt")]
    if rejected:
        return render_template("index.html", analyses=ANALYSES,
                               message=f"Only .txt files are allowed. Rejected: {', '.join(rejected)}")
    if not uploads:
        return render_template("index.html", analyses=ANALYSES,
                               message="Please choose at least one .txt file.")
    if not chosen:
        chosen = list(ANALYSES)
    files = [(f.filename, f.read()) for f in uploads]
    results, timing = analyse_many(files, chosen)
    return render_template("results.html", results=results, timing=timing,
                           chosen=chosen, analyses=ANALYSES,
                           shared=shared_top_words(results))


# ---------------------------------------------------------------------------
# A5: reporting page - queries the BigQuery data warehouse directly
# ---------------------------------------------------------------------------
def report_queries():
    t = lambda name: f"`{PROJECT_ID}.{DATASET}.{name}`"
    return {
        "totals": f"""
            SELECT
              (SELECT COUNT(*) FROM {t('file_analyses')}) AS files,
              COUNT(*) AS requests,
              COUNTIF(cached) AS hits,
              COUNTIF(NOT cached) AS misses,
              ROUND(100 * SAFE_DIVIDE(COUNTIF(cached), COUNT(*)), 1) AS hit_rate,
              ROUND(AVG(IF(cached, elapsed_ms, NULL)), 1) AS avg_hit_ms,
              ROUND(AVG(IF(NOT cached, elapsed_ms, NULL)), 1) AS avg_miss_ms
            FROM {t('requests')}""",
        "top_words": f"""
            SELECT word, SUM(count) AS total, COUNT(DISTINCT sha256) AS files
            FROM {t('word_counts')} GROUP BY word ORDER BY total DESC LIMIT 15""",
        "top_starts": f"""
            SELECT word, SUM(count) AS total
            FROM {t('start_words')} GROUP BY word ORDER BY total DESC LIMIT 10""",
        "corpus_lengths": f"""
            SELECT
              ROUND(SUM(mean_sentence_length * sentence_count) / SUM(sentence_count), 2) AS weighted_mean,
              ROUND(APPROX_QUANTILES(mean_sentence_length, 2)[OFFSET(1)], 2) AS median_of_means,
              SUM(sentence_count) AS sentences
            FROM {t('file_analyses')}""",
        "per_file": f"""
            SELECT original_filename, sentence_count, mean_sentence_length,
                   median_sentence_length, std_dev_sentence_length, hit_count
            FROM {t('file_analyses')} ORDER BY mean_sentence_length DESC""",
        "per_day": f"""
            SELECT DATE(requested_at) AS day, COUNT(*) AS requests,
                   COUNTIF(cached) AS hits, COUNTIF(NOT cached) AS misses
            FROM {t('requests')} GROUP BY day ORDER BY day DESC LIMIT 14""",
        "runs": f"""
            SELECT trigger, status, finished_at, files_loaded, new_files,
                   requests_loaded, error
            FROM {t('pipeline_runs')} ORDER BY finished_at DESC LIMIT 8""",
    }


def run_report():
    """Run every report query against BigQuery in parallel."""
    client = bigquery.Client(project=PROJECT_ID)
    queries = report_queries()
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        jobs = {k: pool.submit(lambda q: [dict(r) for r in client.query(q).result()], q)
                for k, q in queries.items()}
        return {k: j.result() for k, j in jobs.items()}


@app.route("/report")
def report():
    if bigquery is None:
        return render_template("report.html", error="Install google-cloud-bigquery first.")
    start = time.perf_counter()
    try:
        data = run_report()
    except Exception as exc:
        return render_template("report.html", error=str(exc))
    return render_template("report.html", d=data, error=None,
                           seconds=round(time.perf_counter() - start, 2))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)
