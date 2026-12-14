"""
COMM034 Coursework - A1: Text file analysis
Three functions, each takes the name (path) of a text file:
    1. word_frequency(filename)          -> top 50 words, stop words removed
    2. sentence_start_words(filename)    -> top 30 sentence-starting words
    3. sentence_length_stats(filename)   -> mean, median, std dev of sentence length

Only the Python standard library is used, so the same code can be deployed
to Cloud Functions / Cloud Run in A2 without extra packages.
"""

import re
import statistics
import sys
from collections import Counter

# ---------------------------------------------------------------------------
# Stop words
# Exactly the 127 words given in Figure 1 of the coursework brief
# (the standard NLTK English stop-word list).
# ---------------------------------------------------------------------------
STOP_WORDS = {
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves", "you",
    "your", "yours", "yourself", "yourselves", "he", "him", "his", "himself",
    "she", "her", "hers", "herself", "it", "its", "itself", "they", "them",
    "their", "theirs", "themselves", "what", "which", "who", "whom", "this",
    "that", "these", "those", "am", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "having", "do", "does", "did", "doing",
    "a", "an", "the", "and", "but", "if", "or", "because", "as", "until",
    "while", "of", "at", "by", "for", "with", "about", "against", "between",
    "into", "through", "during", "before", "after", "above", "below", "to",
    "from", "up", "down", "in", "out", "on", "off", "over", "under", "again",
    "further", "then", "once", "here", "there", "when", "where", "why", "how",
    "all", "any", "both", "each", "few", "more", "most", "other", "some",
    "such", "no", "nor", "not", "only", "own", "same", "so", "than", "too",
    "very", "s", "t", "can", "will", "just", "don", "should", "now",
}

# Titles/abbreviations whose full stop does NOT end a sentence.
ABBREVIATIONS = ["Mr", "Mrs", "Ms", "Dr", "St", "Jr", "Sr", "Prof", "Capt",
                 "Col", "Gen", "Lt", "Rev", "Messrs", "Mme", "Mlle"]

# A word = letters, optionally with an internal apostrophe (don't, Emma's).
WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)*")


# ---------------------------------------------------------------------------
# Helper functions (shared by the three analyses)
# ---------------------------------------------------------------------------
def read_text(filename):
    """Read a file as UTF-8. 'utf-8-sig' also removes the BOM at the start."""
    with open(filename, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def tokenise(text):
    """Lower-case the text, unify curly apostrophes, return the list of words."""
    text = text.lower().replace("’", "'").replace("‘", "'")
    return WORD_RE.findall(text)


def split_sentences(text):
    """Split text into sentences.

    Choices made:
    - A sentence ends at . ! or ? (possibly repeated, e.g. '?!' or '...'),
      optionally followed by closing quotes/brackets, then whitespace.
    - Full stops after titles such as 'Mr.' and 'Mrs.' are protected so
      'Mr. Knightley' is not split into two sentences.
    - Line breaks inside a paragraph are treated as spaces.
    - 'Sentences' containing no words (e.g. '***') are dropped.
    """
    text = re.sub(r"\s+", " ", text)                       # join wrapped lines
    for abbr in ABBREVIATIONS:                            # protect Mr. Mrs. ...
        text = re.sub(rf"\b{abbr}\.", f"{abbr}<DOT>", text)
    parts = re.split(r"(?<=[.!?])[\"'”’)\]]*\s+", text)
    sentences = []
    for p in parts:
        p = p.replace("<DOT>", ".").strip()
        if tokenise(p):
            sentences.append(p)
    return sentences


# ---------------------------------------------------------------------------
# Analysis 1: word frequency
# ---------------------------------------------------------------------------
def word_frequency(filename, top_n=50):
    """Return the top_n most frequent words (excluding stop words)
    as a list of (word, count) tuples."""
    words = tokenise(read_text(filename))
    counts = Counter(w for w in words if w not in STOP_WORDS)
    return counts.most_common(top_n)


# ---------------------------------------------------------------------------
# Analysis 2: sentence start words
# ---------------------------------------------------------------------------
def sentence_start_words(filename, top_n=30):
    """Return the top_n most frequent first words of sentences
    as a list of (word, count) tuples. Stop words are NOT removed here,
    because words like 'the' and 'i' are genuinely common sentence starts."""
    counts = Counter()
    for sentence in split_sentences(read_text(filename)):
        first = tokenise(sentence)[0]
        counts[first] += 1
    return counts.most_common(top_n)


# ---------------------------------------------------------------------------
# Analysis 3: sentence length distribution
# ---------------------------------------------------------------------------
def sentence_length_stats(filename):
    """Return a dict with the mean, median and standard deviation of
    sentence length, where length = number of words in the sentence."""
    lengths = [len(tokenise(s)) for s in split_sentences(read_text(filename))]
    return {
        "sentence_count": len(lengths),
        "mean": round(statistics.mean(lengths), 2),
        "median": statistics.median(lengths),
        # sample standard deviation (n-1); use statistics.pstdev for population
        "std_dev": round(statistics.stdev(lengths), 2) if len(lengths) > 1 else 0.0,
    }


# ---------------------------------------------------------------------------
# Run from the command line:  python analysis.py data/Emma.txt
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/Emma.txt"

    print(f"=== {path} ===\n")
    print("Top 50 words (stop words removed):")
    for i, (word, count) in enumerate(word_frequency(path), 1):
        print(f"{i:>2}. {word:<15} {count}")

    print("\nTop 30 sentence start words:")
    for i, (word, count) in enumerate(sentence_start_words(path), 1):
        print(f"{i:>2}. {word:<15} {count}")

    print("\nSentence length statistics (words per sentence):")
    for key, value in sentence_length_stats(path).items():
        print(f"  {key}: {value}")
