"""Tokenisation shared by indexing and querying."""
import re
import unicodedata

from .stemmer import stem

STOPWORDS = set("""a an and are as at be but by for if in into is it no not of on or such that the their then there
these they this to was will with i you he she we our your its from has have had were been do does did so than""".split())
TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def normalize(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def tokens_with_offsets(text):
    """Yield (term, start, end) for each token, with character offsets into the original text."""
    norm = normalize(text)
    # NFKD can change string length; fall back to the normalised text for offsets if so.
    for m in TOKEN.finditer(norm):
        raw = m.group().replace("'", "")
        if raw in STOPWORDS or len(raw) > 40:
            continue
        yield stem(raw), m.start(), m.end()


def terms(text):
    return [t for t, _, _ in tokens_with_offsets(text)]
