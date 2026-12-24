"""A small search page served with the standard library's HTTP server."""
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
body{{font-family:system-ui,sans-serif;max-width:760px;margin:0 auto;padding:1.5rem;color:#1f2328;background:#fff}}
@media (prefers-color-scheme:dark){{body{{background:#0d1117;color:#e6edf3}} input{{background:#161b22;color:#e6edf3}} .path{{color:#7ee787!important}}}}
h1{{margin:.2rem 0 1rem}} h1 a{{color:inherit;text-decoration:none}} form{{display:flex;gap:.5rem}}
input{{flex:1;font-size:1.1rem;padding:.6rem .8rem;border:1px solid #8b949e;border-radius:8px}} button{{font-size:1rem;padding:.6rem 1rem;border-radius:8px;border:0;background:#2f81f7;color:#fff}}
.meta{{color:#8b949e;font-size:.9rem;margin:.8rem 0}} .r{{margin:1.2rem 0}} .r h3{{margin:0;font-size:1.05rem}} .path{{color:#1a7f37;font-size:.85rem}}
.snip{{margin:.2rem 0;line-height:1.45}} mark{{background:#fff8c5;color:#1f2328;border-radius:2px;padding:0 1px}} .help code{{background:#8b949e22;padding:1px 4px;border-radius:4px}}
</style></head><body><h1><a href="/">seekr</a></h1>
<form><input name="q" value="{q}" autofocus placeholder="Search {n} documents"><button>Search</button></form>{body}</body></html>"""

HELP = """<div class="help meta"><p>Try <code>read json file</code>, <code>"thread pool"</code>, <code>title:socket timeout</code>,
<code>sort -reverse</code>, <code>queue OR stack</code>, or a typo like <code>tempfle</code>.</p></div>"""


def render_snippet(s):
    return html.escape(s).replace("[[", "<mark>").replace("]]", "</mark>")


def make_handler(index):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlsplit(self.path)
            q = parse_qs(u.query).get("q", [""])[0]
            if u.path == "/api/search":
                body = json.dumps(index.search(q, k=20)).encode()
                return self._send(body, "application/json")
            if u.path != "/":
                return self._send(b"not found", "text/plain", 404)
            parts = []
            if q.strip():
                r = index.search(q, k=20)
                if r["suggestion"]:
                    parts.append(f'<p class="meta">Did you mean <a href="/?q={html.escape(r["suggestion"])}">{html.escape(r["suggestion"])}</a>?</p>')
                note = " (no document has every word, showing partial matches)" if r["partial"] and r["total"] else ""
                parts.append(f'<p class="meta">{r["total"]} results in {r["ms"]} ms{note}</p>')
                for hit in r["results"]:
                    parts.append(f'<div class="r"><h3>{html.escape(hit["title"])}</h3><div class="path">{html.escape(hit["path"])} · score {hit["score"]}</div>'
                                 f'<p class="snip">{render_snippet(hit["snippet"])}</p></div>')
            else:
                parts.append(HELP)
            page = PAGE.format(title=html.escape(f"{q} - seekr") if q else "seekr", q=html.escape(q), n=f"{len(index.docs):,}", body="".join(parts))
            self._send(page.encode(), "text/html; charset=utf-8")

        def _send(self, body, ctype, status=200):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler


def serve(index, port=8080):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(index))
    print(f"seekr: searching {len(index.docs):,} documents at http://127.0.0.1:{port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
