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

import os
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, render_template, request

# URL of the A2 Cloud Function (can be overridden with an environment variable)
FUNCTION_URL = os.environ.get(
    "FUNCTION_URL",
    "https://europe-west2-cloud-computing-cw-517720.cloudfunctions.net/analyse-text",
)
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
        result = resp.json()["results"]
        error = None
    except Exception as exc:                     # keep going if one file fails
        result, error = {}, str(exc)
    return {"filename": filename, "results": result, "error": error,
            "seconds": round(time.perf_counter() - start, 2)}


def analyse_many(files, chosen):
    """Send ALL files in parallel and return results in upload order."""
    start = time.perf_counter()
    workers = min(MAX_WORKERS, len(files))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(analyse_one, name, data, chosen)
                   for name, data in files]
        results = [f.result() for f in futures]
    wall = round(time.perf_counter() - start, 2)
    sequential = round(sum(r["seconds"] for r in results), 2)
    return results, {"files": len(files), "workers": workers,
                     "parallel_seconds": wall,
                     "sum_of_file_seconds": sequential,
                     "speedup": round(sequential / wall, 1) if wall else None}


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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)
