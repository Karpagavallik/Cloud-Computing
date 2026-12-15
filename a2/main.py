"""
COMM034 Coursework - A2 + A4: HTTP Cloud Function with a Firestore cache

Endpoint:  POST <URL>?analyses=words,starts,lengths   (any combination; omit = all)
           file sent as multipart form data in the field "file"

A4 cache logic
--------------
1. Read the raw bytes of the upload and compute  sha256(bytes).hexdigest().
2. Look up Firestore document  analyses/<hash>.
   - Found     -> return the stored results          ("cached": true)
   - Not found -> run ALL three A1 analyses, store them, return them
                                                      ("cached": false)
   All three analyses are always stored, so a later request for any
   combination can be answered from the cache.
3. Every request is also logged in the "requests" collection
   (hash, filename, cached or not, time taken) for the A5 pipeline.
"""

import hashlib
import os
import tempfile
import time

import functions_framework
from flask import jsonify
from google.cloud import firestore

from analysis import word_frequency, sentence_start_words, sentence_length_stats

ANALYSES = {
    "words": word_frequency,
    "starts": sentence_start_words,
    "lengths": sentence_length_stats,
}
# Set by Terraform (A6); defaults match the manually created setup
FIRESTORE_DATABASE = os.environ.get("FIRESTORE_DATABASE", "(default)")
CACHE_COLLECTION = "analyses"
LOG_COLLECTION = "requests"

_db = None


def get_db():
    """Create the Firestore client once per instance and reuse it."""
    global _db
    if _db is None:
        _db = firestore.Client(database=FIRESTORE_DATABASE)
    return _db


def parse_choice(request):
    """Read ?analyses=... from the URL (or a JSON body) and validate it."""
    raw = request.args.get("analyses")
    if raw is None and request.is_json:
        raw = (request.get_json(silent=True) or {}).get("analyses")
    if not raw:
        return list(ANALYSES), []
    if isinstance(raw, str):
        raw = raw.split(",")
    chosen = [a.strip().lower() for a in raw if a.strip()]
    unknown = [a for a in chosen if a not in ANALYSES]
    return [a for a in chosen if a in ANALYSES], unknown


# Firestore cannot store a list of lists, so (word, count) pairs are
# stored as a list of maps and converted back when read.
def to_firestore(results):
    return {
        "words": [{"word": w, "count": c} for w, c in results["words"]],
        "starts": [{"word": w, "count": c} for w, c in results["starts"]],
        "lengths": results["lengths"],
    }


def from_firestore(doc):
    return {
        "words": [[d["word"], d["count"]] for d in doc["words"]],
        "starts": [[d["word"], d["count"]] for d in doc["starts"]],
        "lengths": doc["lengths"],
    }


def run_all_analyses(data):
    """Write the bytes to /tmp and run the three A1 functions on the filename."""
    fd, path = tempfile.mkstemp(suffix=".txt", dir="/tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    try:
        return {name: fn(path) for name, fn in ANALYSES.items()}
    finally:
        os.remove(path)


@functions_framework.http
def analyse_text(request):
    if request.method != "POST":
        return jsonify(error="Use POST with a text file in the 'file' field."), 405

    upload = request.files.get("file")
    if upload is None or upload.filename == "":
        return jsonify(error="No file uploaded. Send it in the 'file' form field."), 400

    chosen, unknown = parse_choice(request)
    if unknown:
        return jsonify(error=f"Unknown analysis: {unknown}. "
                             f"Choose from {list(ANALYSES)}."), 400

    start = time.perf_counter()
    data = upload.read()
    file_hash = hashlib.sha256(data).hexdigest()      # hash the BYTES, not the name

    db = get_db()
    doc_ref = db.collection(CACHE_COLLECTION).document(file_hash)
    snapshot = doc_ref.get()

    if snapshot.exists:                               # ---- cache hit
        cached = True
        all_results = from_firestore(snapshot.to_dict())
        doc_ref.update({
            "hit_count": firestore.Increment(1),
            "last_seen": firestore.SERVER_TIMESTAMP,
            "filenames": firestore.ArrayUnion([upload.filename]),
        })
    else:                                             # ---- cache miss
        cached = False
        all_results = run_all_analyses(data)
        doc_ref.set({
            "sha256": file_hash,
            "original_filename": upload.filename,
            "filenames": [upload.filename],
            "size_bytes": len(data),
            "created_at": firestore.SERVER_TIMESTAMP,
            "last_seen": firestore.SERVER_TIMESTAMP,
            "hit_count": 0,
            **to_firestore(all_results),
        })

    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)

    # One log row per request, used by the A5 pipeline (cache hits vs misses)
    db.collection(LOG_COLLECTION).add({
        "sha256": file_hash,
        "filename": upload.filename,
        "cached": cached,
        "analyses": chosen,
        "elapsed_ms": elapsed_ms,
        "requested_at": firestore.SERVER_TIMESTAMP,
    })

    return jsonify(
        filename=upload.filename,
        sha256=file_hash,
        cached=cached,
        status="cached result used" if cached else "analysis performed",
        elapsed_ms=elapsed_ms,
        analyses=chosen,
        results={name: all_results[name] for name in chosen},
    ), 200
