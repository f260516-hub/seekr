# seekr

**A search engine built from first principles in pure Python:** tokeniser, Porter stemmer, positional inverted index with compressed postings, BM25F ranking, phrase and boolean queries, spelling suggestions, highlighted snippets, and a web UI. No libraries.

```bash
python -m seekr demo          # indexes Python's standard library documentation, then serves http://127.0.0.1:8080
```

The demo indexes the docstrings of every public module, class, function and method in your Python installation, about 6,000 documents in under 3 seconds, and answers queries in 1 to 3 ms:

```
$ python -m seekr search stdlib.skr "read json file" -k 1
1 results in 1.87 ms

1. json.load(fp, *, cls=None, object_hook=None, ...)  [12.46]
   Deserialize ``fp`` (a ``.read()``-supporting file-like object containing a JSON document) to a Python object…

$ python -m seekr search stdlib.skr "tempfle"
did you mean: tempfile
```

Point it at your own notes or code instead:

```bash
python -m seekr index ~/notes -o notes.skr
python -m seekr search notes.skr 'title:budget "next quarter" -draft'
python -m seekr serve notes.skr
```

## How it works

| Part | File | Details |
|---|---|---|
| Text pipeline | `seekr/text.py`, `seekr/stemmer.py` | Unicode normalisation (accents stripped), tokenising with character offsets, stopwords, and the **Porter stemmer implemented from the 1980 paper** so "connected", "connecting" and "connection" match |
| Inverted index | `seekr/index.py` | Positional postings per term; title field indexed separately |
| Compression | `encode_varints` | Postings stored as doc-ID gaps, term frequencies and position gaps in LEB128 variable-length integers; decoded lazily per query with an LRU-style cache |
| Ranking | `Index.score` | **BM25** (k1 = 1.2, b = 0.75) over body and title fields with a title boost (BM25F-style), document-length normalisation, and IDF |
| Queries | `Query` | Implicit AND, `"exact phrases"` checked against positions, `-exclude`, `title:word`, `a OR b`; if no document has every word it falls back to ranked partial matches and says so |
| Spelling | `Index.suggest` | Edit-distance search over the vocabulary of surface words, weighted by frequency: "Did you mean…" |
| Snippets | `Index.snippet` | Picks the window covering the most distinct query terms and highlights them |
| Storage | `save` / `load` | One binary file: magic number, JSON header (documents, vocabulary offsets) and the postings blob |
| Web UI | `seekr/web.py` | Search page and a JSON API (`/api/search?q=`); output is HTML-escaped |

## Tests

`python -m unittest discover -s tests` runs 16 tests: Porter stemmer against reference cases from the paper, varint and edit-distance correctness, ranking (title and frequency), stemming, AND semantics with partial fallback, phrase queries (and that word order matters), exclusion, title-field and OR queries, snippet highlighting, spelling suggestions, the query parser, **save/load producing identical rankings and scores**, IDF ordering, folder indexing that skips hidden folders and binary files, and the web API, including an HTML-injection check (which caught a real bug during development).

## Built with AI

This project was built openly with AI.

- **Aoun** chose the project, set the goals (a real search engine with ranking, compression and a UI, no libraries) and directs the work.
- **Claude** (Anthropic's AI assistant) wrote the code, the tests and this README.
- Tests run on every push with GitHub Actions.

## License

MIT
