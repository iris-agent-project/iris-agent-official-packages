"""A fake of Firecrawl's v2 search, scrape and credit-usage interface.

The two operations the search package uses, as the pinned Hermes speaks
them (plugins/web/firecrawl/provider.py), and the one that proves its key,
as Firecrawl's v2 reference gives it:

    POST /v2/search             {"query": "...", "limit": 5}
    POST /v2/scrape             {"url": "https://...", "formats": ["markdown"]}
    GET  /v2/team/credit-usage  no body: the team's credits, and no name

Every request carries a key as Authorization: Bearer <key>. Any key is
taken but REFUSED_KEY; that key and none are 401. What comes back is made
from the request alone, so the same request always gets the same answer,
and nothing is contacted.

Three hosts in a scraped URL behave in their own way:

    long.example      a page of 40,000 characters
    missing.example   404, as a page the service couldn't read
    slow.example      kept for a later proof; a page like any other

It's the Firecrawl search package's own fake: its conformance.json names
it for api.firecrawl.dev. It needs nothing beside itself, so the file alone
runs, and it also serves itself over plain HTTP, for a proof on a machine:

    python3 -I fakes/firecrawl.py --port 8089 [--host 127.0.0.1]
"""
import argparse
import json
import re
import sys
from urllib.parse import urlsplit

LONG_PAGE = 40000
MOST_RESULTS = 10
DEFAULT_LIMIT = 5

# The key the fake refuses, as Firecrawl refuses a key that doesn't work.
REFUSED_KEY = "refused-key"

# What each operation is asked with: its method and its path.
_OPERATIONS = (("POST", "/v2/search"), ("POST", "/v2/scrape"), ("GET", "/v2/team/credit-usage"))

# The team's credits, as Firecrawl's reference shows them.
CREDIT_USAGE = {
    "remainingCredits": 1000,
    "planCredits": 500000,
    "billingPeriodStart": "2026-01-01T00:00:00Z",
    "billingPeriodEnd": "2026-01-31T23:59:59Z",
}

_KEY = re.compile(r"Bearer [\x21-\x7e]+")
_JSON = {"content-type": "application/json"}


def _said(status, value):
    return status, dict(_JSON), json.dumps(value, separators=(",", ":")).encode("utf-8")


def _refused(status, why):
    return _said(status, {"success": False, "error": why})


def _whole(value):
    """An integer and nothing like one: true is no number."""
    return type(value) is int


def answer(method, path, headers, body):
    """The fake's answer to one request: a status, headers and a body."""
    route = path.partition("?")[0]
    if (method, route) not in _OPERATIONS:
        return _refused(404, "not found")
    said = headers.get("authorization", "")
    if _KEY.fullmatch(said) is None or said == "Bearer " + REFUSED_KEY:
        return _refused(401, "unauthorized")
    if method == "GET":
        # A proof is a GET with no body.
        if body:
            return _refused(400, "bad request")
        return _said(200, {"success": True, "data": dict(CREDIT_USAGE)})
    try:
        asked = json.loads(body.decode("utf-8"))
    except ValueError:
        return _refused(400, "bad request")
    if not isinstance(asked, dict):
        return _refused(400, "bad request")
    if route == "/v2/search":
        return _search(asked)
    return _scrape(asked)


def _search(asked):
    query, limit = asked.get("query"), asked.get("limit", DEFAULT_LIMIT)
    if not isinstance(query, str) or not query or not _whole(limit) or limit < 1:
        return _refused(400, "bad request")
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:60] or "q"
    results = []
    for number in range(1, min(limit, MOST_RESULTS) + 1):
        results.append({
            "url": "https://example.com/%s/%d" % (slug, number),
            "title": "Result %d for %s" % (number, query),
            "description": "The fake of Firecrawl made result %d from the query: %s" % (number, query),
        })
    return _said(200, {"success": True, "data": {"web": results}})


def _scrape(asked):
    url, formats, timeout = asked.get("url"), asked.get("formats", ["markdown"]), asked.get("timeout")
    if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
        return _refused(400, "bad request")
    if not isinstance(formats, list) or not all(isinstance(name, str) for name in formats):
        return _refused(400, "bad request")
    if timeout is not None and (not _whole(timeout) or timeout < 1):
        return _refused(400, "bad request")
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return _refused(400, "bad request")
    if not host:
        return _refused(400, "bad request")
    if host == "missing.example":
        return _refused(404, "not found")

    title = "Page at " + host
    markdown = "# %s\n\nThe fake of Firecrawl made this page from its address.\n" % title
    if host == "long.example":
        line = "A line of a long page.\n"
        markdown = (markdown + line * (LONG_PAGE // len(line) + 1))[:LONG_PAGE]
    page = {"metadata": {"title": title, "sourceURL": url, "statusCode": 200}}
    if "markdown" in formats:
        page["markdown"] = markdown
    if "html" in formats:
        page["html"] = "<h1>%s</h1><p>The fake of Firecrawl made this page from its address.</p>" % title
    return _said(200, {"success": True, "data": page})


# The fake alone, over plain HTTP.


def server(host, port):
    """An HTTP server that answers every request with the fake. Port 0 asks
    for any free port; server_address says which it got."""
    import socketserver
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def __getattr__(self, name):
            # One handler for every method: the fake says what it serves.
            if name.startswith("do_"):
                return self._answer
            raise AttributeError(name)

        def _answer(self):
            headers = {name.lower(): value for name, value in self.headers.items()}
            try:
                length = int(headers.get("content-length", "0"))
            except ValueError:
                length = -1
            if length < 0:
                status, said, body = _refused(400, "bad request")
            else:
                # A request in the absolute form, as a proxy is asked, has
                # its path taken out.
                target = urlsplit(self.path)
                path = (target.path or "/") + ("?" + target.query if target.query else "")
                status, said, body = answer(self.command, path, headers, self.rfile.read(length))
            self.send_response(status)
            for name, value in said.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            self.close_connection = True

        def log_message(self, format, *args):
            # A request may hold a query or a URL: nothing is logged.
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def server_bind(self):
            # HTTPServer's own asks the name service for the host's name,
            # which takes half a minute on a machine whose name service is
            # slow. Nothing here uses the name.
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address[:2]

        def handle_error(self, request, client_address):
            # A caller that hangs up early gets no traceback written for it.
            pass

    return Server((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="fakes/firecrawl.py",
        description="Serve the fake of Firecrawl's v2 search, scrape and credit-usage interface over plain HTTP.",
    )
    parser.add_argument("--port", type=int, required=True, help="the port to listen on; 0 for any free port")
    parser.add_argument("--host", default="127.0.0.1", help="the address to listen on; 127.0.0.1 when left out")
    args = parser.parse_args(argv)
    try:
        held = server(args.host, args.port)
    except (OSError, OverflowError) as wrong:
        sys.stderr.write("The fake can't listen on %s port %d: %s\n" % (args.host, args.port, wrong))
        return 1
    sys.stdout.write("Listening on http://%s:%d\n" % held.server_address[:2])
    sys.stdout.flush()
    try:
        held.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        held.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
