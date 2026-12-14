"""
COMM034 Coursework - A2: HTTP-triggered Cloud Function (Cloud Run functions, Python)

Endpoint:  POST https://<region>-<project>.cloudfunctions.net/analyse-text
           ?analyses=words,starts,lengths      (any combination; omit = all three)

Send the text file as multipart form data under the field name "file":
    curl -X POST -F "file=@data/Emma.txt" "<URL>?analyses=words,lengths"

The function saves the upload to /tmp and passes the FILENAME to the
A1 functions, so A1's code is reused unchanged.
"""

import os
import tempfile

import functions_framework
from flask import jsonify

from analysis import word_frequency, sentence_start_words, sentence_length_stats

# Name the user types  ->  A1 function that runs
ANALYSES = {
    "words": word_frequency,
    "starts": sentence_start_words,
    "lengths": sentence_length_stats,
}


def parse_choice(request):
    """Read ?analyses=... from the URL (or a JSON body) and validate it."""
    raw = request.args.get("analyses")
    if raw is None and request.is_json:
        raw = (request.get_json(silent=True) or {}).get("analyses")
    if not raw:
        return list(ANALYSES), []                        # default: all three
    if isinstance(raw, str):
        raw = raw.split(",")
    chosen = [a.strip().lower() for a in raw if a.strip()]
    unknown = [a for a in chosen if a not in ANALYSES]
    return [a for a in chosen if a in ANALYSES], unknown


@functions_framework.http
def analyse_text(request):
    # Only POST with a file is accepted
    if request.method != "POST":
        return jsonify(error="Use POST with a text file in the 'file' field."), 405

    upload = request.files.get("file")
    if upload is None or upload.filename == "":
        return jsonify(error="No file uploaded. Send it in the 'file' form field."), 400

    chosen, unknown = parse_choice(request)
    if unknown:
        return jsonify(error=f"Unknown analysis: {unknown}. "
                             f"Choose from {list(ANALYSES)}."), 400

    # Save the upload to /tmp (the only writable folder in Cloud Functions)
    fd, path = tempfile.mkstemp(suffix=".txt", dir="/tmp")
    os.close(fd)
    try:
        upload.save(path)
        results = {name: ANALYSES[name](path) for name in chosen}
    finally:
        os.remove(path)

    return jsonify(filename=upload.filename, analyses=chosen, results=results), 200
