"""The Google package's program: Calendar's and Tasks' tools.

The declaration beside this folder, iris-package.json, says what each tool
takes and gives back, and which need each belongs to. This file holds the
function behind each. A tool asks Iris for the access token of the account's
Google connection for its call, and sends it at its declared place; the
worker's broker holds the request to the addresses declared under the tool's
need. The account's sign-in, its renewal and its disconnect are the program's
own, in signin.py. Nothing
here logs or raises an event's or a task's text.
"""
from urllib.parse import quote, urlencode

import json
import os

from iris_sdk import ActFailure, Failure, connect, credentials, disconnect, finish, http, log, renew, serve, tool

import signin

CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/"
TASKS = "https://tasks.googleapis.com/tasks/v1/"

# A refusal by Google, as the code a tool fails with. 410 is an event deleted.
REFUSALS = {400: "bad-input", 401: "not-connected", 403: "not-allowed", 404: "not-found", 409: "conflict",
            410: "not-found", 412: "conflict", 429: "rate-limited"}
# The reasons of a 403 that is a limit on use, which Calendar answers a rate or a quota with, and not a refusal of
# access.
LIMITS = ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded")

# The bounds the output schemas give.
LONGEST_ID, LONGEST_TITLE, LONGEST_TEXT, LONGEST_NOTES = 1024, 1000, 4000, 8192


def refusal(answer):
    """The code for an answer whose status isn't a success."""
    if answer.status == 403 and reason(answer) in LIMITS:
        return "rate-limited"
    if answer.status in REFUSALS:
        return REFUSALS[answer.status]
    return "service-failed" if answer.status >= 500 else "service-refused"


def reason(answer):
    """The reason Google gives first for a refusal, or None."""
    try:
        return answer.json()["error"]["errors"][0]["reason"]
    except (ValueError, RecursionError, KeyError, IndexError, TypeError):
        return None


def segment(value):
    """An id as one segment of a path: every character that isn't safe in a segment, '/' among them, is encoded,
    so an id never reaches another address."""
    return quote(value, safe="@:")


def call(method, url, account=None, json=None):
    """One request to Google through the broker, and its JSON answer, an object."""
    try:
        held = credentials.get(connection=account)
        answer = http.request(method, url, json=json, headers=held.headers())
    except ValueError:
        # The library refuses only an account's address that no connection's label can be, such as one longer
        # than 254 characters: no Google account of that address is connected.
        raise Failure("not-connected") from None
    if not 200 <= answer.status < 300:
        raise Failure(refusal(answer))
    try:
        body = answer.json()
    except (ValueError, RecursionError):
        raise Failure("bad-answer") from None
    if not isinstance(body, dict):
        raise Failure("bad-answer")
    return body


def text(value, longest):
    """A string no longer than its bound, or ""."""
    return value[:longest] if isinstance(value, str) else ""


def when(value, change=False):
    """A time or a date as Calendar takes it: a date for an all-day event. A change merges into the event's own
    start or end, so it clears the form it doesn't give, and an event can become all-day or timed again."""
    if len(value) == 10:
        return {"date": value, "dateTime": None} if change else {"date": value}
    return {"dateTime": value, "date": None} if change else {"dateTime": value}


def told(value):
    """Calendar's start or end as one string, and whether it is a date."""
    if not isinstance(value, dict):
        return "", False
    if isinstance(value.get("date"), str):
        return value["date"][:40], True
    return text(value.get("dateTime"), 40), False


# ------------------------------------------------------------------------------------------------------ Calendar

def events_of(calendar):
    return CALENDAR + segment(calendar or "primary") + "/events"


@tool("calendar_read_events")
def calendar_read_events(**given):
    # The input's first name is from, a Python keyword, so every name arrives in given.
    limit = given.get("limit", 25)
    query = {"timeMin": given["from"], "timeMax": given["until"], "singleEvents": "true", "orderBy": "startTime",
             "maxResults": str(limit),
             "fields": "items(id,summary,start,end,location,description,status),nextPageToken"}
    if given.get("query"):
        query["q"] = given["query"]
    body = call("GET", events_of(given.get("calendar")) + "?" + urlencode(query), given.get("account"))
    items = body.get("items") or []
    if not isinstance(items, list):
        raise Failure("bad-answer")
    events = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        begins, all_day = told(item.get("start"))
        ends, _ = told(item.get("end"))
        status = item.get("status") if item.get("status") in ("confirmed", "tentative", "cancelled") else "confirmed"
        events.append({"id": text(item.get("id"), LONGEST_ID), "title": text(item.get("summary"), LONGEST_TITLE),
                       "start": begins, "end": ends, "allDay": all_day,
                       "location": text(item.get("location"), LONGEST_TITLE),
                       "description": text(item.get("description"), LONGEST_TEXT), "status": status})
    log.event("calendar.read", events=len(events))
    return {"events": events, "more": bool(body.get("nextPageToken")) or len(items) > limit}


@tool("calendar_add_event")
def calendar_add_event(title, start, end, location=None, description=None, calendar=None, account=None):
    event = {"summary": title, "start": when(start), "end": when(end)}
    if location:
        event["location"] = location
    if description:
        event["description"] = description
    body = call("POST", events_of(calendar) + "?" + urlencode({"sendUpdates": "none", "fields": "id"}), account,
                event)
    log.event("calendar.added")
    return {"id": text(body.get("id"), LONGEST_ID)}


@tool("calendar_change_event")
def calendar_change_event(id, title=None, start=None, end=None, location=None, description=None, calendar=None,
                          account=None):
    change = {}
    if title is not None:
        change["summary"] = title
    if start is not None:
        change["start"] = when(start, change=True)
    if end is not None:
        change["end"] = when(end, change=True)
    if location is not None:
        change["location"] = location
    if description is not None:
        change["description"] = description
    if not change:
        raise Failure("nothing-to-change")
    url = events_of(calendar) + "/" + segment(id) + "?" + urlencode({"sendUpdates": "none", "fields": "id"})
    body = call("PATCH", url, account, change)
    log.event("calendar.changed")
    return {"id": text(body.get("id"), LONGEST_ID)}


# --------------------------------------------------------------------------------------------------------- Tasks

def tasks_of(task_list):
    return TASKS + "lists/" + segment(task_list or "@default") + "/tasks"


def due_date(value):
    """A due date as Tasks takes it: Google keeps the date and not the hour."""
    return value[:10] + "T00:00:00.000Z"


@tool("tasks_read_lists")
def tasks_read_lists(account=None):
    body = call("GET", TASKS + "users/@me/lists?" + urlencode({"maxResults": "100", "fields": "items(id,title)"}),
                account)
    items = body.get("items") or []
    if not isinstance(items, list):
        raise Failure("bad-answer")
    lists = [{"id": text(i.get("id"), LONGEST_ID), "title": text(i.get("title"), LONGEST_ID)}
             for i in items[:100] if isinstance(i, dict)]
    log.event("tasks.lists", lists=len(lists))
    return {"lists": lists}


@tool("tasks_read_tasks")
def tasks_read_tasks(**given):
    # The input's name list is a Python built-in's, so every name arrives in given.
    done, limit = given.get("done", False), given.get("limit", 50)
    query = {"maxResults": str(limit), "showCompleted": "true" if done else "false",
             "showHidden": "true" if done else "false", "fields": "items(id,title,notes,due,status),nextPageToken"}
    body = call("GET", tasks_of(given.get("list")) + "?" + urlencode(query), given.get("account"))
    items = body.get("items") or []
    if not isinstance(items, list):
        raise Failure("bad-answer")
    tasks = []
    for i in items[:limit]:
        if isinstance(i, dict):
            tasks.append({"id": text(i.get("id"), LONGEST_ID), "title": text(i.get("title"), LONGEST_ID),
                          "notes": text(i.get("notes"), LONGEST_NOTES), "due": text(i.get("due"), 40)[:10],
                          "done": i.get("status") == "completed"})
    log.event("tasks.read", tasks=len(tasks))
    return {"tasks": tasks, "more": bool(body.get("nextPageToken")) or len(items) > limit}


@tool("tasks_add_task")
def tasks_add_task(title, **given):
    task = {"title": title}
    if given.get("notes"):
        task["notes"] = given["notes"]
    if given.get("due"):
        task["due"] = due_date(given["due"])
    body = call("POST", tasks_of(given.get("list")) + "?fields=id", given.get("account"), task)
    log.event("tasks.added")
    return {"id": text(body.get("id"), LONGEST_ID)}


@tool("tasks_change_task")
def tasks_change_task(id, **given):
    change = {}
    if "title" in given:
        change["title"] = given["title"]
    if "notes" in given:
        change["notes"] = given["notes"]
    if "due" in given:
        change["due"] = due_date(given["due"])
    if given.get("done") is True:
        change["status"] = "completed"
    elif given.get("done") is False:
        change["status"], change["completed"] = "needsAction", None
    if not change:
        raise Failure("nothing-to-change")
    body = call("PATCH", tasks_of(given.get("list")) + "/" + segment(id) + "?fields=id", given.get("account"), change)
    log.event("tasks.changed")
    return {"id": text(body.get("id"), LONGEST_ID)}


def google():
    """Google's sign-in, over the SDK's own credentials and HTTP, read from this package's declaration."""
    folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(folder, "iris-package.json"), "rb") as held:
        declared = json.loads(held.read().decode("utf-8"))
    return signin.Google(credentials, http, signin.oauth2_of(declared), signin.permissions_of(declared))


SIGN_IN = google()


def acting(act):
    """An act, with the sign-in's refusals as the SDK's failure."""
    def run(*arguments, **given):
        try:
            return act(*arguments, **given)
        except signin.ActRefusal as refused:
            raise ActFailure(refused.code, refused.provider, refused.description) from None
    return run


@connect
def connecting(origin):
    return acting(SIGN_IN.connect)(origin)


@finish
def finishing(state, code=None, error=None, description=None):
    acting(SIGN_IN.finish)(state, code=code, error=error, description=description)


@disconnect
def disconnecting():
    acting(SIGN_IN.disconnect)()


@renew
def renewing():
    SIGN_IN.renew()


serve()
