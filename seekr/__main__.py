"""seekr command line.

    python -m seekr demo                         build an index of Python's standard library docs and serve it
    python -m seekr index FOLDER -o my.skr       index a folder of text, markdown and code files
    python -m seekr search my.skr "query"        search from the terminal
    python -m seekr serve my.skr                 web UI at http://127.0.0.1:8080
"""
import argparse
import os
import re
import sys
import time

from . import Index
from .corpus import index_folder, index_stdlib
from .web import serve


def main(argv=None):
    ap = argparse.ArgumentParser(prog="seekr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index"); p.add_argument("folder"); p.add_argument("-o", "--out", default="index.skr")
    p = sub.add_parser("stdlib"); p.add_argument("-o", "--out", default="stdlib.skr")
    p = sub.add_parser("search"); p.add_argument("index"); p.add_argument("query"); p.add_argument("-k", type=int, default=10)
    p = sub.add_parser("serve"); p.add_argument("index"); p.add_argument("-p", "--port", type=int, default=8080)
    p = sub.add_parser("demo"); p.add_argument("-p", "--port", type=int, default=8080)
    a = ap.parse_args(argv)

    if a.cmd in ("index", "stdlib", "demo"):
        t = time.time()
        idx = Index()
        n = index_folder(idx, a.folder) if a.cmd == "index" else index_stdlib(idx, verbose=True)
        idx.finish()
        out = getattr(a, "out", "stdlib.skr")
        idx.save(out)
        size = os.path.getsize(out)
        print(f"indexed {n:,} documents, {len(idx.postings):,} terms in {time.time() - t:.1f} s -> {out} ({size / 1e6:.1f} MB)")
        if a.cmd == "demo":
            serve(Index.load(out), a.port)
    elif a.cmd == "search":
        idx = Index.load(a.index)
        r = idx.search(a.query, a.k)
        if r["suggestion"]:
            print(f"did you mean: {r['suggestion']}")
        print(f"{r['total']} results in {r['ms']} ms" + (" (partial matches)" if r["partial"] else ""))
        for i, hit in enumerate(r["results"], 1):
            snip = re.sub(r"\[\[(.*?)\]\]", "\033[1;33m\\1\033[0m" if sys.stdout.isatty() else "\\1", hit["snippet"])
            print(f"\n{i}. {hit['title']}  [{hit['score']}]\n   {snip}")
    elif a.cmd == "serve":
        serve(Index.load(a.index), a.port)


if __name__ == "__main__":
    main()
