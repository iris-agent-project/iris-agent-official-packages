"""The Google package: its conformance run, and its program, started in a
view like a worker's, behind the SDK's stand-in broker and the package's own
fakes of Google Calendar and Google Tasks, for the edges its conformance run
doesn't reach."""
import json
import os
import unittest
from urllib.parse import parse_qs, urlsplit

from my_agent_sdk import _schema
from my_agent_sdk_dev import conformance
from tests import support as base

GOOGLE = base.package("google")
CALENDAR_FAKE = base.own_fake(GOOGLE, "fakes/calendar.py")
TASKS_FAKE = base.own_fake(GOOGLE, "fakes/tasks.py")
CALENDAR, TASKS = "www.googleapis.com", "tasks.googleapis.com"
WEEK = {"from": "2026-11-23T00:00:00-05:00", "until": "2026-11-30T00:00:00-05:00"}
MILK = "ZmFrZS10YXNrLW1pbGswMQ"


def google_said(status, reason):
    """A refusal in the form Google's references give."""
    body = {"error": {"errors": [{"domain": "global", "reason": reason, "message": "A reason, in words."}],
                      "code": status, "message": "A reason, in words."}}
    return status, {"content-type": "application/json; charset=UTF-8"}, json.dumps(body).encode("utf-8")


class Scopes(unittest.TestCase):
    """Each need's scopes, as Google's Calendar and Tasks pages name them."""

    def test_each_need_lists_googles_scopes_in_its_own_words(self):
        declared = base.declared(GOOGLE)
        got = [(need["id"], scope["id"], scope["line"]) for need in declared["needs"] for scope in need["scopes"]]
        auth = "https://www.googleapis.com/auth/"
        self.assertEqual(got, [
            ("calendar", auth + "calendar.events.readonly", "View events on all your calendars"),
            ("calendar", auth + "calendar.events", "View and edit events on all your calendars"),
            ("tasks", auth + "tasks.readonly", "View your tasks"),
            ("tasks", auth + "tasks", "Create, edit, organize, and delete all your tasks"),
        ])

    def test_a_read_scope_grants_only_reads_and_reaches_only_gets(self):
        declared = base.declared(GOOGLE)
        effect = {tool["permission"]: tool["effect"] for tool in declared["tools"]}
        for need in declared["needs"]:
            for scope in need["scopes"]:
                if not scope["id"].endswith(".readonly"):
                    continue
                with self.subTest(scope=scope["id"]):
                    self.assertEqual({effect[one] for one in scope["permissions"]}, {"read"})
                    methods = {m for reach in scope["reaches"] for path in reach["paths"] for m in path["methods"]}
                    self.assertEqual(methods, {"GET"})

    def test_a_broader_scope_lists_every_tool_of_its_need(self):
        declared = base.declared(GOOGLE)
        permission = {tool["name"]: tool["permission"] for tool in declared["tools"]}
        for need in declared["needs"]:
            broad = need["scopes"][-1]
            with self.subTest(scope=broad["id"]):
                self.assertEqual(broad["permissions"], [permission[name] for name in need["tools"]])


@base.starts_a_program
class Google(unittest.TestCase):
    def start(self, calendar=None, tasks=None):
        """The program, with the package's fakes or the test's own behind the
        broker. Every request a fake got is kept: its host, method, path
        and body."""
        self.asked = []

        def kept(host, fake):
            def answer(method, path, headers, body):
                self.asked.append((host, method, path, json.loads(body.decode("utf-8")) if body else None))
                return fake(method, path, headers, body)
            return answer

        self.started = base.Started(self, GOOGLE, {
            CALENDAR: kept(CALENDAR, calendar or CALENDAR_FAKE),
            TASKS: kept(TASKS, tasks or TASKS_FAKE)})
        return self.started

    def answer(self, tool, arguments):
        """A call's answer, which fits the tool's output schema."""
        result = self.started.call(tool, arguments)
        self.assertIs(result["isError"], False, result)
        entry, = [one for one in base.declared(GOOGLE)["tools"] if one["name"] == tool]
        self.assertIsNone(_schema.check(entry["output"], result["structuredContent"]))
        return result["structuredContent"]

    def failure(self, tool, arguments):
        """The code a call fails with."""
        result = self.started.call(tool, arguments)
        self.assertIs(result["isError"], True, result)
        (content,) = result["content"]
        return content["text"]

    def query(self, index=-1):
        """The query of a request a fake got, by name."""
        return {name: values[0] for name, values in parse_qs(urlsplit(self.asked[index][2]).query).items()}


class Refusals(Google):
    def test_a_refusal_by_google_is_a_code(self):
        def by_query(method, path, headers, body):
            # The status and the reason asked for, as the query's words.
            status, reason = parse_qs(urlsplit(path).query)["q"][0].split()
            return google_said(int(status), reason)

        cases = [
            ("400 badRequest", "bad-input"), ("401 authError", "not-connected"), ("403 forbidden", "not-allowed"),
            ("403 insufficientPermissions", "not-allowed"), ("403 rateLimitExceeded", "rate-limited"),
            ("403 userRateLimitExceeded", "rate-limited"), ("403 quotaExceeded", "rate-limited"),
            ("403 dailyLimitExceeded", "rate-limited"), ("404 notFound", "not-found"), ("409 duplicate", "conflict"),
            ("410 deleted", "not-found"), ("412 conditionNotMet", "conflict"), ("429 rateLimitExceeded", "rate-limited"),
            ("500 backendError", "service-failed"), ("503 backendError", "service-failed"), ("418 teapot", "service-refused"),
        ]
        self.start(calendar=by_query)
        got = [(words, self.failure("calendar_read_events", dict(WEEK, query=words))) for words, _ in cases]
        self.assertEqual(got, cases)

    def test_a_403_that_isnt_googles_form_is_not_allowed(self):
        for body in (b"", b"<html>Forbidden</html>", b"[]", b'{"error": {"errors": []}}', b'{"error": {"errors": [{"reason": ["rateLimitExceeded"]}]}}'):
            with self.subTest(body=body):
                self.start(tasks=lambda *asked: (403, {}, body))
                self.assertEqual(self.failure("tasks_read_lists", {}), "not-allowed")

    def test_the_fakes_refusals_are_codes(self):
        self.start()
        holidays = "en.usa#holiday@group.v.calendar.google.com"
        self.assertEqual(self.failure("calendar_add_event", {"title": "x", "start": "2026-12-01", "end": "2026-12-02",
                                                              "calendar": holidays}), "not-allowed")
        self.assertEqual(self.failure("calendar_read_events", dict(WEEK, calendar="rate-limited")), "rate-limited")
        self.assertEqual(self.failure("tasks_read_tasks", {"list": "rate-limited"}), "rate-limited")
        self.assertEqual(self.failure("calendar_change_event", {"id": "fakemissing01", "title": "x"}), "not-found")
        self.assertEqual(self.failure("calendar_change_event", {"id": "fakecancelled01", "title": "x"}), "not-found")
        self.assertEqual(self.failure("tasks_change_task", {"id": "unknown", "done": True}), "not-found")
        self.assertEqual(self.failure("calendar_add_event", {"title": "x", "start": "2026-12-01", "end": "2026-12-01T10:00:00Z"}),
                         "bad-input")

    def test_an_account_no_connection_can_have_is_not_connected_and_sends_nothing(self):
        started = self.start()
        for account in ("a" * 300 + "@example.org", "adá@example.org", "ada  @example.org"):
            with self.subTest(account=account):
                self.assertEqual(self.failure("tasks_read_lists", {"account": account}), "not-connected")
        self.assertEqual((self.asked, started.broker.count()), ([], 0))


class Addresses(Google):
    def test_an_id_with_a_slash_is_one_segment_the_broker_refuses(self):
        started = self.start()
        for tool, arguments, path in (
                ("tasks_change_task", {"id": "a/b", "title": "x"}, "/tasks/v1/lists/@default/tasks/a%2Fb"),
                ("tasks_read_tasks", {"list": MILK + "/tasks/" + MILK}, "/tasks/v1/lists/%s%%2Ftasks%%2F%s/tasks" % (MILK, MILK)),
                ("calendar_change_event", {"id": "../../../users/me/calendarList", "title": "x"},
                 "/calendar/v3/calendars/primary/events/..%2F..%2F..%2Fusers%2Fme%2FcalendarList"),
                ("calendar_read_events", dict(WEEK, calendar="primary/events/fakeplanning01"),
                 "/calendar/v3/calendars/primary%2Fevents%2Ffakeplanning01/events"),
                ("calendar_change_event", {"id": "..", "title": "x"}, "/calendar/v3/calendars/primary/events/.."),
        ):
            with self.subTest(tool=tool, arguments=arguments):
                before = started.broker.count()
                self.assertEqual(self.failure(tool, arguments), "not-declared")
                (seen,) = started.broker.since(before)
                self.assertEqual((seen.path, seen.declared, seen.code), (path, False, "not-declared"))
        self.assertEqual(self.asked, [])

    def test_an_id_is_encoded_as_one_segment_and_reaches_google_whole(self):
        self.start()
        holidays = "en.usa#holiday@group.v.calendar.google.com"
        events = self.answer("calendar_read_events", dict(WEEK, calendar=holidays))["events"]
        self.assertEqual([(event["id"], event["allDay"]) for event in events], [("20261126_thanksgiving", True)])
        self.assertEqual(urlsplit(self.asked[-1][2]).path, "/calendar/v3/calendars/en.usa%23holiday@group.v.calendar.google.com/events")
        self.assertEqual(self.failure("tasks_change_task", {"id": "a b?c%d#e+f", "done": True}), "not-found")
        self.assertEqual(urlsplit(self.asked[-1][2]).path, "/tasks/v1/lists/@default/tasks/a%20b%3Fc%25d%23e%2Bf")


class Changes(Google):
    def test_an_empty_change_is_refused_and_sends_nothing(self):
        started = self.start()
        for tool, arguments in (("calendar_change_event", {"id": "fakeplanning01"}),
                                ("calendar_change_event", {"id": "fakeplanning01", "calendar": "primary", "account": "ada@example.org"}),
                                ("tasks_change_task", {"id": MILK}),
                                ("tasks_change_task", {"id": MILK, "list": "@default", "account": "ada@example.org"})):
            with self.subTest(tool=tool, arguments=arguments):
                self.assertEqual(self.failure(tool, arguments), "nothing-to-change")
        self.assertEqual((self.asked, started.broker.count()), ([], 0))

    def test_a_change_of_times_clears_the_form_it_doesnt_give(self):
        self.start()
        self.assertEqual(self.answer("calendar_change_event", {"id": "fakeplanning01", "start": "2026-11-24", "end": "2026-11-25"}),
                         {"id": "fakeplanning01"})
        self.assertEqual(self.asked[-1][3], {"start": {"date": "2026-11-24", "dateTime": None},
                                             "end": {"date": "2026-11-25", "dateTime": None}})
        self.answer("calendar_change_event", {"id": "fakebirthdate01", "start": "2026-11-25T18:00:00-05:00",
                                              "end": "2026-11-25T21:00:00-05:00"})
        self.assertEqual(self.asked[-1][3], {"start": {"dateTime": "2026-11-25T18:00:00-05:00", "date": None},
                                             "end": {"dateTime": "2026-11-25T21:00:00-05:00", "date": None}})
        # A start alone of the other form leaves the end as it was, which Google refuses.
        self.assertEqual(self.failure("calendar_change_event", {"id": "fakebirthdate01", "start": "2026-11-25T18:00:00Z"}), "bad-input")
        # An event added has one form alone.
        self.answer("calendar_add_event", {"title": "Away", "start": "2026-12-01", "end": "2026-12-03"})
        self.assertEqual(self.asked[-1][3], {"summary": "Away", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-03"}})

    def test_no_change_and_no_addition_sends_an_email(self):
        self.start()
        self.answer("calendar_add_event", {"title": "Lunch", "start": "2026-11-24T12:00:00Z", "end": "2026-11-24T13:00:00Z"})
        self.assertEqual(self.query()["sendUpdates"], "none")
        self.answer("calendar_change_event", {"id": "fakeplanning01", "title": "Quarterly planning"})
        self.assertEqual(self.query()["sendUpdates"], "none")

    def test_a_task_done_and_opened_again(self):
        self.start()
        self.answer("tasks_change_task", {"id": MILK, "done": True})
        self.assertEqual(self.asked[-1][3], {"status": "completed"})
        self.answer("tasks_change_task", {"id": "ZmFrZS10YXNrLXRheGVzMQ", "done": False})
        self.assertEqual(self.asked[-1][3], {"status": "needsAction", "completed": None})
        self.answer("tasks_change_task", {"id": MILK, "due": "2026-11-30T17:00:00-05:00", "notes": ""})
        self.assertEqual(self.asked[-1][3], {"notes": "", "due": "2026-11-30T00:00:00.000Z"})

    def test_reading_tasks_asks_for_the_hidden_ones_with_the_done(self):
        self.start()
        self.assertEqual([task["title"] for task in self.answer("tasks_read_tasks", {})["tasks"]], ["Buy milk", "Call the plumber"])
        self.assertEqual((self.query()["showCompleted"], self.query()["showHidden"]), ("false", "false"))
        done = self.answer("tasks_read_tasks", {"done": True})["tasks"]
        self.assertEqual([(task["title"], task["done"]) for task in done][2:], [("File the taxes", True), ("Water the plants", True)])
        self.assertEqual((self.query()["showCompleted"], self.query()["showHidden"]), ("true", "true"))


class TheLog(Google):
    def test_it_logs_codes_and_counts_and_never_what_it_was_given(self):
        started = self.start()
        self.answer("calendar_read_events", dict(WEEK, query="planning"))
        self.answer("tasks_add_task", {"title": "Secret errand", "notes": "Secret notes"})
        self.failure("tasks_change_task", {"id": "secret/id", "title": "Secret title"})
        logged = started.logged()
        for line in logged.splitlines():
            self.assertTrue(conformance.log_line(line.encode("utf-8")), line)
        events = [json.loads(line) for line in logged.splitlines()]
        self.assertEqual([event["code"] for event in events],
                         ["calendar.read", "tool.answered", "tasks.added", "tool.answered", "tool.failed"])
        self.assertEqual(events[0]["counts"], {"events": 1})
        for kept_out in ("planning", "Secret", "secret", "example", "googleapis"):
            self.assertNotIn(kept_out, logged)


@base.starts_a_program
class TheConformanceRun(unittest.TestCase):
    def test_it_passes(self):
        report = conformance.check(GOOGLE)
        self.assertTrue(report["ok"], report)
        self.assertEqual(base.step(report, "broker")["names"], "www.googleapis.com, tasks.googleapis.com, account-linking-972174195251.us-central1.run.app, oauth2.googleapis.com")
        for name, code in (("sign-in", "connected"), ("renewal", "renewed"), ("wake", "renewed"), ("refused-renewal", "marked"),
                           ("disconnect", "forgotten")):
            self.assertEqual(base.step(report, name)["code"], code, name)
        tools = [tool["name"] for tool in base.declared(GOOGLE)["tools"]]
        self.assertEqual(base.step(report, "tools")["names"], ", ".join(tools))
        # Each example, and one made-up input for each of the seven tools.
        with open(os.path.join(GOOGLE, "conformance.json"), "rb") as held:
            examples = json.loads(held.read().decode("utf-8"))["calls"]
        self.assertEqual(sorted(examples), sorted(tools))
        self.assertEqual(base.step(report, "valid-input")["names"], "%d calls" % (sum(len(given) for given in examples.values()) + 7))


if __name__ == "__main__":
    unittest.main()
