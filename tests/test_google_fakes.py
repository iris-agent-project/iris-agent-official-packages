"""The Google package's own fakes of Google Calendar's events and of Google
Tasks, each by itself."""
import json
import unittest
from urllib.parse import urlencode

from tests import support

GOOGLE = support.package("google")
calendar = support.fake_module(GOOGLE, "fakes/calendar.py")
tasks = support.fake_module(GOOGLE, "fakes/tasks.py")

TOKEN = {"authorization": "Bearer any-token", "content-type": "application/json"}
EVENTS = "/calendar/v3/calendars/primary/events"
WEEK = {"timeMin": "2026-11-23T00:00:00-05:00", "timeMax": "2026-11-30T00:00:00-05:00"}
MILK, PLUMBER, TAXES, PLANTS, OLD, EGGS = (
    "ZmFrZS10YXNrLW1pbGswMQ", "ZmFrZS10YXNrLXBsdW1iMQ", "ZmFrZS10YXNrLXRheGVzMQ", "ZmFrZS10YXNrLXBsYW50MQ",
    "ZmFrZS10YXNrLW9sZC0wMQ", "ZmFrZS10YXNrLWVnZ3MwMQ")
DEFAULT = "/tasks/v1/lists/@default/tasks"


def asked(fake, method, path, body=None, headers=TOKEN, **query):
    """The fake's answer: its status and its body read as JSON."""
    if query:
        path += "?" + urlencode(query)
    data = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    status, said, content = fake.answer(method, path, headers, data)
    assert said == {"content-type": "application/json; charset=UTF-8"}, said
    return status, json.loads(content.decode("utf-8"))


def reason(answer):
    """A refusal's status and the reason Google gives."""
    status, said = answer
    return status, said["error"]["errors"][0]["reason"]


class Calendar(unittest.TestCase):
    def ids(self, **query):
        status, said = asked(calendar, "GET", EVENTS, **query)
        self.assertEqual(status, 200, said)
        return [event["id"] for event in said["items"]]

    def test_a_week_is_each_occurrence_earliest_first(self):
        self.assertEqual(self.ids(singleEvents="true", orderBy="startTime", **WEEK), [
            "fakestandup01_20261123T143000Z", "fakeplanning01", "fakeprivate01", "fakebirthdate01", "fakedentist01"])
        # Without singleEvents, a series is one event, and nothing cancelled is listed unless asked for.
        self.assertEqual(self.ids(**WEEK), ["fakeplanning01", "fakebirthdate01", "fakestandup01", "fakedentist01", "fakeprivate01"])
        self.assertIn("fakecancelled01", self.ids(showDeleted="true", **WEEK))

    def test_an_event_ends_after_the_earliest_time_and_starts_before_the_latest(self):
        one = {"singleEvents": "true"}
        self.assertEqual(self.ids(timeMin="2026-11-24T15:00:00Z", timeMax="2026-11-24T17:00:00Z", **one), [])
        self.assertEqual(self.ids(timeMin="2026-11-24T14:59:59Z", timeMax="2026-11-24T17:00:01Z", **one), ["fakeplanning01", "fakeprivate01"])
        self.assertEqual(self.ids(timeMin="2026-11-25T23:00:00Z", timeMax="2026-11-26T00:00:00Z", **one), ["fakebirthdate01"])
        # A series is listed whole while any of it falls between the two.
        self.assertIn("fakestandup01", self.ids(timeMin="2026-11-24T15:00:00Z", timeMax="2026-11-24T17:00:00Z"))

    def test_words_find_events_and_a_page_says_there_are_more(self):
        self.assertEqual(self.ids(q="Room planning", **WEEK), ["fakeplanning01"])
        status, said = asked(calendar, "GET", EVENTS, singleEvents="true", orderBy="startTime", maxResults="2",
                             timeMin="2026-11-01T00:00:00Z", q="standup")
        self.assertEqual(([event["id"] for event in said["items"]], said["nextPageToken"]),
                         (["fakestandup01_20261102T143000Z", "fakestandup01_20261109T143000Z"], "page-2"))
        status, said = asked(calendar, "GET", EVENTS, singleEvents="true", orderBy="startTime", maxResults="2",
                             timeMin="2026-11-01T00:00:00Z", q="standup", pageToken="page-2")
        self.assertEqual(said["items"][0]["id"], "fakestandup01_20261116T143000Z")

    def test_fields_cuts_the_answer_and_refuses_a_field_no_event_has(self):
        status, said = asked(calendar, "GET", EVENTS, fields="items(id,start/date),nextPageToken", q="birthday", **WEEK)
        self.assertEqual((status, said), (200, {"items": [{"id": "fakebirthdate01", "start": {"date": "2026-11-25"}}]}))
        status, said = asked(calendar, "GET", EVENTS + "/fakeplanning01", fields="id,summary")
        self.assertEqual(said, {"id": "fakeplanning01", "summary": "Planning"})
        for fields in ("items(id,summery)", "items(id", "id/x", "items(", ",", "items()"):
            with self.subTest(fields=fields):
                self.assertEqual(reason(asked(calendar, "GET", EVENTS, fields=fields)), (400, "invalidParameter"))

    def test_a_list_it_cant_answer_is_400(self):
        for query in ({"orderBy": "startTime"}, {"timeMin": "2026-11-24"}, {"timeMin": "2026-11-24T09:00:00"},
                      {"timeMax": "soon"}, {"maxResults": "0"}, {"singleEvents": "yes"}, {"syncToken": "x"},
                      {"orderBy": "title", "singleEvents": "true"}):
            with self.subTest(query=query):
                self.assertEqual(asked(calendar, "GET", EVENTS, **query)[0], 400)
        self.assertEqual(reason(asked(calendar, "GET", EVENTS, timeMin="2026-11-25T00:00:00Z", timeMax="2026-11-24T00:00:00Z")),
                         (400, "timeRangeEmpty"))

    def test_an_event_added_has_an_id_made_from_what_was_sent(self):
        event = {"summary": "Lunch", "start": {"dateTime": "2026-11-24T12:00:00-05:00"}, "end": {"dateTime": "2026-11-24T13:00:00-05:00"}}
        status, said = asked(calendar, "POST", EVENTS, event, sendUpdates="none")
        self.assertEqual((status, said["summary"], said["status"], said["start"]), (200, "Lunch", "confirmed", event["start"]))
        self.assertRegex(said["id"], "^[0-9a-v]{26}$")
        self.assertEqual(asked(calendar, "POST", EVENTS, event, sendUpdates="none"), (status, said))
        self.assertNotEqual(asked(calendar, "POST", EVENTS, dict(event, summary="Tea"))[1]["id"], said["id"])
        all_day = {"summary": "Away", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-03"}}
        self.assertEqual(asked(calendar, "POST", "/calendar/v3/calendars/ada@example.org/events", all_day, fields="start")[1],
                         {"start": {"date": "2026-12-01"}})

    def test_an_event_it_cant_add_is_400(self):
        timed, day = {"dateTime": "2026-11-24T12:00:00Z"}, {"date": "2026-11-24"}
        for event, why in (({"start": timed}, "required"), ({"start": timed, "end": day}, "invalid"),
                           ({"start": dict(timed, **day), "end": timed}, "invalid"),
                           ({"start": timed, "end": {"dateTime": "2026-11-24T11:00:00Z"}}, "timeRangeEmpty"),
                           ({"start": {"dateTime": "2026-11-24T12:00:00"}, "end": {"dateTime": "2026-11-24T13:00:00"}}, "required"),
                           ({"start": {"date": "2026-02-30"}, "end": day}, "invalid"),
                           ({"summery": "x", "start": timed, "end": {"dateTime": "2026-11-24T13:00:00Z"}}, "invalid"),
                           ({"summary": 5, "start": timed, "end": {"dateTime": "2026-11-24T13:00:00Z"}}, "invalid")):
            with self.subTest(event=event):
                self.assertEqual(reason(asked(calendar, "POST", EVENTS, event)), (400, why))
        self.assertEqual(reason(asked(calendar, "POST", EVENTS, b"not json")), (400, "parseError"))
        self.assertEqual(asked(calendar, "POST", EVENTS, {}, sendUpdates="everyone")[0], 400)

    def test_a_change_is_merged_into_the_event(self):
        path = EVENTS + "/fakeplanning01"
        status, said = asked(calendar, "PATCH", path, {"summary": "Quarterly planning", "location": None}, sendUpdates="none")
        self.assertEqual((status, said["summary"], said["description"]), (200, "Quarterly planning", "The quarter's plan."))
        self.assertNotIn("location", said)
        # A start merges into the event's own, so a timed event becomes all-day only with its time cleared.
        all_day = {"start": {"date": "2026-11-24"}, "end": {"date": "2026-11-25"}}
        self.assertEqual(reason(asked(calendar, "PATCH", path, all_day)), (400, "invalid"))
        cleared = {which: dict(when, dateTime=None) for which, when in all_day.items()}
        self.assertEqual(asked(calendar, "PATCH", path, cleared, fields="start/date,end/date")[1], all_day)
        self.assertEqual(asked(calendar, "PATCH", path, {}, fields="id,summary")[1], {"id": "fakeplanning01", "summary": "Planning"})
        occurrence = asked(calendar, "PATCH", EVENTS + "/fakestandup01_20261123T143000Z", {"summary": "Short"})[1]
        self.assertEqual((occurrence["summary"], occurrence["recurringEventId"]), ("Short", "fakestandup01"))

    def test_an_unknown_event_is_404_and_a_cancelled_one_410(self):
        for path in (EVENTS + "/fakemissing01", EVENTS + "/fakestandup01_20261124T143000Z", "/calendar/v3/calendars/other/events"):
            with self.subTest(path=path):
                self.assertEqual(reason(asked(calendar, "GET", path)), (404, "notFound"))
        self.assertEqual(reason(asked(calendar, "PATCH", EVENTS + "/fakemissing01", {})), (404, "notFound"))
        self.assertEqual(asked(calendar, "GET", EVENTS + "/fakecancelled01")[1]["status"], "cancelled")
        self.assertEqual(reason(asked(calendar, "PATCH", EVENTS + "/fakecancelled01", {"summary": "x"})), (410, "deleted"))

    def test_an_id_is_decoded_and_the_holidays_are_read_only(self):
        holidays = "/calendar/v3/calendars/en.usa%23holiday@group.v.calendar.google.com/events"
        self.assertEqual([event["id"] for event in asked(calendar, "GET", holidays)[1]["items"]], ["20261126_thanksgiving"])
        self.assertEqual(reason(asked(calendar, "PATCH", holidays + "/20261126_thanksgiving", {"summary": "x"})), (403, "requiredAccessLevel"))
        self.assertEqual(reason(asked(calendar, "POST", holidays, {})), (403, "requiredAccessLevel"))

    def test_a_token_is_needed_and_a_rate_limit_is_403(self):
        for headers in ({}, {"authorization": "Bearer refused-key"}, {"authorization": "Bearer "}, {"authorization": "any-token"}):
            with self.subTest(headers=headers):
                self.assertEqual(reason(asked(calendar, "GET", EVENTS, headers=headers)), (401, "authError"))
        self.assertEqual(reason(asked(calendar, "GET", "/calendar/v3/calendars/rate-limited/events")), (403, "rateLimitExceeded"))

    def test_another_path_or_method_is_404(self):
        for method, path in (("DELETE", EVENTS + "/fakeplanning01"), ("PUT", EVENTS + "/fakeplanning01"), ("POST", EVENTS + "/x"),
                             ("GET", "/calendar/v3/users/me/calendarList"), ("GET", EVENTS + "/fakeplanning01/instances"),
                             ("PATCH", EVENTS)):
            with self.subTest(method=method, path=path):
                self.assertEqual(asked(calendar, method, path, {})[0], 404)


class Tasks(unittest.TestCase):
    def ids(self, path=DEFAULT, **query):
        status, said = asked(tasks, "GET", path, **query)
        self.assertEqual(status, 200, said)
        return [task["id"] for task in said.get("items", [])]

    def test_the_lists_with_fields(self):
        status, said = asked(tasks, "GET", "/tasks/v1/users/@me/lists", fields="items(id,title)")
        self.assertEqual((status, said), (200, {"items": [{"id": tasks.DEFAULT, "title": "My Tasks"},
                                                          {"id": tasks.GROCERIES, "title": "Groceries"}]}))
        said = asked(tasks, "GET", "/tasks/v1/users/@me/lists", maxResults="1")[1]
        self.assertEqual((len(said["items"]), said["nextPageToken"]), (1, "page-1"))

    def test_a_task_done_hidden_or_deleted_is_shown_only_when_asked_for(self):
        self.assertEqual(self.ids(), [MILK, PLUMBER, TAXES])
        self.assertEqual(self.ids(showCompleted="false"), [MILK, PLUMBER])
        self.assertEqual(self.ids(showCompleted="false", showHidden="true"), [MILK, PLUMBER])
        self.assertEqual(self.ids(showHidden="true"), [MILK, PLUMBER, TAXES, PLANTS])
        self.assertEqual(self.ids(showHidden="true", showDeleted="true")[-1], OLD)
        self.assertEqual(self.ids("/tasks/v1/lists/%s/tasks" % tasks.GROCERIES), [EGGS])

    def test_a_page_says_there_are_more_and_fields_cuts_it(self):
        said = asked(tasks, "GET", DEFAULT, maxResults="1", fields="items(id,due),nextPageToken")[1]
        self.assertEqual(said, {"items": [{"id": MILK, "due": "2026-11-24T00:00:00.000Z"}], "nextPageToken": "page-1"})
        self.assertEqual(reason(asked(tasks, "GET", DEFAULT, fields="items(due/date)")), (400, "invalidParameter"))

    def test_a_task_added_keeps_the_date_of_its_due_time(self):
        status, said = asked(tasks, "POST", DEFAULT, {"title": "Stamps", "due": "2026-11-30T17:00:00-05:00"})
        self.assertEqual((status, said["title"], said["status"], said["due"]), (200, "Stamps", "needsAction", "2026-11-30T00:00:00.000Z"))
        self.assertEqual(asked(tasks, "POST", DEFAULT, {"title": "Stamps", "due": "2026-11-30T17:00:00-05:00"})[1]["id"], said["id"])
        done = asked(tasks, "POST", DEFAULT, {"title": "Done", "status": "completed"}, fields="id,completed")[1]
        self.assertEqual(done["completed"], tasks.NOW)

    def test_a_task_it_cant_add_is_400(self):
        for task in ({"title": 5}, {"title": "t", "due": "2026-11-30"}, {"title": "t", "status": "done"},
                     {"title": "x" * 1025}, {"title": "t", "notes": "x" * 8193}, {"title": "t", "dew": "x"}):
            with self.subTest(task=list(task)):
                self.assertEqual(reason(asked(tasks, "POST", DEFAULT, task)), (400, "invalid"))
        self.assertEqual(reason(asked(tasks, "POST", DEFAULT, b"[]")), (400, "parseError"))

    def test_a_change_is_merged_into_the_task(self):
        said = asked(tasks, "PATCH", DEFAULT + "/" + MILK, {"status": "completed"}, fields="id,status,completed,notes")[1]
        self.assertEqual(said, {"id": MILK, "status": "completed", "completed": tasks.NOW, "notes": "Oat milk, two cartons."})
        said = asked(tasks, "PATCH", DEFAULT + "/" + TAXES, {"status": "needsAction", "completed": None})[1]
        self.assertEqual((said["status"], "completed" in said, said["due"]), ("needsAction", False, "2026-11-20T00:00:00.000Z"))
        said = asked(tasks, "PATCH", DEFAULT + "/" + MILK, {"notes": "", "due": None})[1]
        self.assertEqual((said["notes"], "due" in said), ("", False))

    def test_an_unknown_list_or_task_is_404(self):
        for method, path in (("GET", "/tasks/v1/lists/other/tasks"), ("POST", "/tasks/v1/lists/other/tasks"),
                             ("GET", DEFAULT + "/unknown"), ("PATCH", DEFAULT + "/" + EGGS),
                             ("GET", "/tasks/v1/lists/@default/tasks/%s" % MILK.lower())):
            with self.subTest(method=method, path=path):
                self.assertEqual(reason(asked(tasks, method, path, {})), (404, "notFound"))

    def test_a_token_is_needed_and_a_rate_limit_is_429(self):
        for headers in ({}, {"authorization": "Bearer refused-key"}):
            with self.subTest(headers=headers):
                self.assertEqual(reason(asked(tasks, "GET", "/tasks/v1/users/@me/lists", headers=headers)), (401, "authError"))
        self.assertEqual(reason(asked(tasks, "GET", "/tasks/v1/lists/rate-limited/tasks")), (429, "rateLimitExceeded"))

    def test_a_parameter_it_doesnt_take_and_another_path_or_method(self):
        for query in ({"dueMin": "2026-11-01T00:00:00Z"}, {"showcompleted": "true"}, {"maxResults": "x"}, {"showHidden": "1"}):
            with self.subTest(query=query):
                self.assertEqual(asked(tasks, "GET", DEFAULT, **query)[0], 400)
        for method, path in (("DELETE", DEFAULT + "/" + MILK), ("POST", "/tasks/v1/users/@me/lists"), ("GET", "/tasks/v1/lists"),
                             ("POST", "/tasks/v1/lists/@default/clear")):
            with self.subTest(method=method, path=path):
                self.assertEqual(asked(tasks, method, path, {})[0], 404)


if __name__ == "__main__":
    unittest.main()
