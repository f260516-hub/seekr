import os
import sys
import tempfile
import threading
import unittest
import urllib.request
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from seekr import Index, Query, stem  # noqa: E402
from seekr.index import decode_varints, encode_varints, levenshtein  # noqa: E402
from seekr.corpus import index_folder  # noqa: E402

DOCS = [
    ("Bread recipes", "How to bake sourdough bread at home. Bread needs flour, water, salt and a starter."),
    ("Python threading", "A thread pool runs tasks on a fixed number of worker threads. Use a pool for IO-bound work."),
    ("Gardening basics", "Water your plants in the morning. Tomatoes need full sun and regular watering."),
    ("Sourdough starter", "A starter is flour and water fermented by wild yeast. Feed it daily."),
    ("Networking", "A socket connects two programs. Set a timeout so a slow server cannot block you forever."),
    ("Pool maintenance", "Clean the swimming pool filter weekly and check the water chemistry."),
]


def build():
    idx = Index()
    for t, body in DOCS:
        idx.add(t, body, t.lower().replace(" ", "-"))
    return idx.finish()


class StemmerTests(unittest.TestCase):
    def test_porter_reference_cases(self):
        # Pairs from Porter's paper and the reference vocabulary.
        cases = {"caresses": "caress", "ponies": "poni", "cats": "cat", "feed": "feed", "agreed": "agre",
                 "plastered": "plaster", "motoring": "motor", "sing": "sing", "conflated": "conflat", "hopping": "hop",
                 "filing": "file", "happy": "happi", "relational": "relat", "conditional": "condit",
                 "rational": "ration", "digitizer": "digit", "generalization": "gener", "electrical": "electr",
                 "hopefulness": "hope", "adjustment": "adjust", "controll": "control", "roll": "roll", "running": "run"}
        for word, expected in cases.items():
            self.assertEqual(stem(word), expected, word)

    def test_inflections_share_a_stem(self):
        self.assertEqual(stem("connection"), stem("connected"))
        self.assertEqual(stem("connecting"), stem("connects"))


class EncodingTests(unittest.TestCase):
    def test_varint_roundtrip(self):
        nums = [0, 1, 127, 128, 300, 2 ** 20, 2 ** 35]
        self.assertEqual(decode_varints(encode_varints(nums)), nums)
        self.assertEqual(len(encode_varints([5])), 1)

    def test_levenshtein(self):
        self.assertEqual(levenshtein("kitten", "sitting"), 3)
        self.assertEqual(levenshtein("abc", "abc"), 0)


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.idx = build()

    def titles(self, q, k=10):
        return [r["title"] for r in self.idx.search(q, k)["results"]]

    def test_ranking_prefers_title_and_frequency(self):
        self.assertEqual(self.titles("bread")[0], "Bread recipes")
        self.assertEqual(self.titles("sourdough starter")[0], "Sourdough starter")

    def test_stemming_matches_inflections(self):
        self.assertIn("Gardening basics", self.titles("watered"))

    def test_and_semantics_then_partial_fallback(self):
        r = self.idx.search("flour water")
        self.assertFalse(r["partial"])
        self.assertEqual(set(x["title"] for x in r["results"]), {"Bread recipes", "Sourdough starter"})
        r = self.idx.search("flour socket")
        self.assertTrue(r["partial"])
        self.assertEqual(r["total"], 3)

    def test_phrase_query(self):
        self.assertEqual(self.titles('"thread pool"'), ["Python threading"])
        r = self.idx.search('"pool thread"')  # words present, but not in that order
        self.assertTrue(r["partial"])

    def test_exclusion_and_title_field_and_or(self):
        self.assertEqual(self.titles("pool -swimming"), ["Python threading"])
        self.assertEqual(self.titles("title:pool"), ["Pool maintenance"])
        self.assertEqual(set(self.titles("socket OR tomatoes")), {"Networking", "Gardening basics"})

    def test_snippet_highlights_terms(self):
        r = self.idx.search("timeout")
        self.assertIn("[[timeout]]", r["results"][0]["snippet"])

    def test_spelling_suggestion(self):
        idx = Index()
        for i in range(5):
            idx.add(f"doc {i}", "temperature sensors measure temperature")
        idx.finish()
        self.assertEqual(idx.search("temprature")["suggestion"], "temperature")
        self.assertIsNone(idx.search("temperature")["suggestion"])

    def test_query_parser(self):
        q = Query('title:fast "exact phrase here" -bad word OR other')
        self.assertEqual(len(q.groups), 2)
        g = q.groups[0]
        self.assertEqual(g["title"], [stem("fast")])
        self.assertEqual(g["phrases"], [[stem("exact"), stem("phrase"), stem("here")]])
        self.assertEqual(g["exclude"], [stem("bad")])
        self.assertEqual(q.groups[1]["terms"], [stem("other")])

    def test_save_and_load_give_identical_results(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.skr")
            self.idx.save(path)
            loaded = Index.load(path)
            for q in ["bread", '"thread pool"', "water -plants", "title:pool", "flour socket"]:
                a, b = self.idx.search(q), loaded.search(q)
                self.assertEqual([x["doc"] for x in a["results"]], [x["doc"] for x in b["results"]], q)
                self.assertEqual([x["score"] for x in a["results"]], [x["score"] for x in b["results"]], q)

    def test_bm25_idf_is_higher_for_rarer_terms(self):
        self.assertGreater(self.idx.idf(1), self.idx.idf(4))


class CorpusAndWebTests(unittest.TestCase):
    def test_index_folder_skips_binary_and_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "notes.md"), "w").write("# Meeting notes\nDiscuss the budget for spring.")
            open(os.path.join(d, "image.png"), "wb").write(b"\x89PNG")
            os.mkdir(os.path.join(d, ".git"))
            open(os.path.join(d, ".git", "config.txt"), "w").write("budget secret")
            idx = Index()
            self.assertEqual(index_folder(idx, d), 1)
            idx.finish()
            r = idx.search("budget")
            self.assertEqual(r["results"][0]["title"], "Meeting notes (notes.md)")

    def test_web_api(self):
        from http.server import ThreadingHTTPServer
        from seekr.web import make_handler
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(build()))
        t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
        try:
            port = srv.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/search?q=bread") as resp:
                data = json.loads(resp.read())
            self.assertEqual(data["results"][0]["title"], "Bread recipes")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/?q=%3Cscript%3E") as resp:
                page = resp.read().decode()
            self.assertNotIn("<script>", page)
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
