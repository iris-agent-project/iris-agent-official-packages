"""The Firecrawl search package's own fake of Firecrawl's v2 search, scrape
and credit-usage interface, by itself and serving itself over plain HTTP."""
import http.client
import json
import subprocess
import sys
import threading
import unittest

from tests import support

FOLDER = support.package("firecrawl-search")
FILE = "fakes/firecrawl.py"
firecrawl = support.fake_module(FOLDER, FILE)

KEY = {"authorization": "Bearer any-key", "content-type": "application/json"}


def ask(path, body, headers=KEY, method="POST"):
    """The fake's answer: its status and its body read as JSON."""
    data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    status, said, content = firecrawl.answer(method, path, headers, data)
    assert said == {"content-type": "application/json"}, said
    assert isinstance(content, bytes)
    return status, json.loads(content.decode("utf-8"))


class Search(unittest.TestCase):
    def test_it_answers_as_many_results_as_the_limit(self):
        status, said = ask("/v2/search", {"query": "iris flowers", "limit": 3})
        self.assertEqual(status, 200)
        self.assertIs(said["success"], True)
        results = said["data"]["web"]
        self.assertEqual(len(results), 3)
        for number, result in enumerate(results, 1):
            self.assertEqual(sorted(result), ["description", "title", "url"])
            self.assertEqual(result["url"], "https://example.com/iris-flowers/%d" % number)
            self.assertIn("iris flowers", result["title"])
            self.assertIn("iris flowers", result["description"])

    def test_the_limit_is_5_when_left_out_and_never_more_than_10(self):
        self.assertEqual(len(ask("/v2/search", {"query": "q"})[1]["data"]["web"]), 5)
        self.assertEqual(len(ask("/v2/search", {"query": "q", "limit": 10})[1]["data"]["web"]), 10)
        self.assertEqual(len(ask("/v2/search", {"query": "q", "limit": 400})[1]["data"]["web"]), 10)

    def test_the_same_request_gets_the_same_answer(self):
        asked = {"query": "iris flowers", "limit": 4}
        self.assertEqual(ask("/v2/search", asked), ask("/v2/search", asked))
        self.assertNotEqual(ask("/v2/search", asked), ask("/v2/search", dict(asked, query="roses")))

    def test_a_query_string_changes_nothing(self):
        self.assertEqual(ask("/v2/search?origin=test", {"query": "q"}), ask("/v2/search", {"query": "q"}))


class Scrape(unittest.TestCase):
    def test_it_answers_a_page_made_from_the_url(self):
        status, said = ask("/v2/scrape", {"url": "https://example.com/a", "formats": ["markdown"]})
        self.assertEqual(status, 200)
        self.assertIs(said["success"], True)
        page = said["data"]
        self.assertEqual(sorted(page), ["markdown", "metadata"])
        self.assertTrue(page["markdown"].startswith("# Page at example.com\n"))
        self.assertEqual(page["metadata"], {"title": "Page at example.com", "sourceURL": "https://example.com/a", "statusCode": 200})

    def test_it_answers_the_formats_asked_for(self):
        url = "https://example.com/a"
        self.assertIn("markdown", ask("/v2/scrape", {"url": url})[1]["data"])
        both = ask("/v2/scrape", {"url": url, "formats": ["markdown", "html"], "timeout": 60000})[1]["data"]
        self.assertTrue(both["html"].startswith("<h1>Page at example.com</h1>"))
        self.assertEqual(sorted(ask("/v2/scrape", {"url": url, "formats": ["html"]})[1]["data"]), ["html", "metadata"])

    def test_a_long_page_is_40000_characters(self):
        page = ask("/v2/scrape", {"url": "https://long.example/page", "formats": ["markdown"]})[1]["data"]
        self.assertEqual(len(page["markdown"]), 40000)
        self.assertEqual(firecrawl.LONG_PAGE, 40000)

    def test_a_missing_page_is_404(self):
        self.assertEqual(
            ask("/v2/scrape", {"url": "https://missing.example/page", "formats": ["markdown"]}),
            (404, {"success": False, "error": "not found"}))

    def test_a_slow_page_is_a_page_like_any_other(self):
        status, said = ask("/v2/scrape", {"url": "https://slow.example/page", "formats": ["markdown"]})
        self.assertEqual((status, said["data"]["metadata"]["title"]), (200, "Page at slow.example"))

    def test_the_host_decides_whatever_its_case(self):
        self.assertEqual(ask("/v2/scrape", {"url": "HTTPS://MISSING.example/page"})[0], 404)


class CreditUsage(unittest.TestCase):
    """GET /v2/team/credit-usage, which the search package declares as its
    key's proof: the team's credits as Firecrawl's v2 reference gives them,
    and no name."""

    def test_it_answers_the_teams_credits(self):
        status, said = ask("/v2/team/credit-usage", b"", method="GET")
        self.assertEqual(status, 200)
        self.assertEqual(said, {"success": True, "data": {
            "remainingCredits": 1000, "planCredits": 500000,
            "billingPeriodStart": "2026-01-01T00:00:00Z", "billingPeriodEnd": "2026-01-31T23:59:59Z"}})
        self.assertNotIn("@", json.dumps(said))

    def test_a_refused_key_and_no_key_are_401(self):
        for headers in ({}, {"authorization": "Bearer refused-key"}, {"authorization": "Bearer "}):
            with self.subTest(headers=headers):
                self.assertEqual(ask("/v2/team/credit-usage", b"", headers=headers, method="GET"),
                                 (401, {"success": False, "error": "unauthorized"}))

    def test_a_proof_with_a_body_is_400(self):
        self.assertEqual(ask("/v2/team/credit-usage", {}, method="GET"), (400, {"success": False, "error": "bad request"}))

    def test_a_query_string_changes_nothing(self):
        self.assertEqual(ask("/v2/team/credit-usage?x=1", b"", method="GET"), ask("/v2/team/credit-usage", b"", method="GET"))


class Refusals(unittest.TestCase):
    def test_no_key_is_401(self):
        asked = json.dumps({"query": "q"}).encode("utf-8")
        for headers in ({}, {"authorization": ""}, {"authorization": "Bearer "}, {"authorization": "Basic abc"},
                        {"authorization": "any-key"}):
            with self.subTest(headers=headers):
                status, _, content = firecrawl.answer("POST", "/v2/search", headers, asked)
                self.assertEqual((status, json.loads(content.decode("utf-8"))["success"]), (401, False))
        self.assertEqual(ask("/v2/scrape", {"url": "https://example.com/a"}, headers={})[0], 401)

    def test_the_refused_key_is_401_on_every_operation(self):
        refused = {"authorization": "Bearer " + firecrawl.REFUSED_KEY, "content-type": "application/json"}
        self.assertEqual(firecrawl.REFUSED_KEY, "refused-key")
        self.assertEqual(ask("/v2/search", {"query": "q"}, headers=refused), (401, {"success": False, "error": "unauthorized"}))
        self.assertEqual(ask("/v2/scrape", {"url": "https://example.com/a"}, headers=refused)[0], 401)
        self.assertEqual(ask("/v2/team/credit-usage", b"", headers=refused, method="GET")[0], 401)
        # A key that only starts as the refused one does is taken.
        self.assertEqual(ask("/v2/search", {"query": "q"}, headers=dict(refused, authorization="Bearer refused-key2"))[0], 200)

    def test_a_body_the_operation_doesnt_take_is_400(self):
        refused = (400, {"success": False, "error": "bad request"})
        for path, body in (
            ("/v2/search", b""),
            ("/v2/search", b"not json"),
            ("/v2/search", b"\xff\xfe"),
            ("/v2/search", []),
            ("/v2/search", {}),
            ("/v2/search", {"query": ""}),
            ("/v2/search", {"query": 5}),
            ("/v2/search", {"query": "q", "limit": "3"}),
            ("/v2/search", {"query": "q", "limit": 0}),
            ("/v2/search", {"query": "q", "limit": True}),
            ("/v2/search", {"query": "q", "limit": 2.5}),
            ("/v2/scrape", {}),
            ("/v2/scrape", {"url": 5}),
            ("/v2/scrape", {"url": "example.com/a"}),
            ("/v2/scrape", {"url": "ftp://example.com/a"}),
            ("/v2/scrape", {"url": "https://"}),
            ("/v2/scrape", {"url": "https://example.com/a", "formats": "markdown"}),
            ("/v2/scrape", {"url": "https://example.com/a", "formats": [1]}),
            ("/v2/scrape", {"url": "https://example.com/a", "timeout": "soon"}),
        ):
            with self.subTest(path=path, body=body):
                self.assertEqual(ask(path, body), refused)

    def test_another_path_or_method_is_404(self):
        asked = {"query": "q"}
        for method, path in (("POST", "/v1/search"), ("POST", "/v2/crawl"), ("POST", "/"), ("POST", "/v2/search/"),
                             ("GET", "/v2/search"), ("PUT", "/v2/scrape"), ("DELETE", "/v2/scrape"),
                             ("POST", "/v2/team/credit-usage"), ("GET", "/v2/team/credit-usage/"), ("GET", "/v2/team")):
            with self.subTest(method=method, path=path):
                self.assertEqual(ask(path, asked, method=method), (404, {"success": False, "error": "not found"}))


class Alone(unittest.TestCase):
    """python3 -I fakes/firecrawl.py, as a proof on a machine runs it."""

    def serve(self, *more):
        command = [sys.executable, "-I", "-B", FILE, "--port", "0"] + list(more)
        served = subprocess.Popen(command, cwd=FOLDER, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (served.kill(), served.wait(), served.stdout.close(), served.stderr.close()))
        # A fake that never says it listens fails the test and never holds it.
        watchdog = threading.Timer(30, served.kill)
        watchdog.daemon = True
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        line = served.stdout.readline().decode("utf-8")
        if not line:
            # It ended, or the watchdog ended it: what it wrote says why.
            served.wait()
            self.fail("the fake said nothing and ended with %r: %s" % (served.returncode, served.stderr.read().decode("utf-8", "replace")))
        self.assertTrue(line.startswith("Listening on http://127.0.0.1:"), line)
        self.assertTrue(line.endswith("\n"))
        return served, int(line.strip().rsplit(":", 1)[1])

    def request(self, port, method, path, body, headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers)
            answer = connection.getresponse()
            return answer.status, answer.getheader("Content-Type"), json.loads(answer.read().decode("utf-8"))
        finally:
            connection.close()

    def test_it_says_where_it_listens_and_answers_a_request(self):
        served, port = self.serve()
        asked = json.dumps({"query": "iris flowers", "limit": 2}).encode("utf-8")
        status, kind, said = self.request(
            port, "POST", "/v2/search", asked, {"Authorization": "Bearer a-key", "Content-Type": "application/json"})
        self.assertEqual((status, kind), (200, "application/json"))
        self.assertEqual(said, ask("/v2/search", {"query": "iris flowers", "limit": 2})[1])
        # No key, another path, and a request in the form a proxy is asked in.
        self.assertEqual(self.request(port, "POST", "/v2/search", asked, {})[0], 401)
        self.assertEqual(self.request(port, "GET", "/v2/search", None, {"Authorization": "Bearer a-key"})[0], 404)
        self.assertEqual(self.request(
            port, "POST", "http://api.firecrawl.dev/v2/scrape", json.dumps({"url": "https://missing.example/"}).encode("utf-8"),
            {"Authorization": "Bearer a-key"})[0], 404)
        self.assertIsNone(served.poll())

    def test_it_takes_the_address_to_listen_on(self):
        _, port = self.serve("--host", "127.0.0.1")
        self.assertEqual(self.request(port, "POST", "/v2/search", b"{}", {"Authorization": "Bearer a-key"})[0], 400)

    def test_it_needs_a_port(self):
        done = subprocess.run([sys.executable, "-I", "-B", FILE], cwd=FOLDER,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (2, b""))


class NoNameService(unittest.TestCase):
    """Its server doesn't ask the name service for its host's name. Python's
    own HTTP server does at every start, and where the name service is slow
    that is half a minute at each start of the fake."""

    def test_it_doesnt_ask_for_its_hosts_name(self):
        import socket

        asked = []
        real = socket.getfqdn
        socket.getfqdn = lambda *given: asked.append(given) or "a-name"
        try:
            held = firecrawl.server("127.0.0.1", 0)
            self.assertEqual((held.server_name, held.server_port), held.server_address[:2])
            held.server_close()
        finally:
            socket.getfqdn = real
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
