"""The Firecrawl search package: its manifest and its conformance run, and
its program, started in a view like a worker's, behind the SDK's stand-in
broker and the package's own fake of Firecrawl."""
import json
import os
import unittest

from my_agent_sdk import _schema
from my_agent_sdk_dev import conformance
from my_agent_sdk_dev import folder
from tests import support as base

SEARCH = base.package("firecrawl-search")
FIRECRAWL = base.own_fake(SEARCH, "fakes/firecrawl.py")
QUERY = "iris flowers in spring"


def said(status, value):
    body = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
    return status, {"content-type": "application/json"}, body


@base.starts_a_program
class Search(unittest.TestCase):
    def start(self, fake=None):
        """The program, with the package's fake or one of the test's own
        behind the broker. Every request the fake got is kept."""
        self.asked = []

        def keeps(method, path, headers, body):
            self.asked.append((method, path, json.loads(body.decode("utf-8"))))
            return (fake or FIRECRAWL)(method, path, headers, body)

        self.started = base.Started(self, SEARCH, {"api.firecrawl.dev": keeps})
        return self.started

    def results(self, arguments):
        result = self.started.call("web_search", arguments)
        self.assertIs(result["isError"], False, result)
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]["results"]

    def pages(self, urls):
        result = self.started.call("web_extract", {"urls": urls})
        self.assertIs(result["isError"], False, result)
        return result["structuredContent"]["pages"]

    def failure(self, tool, arguments):
        """The code a call fails with: the whole of its answer."""
        result = self.started.call(tool, arguments)
        self.assertIs(result["isError"], True, result)
        self.assertNotIn("structuredContent", result)
        (content,) = result["content"]
        return content["text"]

    def fits(self, tool, value):
        entry, = [one for one in base.declared(SEARCH)["tools"] if one["name"] == tool]
        self.assertIsNone(_schema.check(entry["output"], value))


class WebSearch(Search):
    def test_it_asks_firecrawl_and_gives_back_each_result(self):
        self.start()
        results = self.results({"query": QUERY, "limit": 3})
        self.assertEqual(self.asked, [("POST", "/v2/search", {"query": QUERY, "limit": 3})])
        self.assertEqual(results, [
            {"title": "Result %d for %s" % (number, QUERY), "url": "https://example.com/iris-flowers-in-spring/%d" % number,
             "description": "The fake of Firecrawl made result %d from the query: %s" % (number, QUERY)}
            for number in (1, 2, 3)])
        self.assertEqual([(one.method, one.host, one.path, one.declared) for one in self.started.broker.seen],
                         [("POST", "api.firecrawl.dev", "/v2/search", True)])

    def test_the_limit_is_5_when_left_out(self):
        self.start()
        self.assertEqual(len(self.results({"query": QUERY})), 5)
        self.assertEqual(self.asked[0][2], {"query": QUERY, "limit": 5})
        self.assertEqual(len(self.results({"query": QUERY, "limit": 10})), 10)

    def test_every_result_is_cut_to_the_bounds_of_the_output_schema(self):
        self.start()
        results = self.results({"query": "q" * 500, "limit": 10})
        self.assertEqual([len(one["title"]) for one in results], [300] * 10)
        self.fits("web_search", {"results": results})

        long = {"title": "t" * 5000, "url": "https://example.com/" + "u" * 5000, "description": "d" * 5000}
        self.start(lambda *asked: said(200, {"success": True, "data": {"web": [long] * 40}}))
        results = self.results({"query": QUERY, "limit": 10})
        self.assertEqual([(len(one["title"]), len(one["url"]), len(one["description"])) for one in results], [(300, 2000, 1000)] * 10)
        self.fits("web_search", {"results": results})
        # No more than was asked for, whatever the service sends.
        self.assertEqual(len(self.results({"query": QUERY, "limit": 2})), 2)

    def test_it_reads_the_other_shapes_the_service_answers_in(self):
        one = {"title": "A", "url": "https://example.com/a", "description": "About a."}
        for data, expected in (
            ({"results": [one]}, [one]),
            ({"web": [], "results": [one]}, [one]),
            ({"web": [one, "text", None, 5]}, [one]),
            ({"web": [{"url": "https://example.com/a"}]}, [{"title": "", "url": "https://example.com/a", "description": ""}]),
            ({"web": [{"title": 5, "url": None, "description": ["d"], "more": "kept out"}]}, [{"title": "", "url": "", "description": ""}]),
            ({}, []),
            ({"web": None}, []),
        ):
            with self.subTest(data=data):
                self.start(lambda *asked: said(200, {"success": True, "data": data}))
                self.assertEqual(self.results({"query": QUERY}), expected)

    def test_a_refusal_by_the_service_is_a_code(self):
        def by_limit(method, path, headers, body):
            # The status asked for, by the limit: 1 is 401, and so on.
            return said(statuses[json.loads(body.decode("utf-8"))["limit"] - 1], {"success": False, "error": "a reason, in words"})

        statuses = [401, 403, 402, 429, 500, 503, 404, 400, 418, 201]
        codes = ["key-refused", "key-refused", "out-of-credit", "rate-limited", "service-failed", "service-failed",
                 "service-refused", "service-refused", "service-refused", "service-refused"]
        self.start(by_limit)
        got = [self.failure("web_search", {"query": QUERY, "limit": limit}) for limit in range(1, 11)]
        self.assertEqual(got, codes)

    def test_an_answer_that_isnt_the_json_expected_is_a_code(self):
        for body in (b"<html>busy</html>", b"", b"\xff", b"[]", b'"text"', b'{"success": true}', b'{"data": []}',
                     b'{"data": {"web": "text"}}', b'{"data": {"web": {"0": {}}}}'):
            with self.subTest(body=body):
                self.start(lambda *asked: said(200, body))
                self.assertEqual(self.failure("web_search", {"query": QUERY}), "bad-answer")

    def test_an_unreachable_far_side_is_a_code_and_the_program_goes_on(self):
        started = self.start()
        started.broker.down = True
        self.assertEqual(self.failure("web_search", {"query": QUERY}), "unreachable")
        self.assertEqual(self.failure("web_extract", {"urls": ["https://example.com/a"]}), "unreachable")
        started.broker.down = False
        self.assertEqual(len(self.results({"query": QUERY})), 5)
        self.assertEqual(self.asked, [("POST", "/v2/search", {"query": QUERY, "limit": 5})])


class WebExtract(Search):
    def test_it_asks_firecrawl_for_each_page_as_markdown(self):
        self.start()
        pages = self.pages(["https://example.com/a", "http://example.org/b?c=d"])
        self.assertEqual(self.asked, [
            ("POST", "/v2/scrape", {"url": "https://example.com/a", "formats": ["markdown"]}),
            ("POST", "/v2/scrape", {"url": "http://example.org/b?c=d", "formats": ["markdown"]}),
        ])
        # A page read has no error field (version 1.0.1).
        self.assertEqual([sorted(page) for page in pages], [["content", "cut", "title", "url"]] * 2)
        self.assertEqual([(page["url"], page["title"], page["cut"]) for page in pages], [
            ("https://example.com/a", "Page at example.com", False),
            ("http://example.org/b?c=d", "Page at example.org", False),
        ])
        self.assertTrue(pages[0]["content"].startswith("# Page at example.com\n"))
        self.fits("web_extract", {"pages": pages})

    def test_a_long_page_is_cut_at_15000_characters_and_says_so(self):
        self.start()
        (page,) = self.pages(["https://long.example/page"])
        self.assertEqual((len(page["content"]), page["cut"], "error" in page), (15000, True, False))
        self.fits("web_extract", {"pages": [page]})
        for length, cut in ((14999, False), (15000, False), (15001, True)):
            with self.subTest(length=length):
                self.start(lambda *asked: said(200, {"success": True, "data": {"markdown": "m" * length, "metadata": {}}}))
                (page,) = self.pages(["https://example.com/a"])
                self.assertEqual((len(page["content"]), page["cut"]), (min(length, 15000), cut))

    def test_a_page_that_cant_be_read_has_a_code_and_no_content(self):
        self.start()
        pages = self.pages(["https://missing.example/page", "example.com/no-scheme", "https://example.com/a", "ftp://example.com/a"])
        self.assertEqual([(page["url"], page["error"], page["content"], page["title"], page["cut"]) for page in pages[:2]], [
            ("https://missing.example/page", "not-found", "", "", False),
            ("example.com/no-scheme", "bad-url", "", "", False),
        ])
        self.assertEqual([page.get("error") for page in pages], ["not-found", "bad-url", None, "bad-url"])
        # A URL that isn't one makes no request.
        self.assertEqual([asked[2]["url"] for asked in self.asked], ["https://missing.example/page", "https://example.com/a"])
        self.fits("web_extract", {"pages": pages})

    def test_a_refusal_for_a_page_is_that_pages_code(self):
        def by_url(method, path, headers, body):
            status = int(json.loads(body.decode("utf-8"))["url"].rsplit("/", 1)[1])
            return said(status, {"success": False, "error": "a reason, in words"})

        statuses = [401, 403, 402, 404, 429, 500, 502, 400, 418]
        codes = ["key-refused", "key-refused", "out-of-credit", "not-found", "rate-limited", "service-failed",
                 "service-failed", "service-refused", "service-refused"]
        self.start(by_url)
        got = []
        for start in (0, 5):
            got += [page["error"] for page in self.pages(["https://example.com/%d" % status for status in statuses[start:start + 5]])]
        self.assertEqual(got, codes)

    def test_an_answer_that_isnt_a_page_is_that_pages_code(self):
        for body, code in (
            (b"<html>busy</html>", "bad-answer"),
            (b"[]", "bad-answer"),
            (b'{"success": false, "error": "blocked"}', "service-refused"),
            (b'{"success": false, "data": {"markdown": "kept out"}}', "service-refused"),
            (b'{"success": true}', "bad-answer"),
            (b'{"success": true, "data": "text"}', "bad-answer"),
        ):
            with self.subTest(body=body):
                self.start(lambda *asked: said(200, body))
                self.assertEqual(self.pages(["https://example.com/a"]),
                                 [{"url": "https://example.com/a", "title": "", "content": "", "cut": False, "error": code}])

    def test_a_page_with_parts_missing_is_still_a_page(self):
        for data, title, content in (
            ({"markdown": "text"}, "", "text"),
            ({"markdown": "text", "metadata": "none"}, "", "text"),
            ({"markdown": "text", "metadata": {"title": ["t"]}}, "", "text"),
            ({"markdown": "text", "metadata": {"title": "t" * 400}}, "t" * 300, "text"),
            ({"metadata": {"title": "Empty"}}, "Empty", ""),
            ({"markdown": None, "html": "<p>kept out</p>"}, "", ""),
        ):
            with self.subTest(data=data):
                self.start(lambda *asked: said(200, {"success": True, "data": data}))
                self.assertEqual(self.pages(["https://example.com/a"]),
                                 [{"url": "https://example.com/a", "title": title, "content": content, "cut": False}])


class TheLog(Search):
    def test_it_logs_codes_and_counts_and_never_what_it_was_given(self):
        started = self.start()
        self.results({"query": QUERY, "limit": 3})
        self.pages(["https://long.example/secret-page", "https://missing.example/secret-page", "secret-page"])
        started.broker.down = True
        self.failure("web_search", {"query": QUERY})
        self.failure("web_search", {"query": ""})
        logged = started.logged()
        events = [json.loads(line) for line in logged.splitlines()]
        for line in logged.splitlines():
            self.assertTrue(conformance.log_line(line.encode("utf-8")), line)
        self.assertEqual([event["code"] for event in events], [
            "search.answered", "tool.answered", "extract.answered", "tool.answered", "tool.failed", "tool.bad-input"])
        self.assertEqual(events[0]["counts"], {"results": 3})
        self.assertEqual(events[2]["counts"], {"pages": 3, "failed": 2})
        for kept_out in ("spring", "flowers", "secret", "example", "http"):
            self.assertNotIn(kept_out, logged)


class AsDeclared(unittest.TestCase):
    """The package as far as any Python reads it."""

    def test_the_validator_takes_it_and_it_provides_search(self):
        verdict = folder.take(SEARCH)
        self.assertEqual({name: verdict[name] for name in ("ok", "id", "kind")}, {"ok": True, "id": "firecrawl-search", "kind": "service"})
        declared = base.declared(SEARCH)
        self.assertEqual(declared["provides"], "search")
        self.assertEqual(declared["program"], {"form": "python"})
        proof = "/v2/team/credit-usage"
        self.assertEqual(declared["reaches"], [{"host": "api.firecrawl.dev", "paths": [
            {"path": "/v2/search", "methods": ["POST"]}, {"path": "/v2/scrape", "methods": ["POST"]}, {"path": proof, "methods": ["GET"]}]}])
        self.assertEqual([(one["requires"], one["kind"]) for one in declared["requirements"]], [("credential", "key")])
        key = declared["requirements"][0]
        self.assertEqual((key["properties"], key["account"], key["proof"]), (["key"], "none", {"path": proof}))
        for tool in declared["tools"]:
            self.assertEqual((tool["effect"], tool["requirements"]), ("read", ["firecrawl"]))
            self.assertGreaterEqual(tool["budget"], 1)
        self.assertEqual([tool["name"] for tool in declared["tools"]], ["web_search", "web_extract"])

    def test_its_folder_holds_its_manifest_its_program_and_what_the_run_needs(self):
        verdict = folder.take(SEARCH)
        self.assertTrue(verdict["ok"], verdict)
        held = sorted(os.path.relpath(os.path.join(top, name), SEARCH) for top, _, names in os.walk(SEARCH)
                      if "__pycache__" not in top for name in names)
        self.assertEqual(held, ["conformance.json", "fakes/firecrawl.py", "manifest.json", "program/main.py"])


@base.starts_a_program
class TheConformanceRun(unittest.TestCase):
    def test_it_passes(self):
        report = conformance.check(SEARCH)
        self.assertTrue(report["ok"], report)
        self.assertEqual([line["step"] for line in report["steps"]], list(conformance.STEPS))
        expected = {"broker": "api.firecrawl.dev", "tools": "web_search, web_extract", "valid-input": "6 calls",
                    "malformed-input": "6 calls", "budget": "web_search 10, web_extract 10", "unreachable": "2 calls"}
        for name, names in expected.items():
            self.assertEqual(base.step(report, name)["names"], names, name)


if __name__ == "__main__":
    unittest.main()
