"""A fake of Google Calendar's events, as Calendar API v3's reference gives
them:

    GET    /calendar/v3/calendars/{calendar}/events           events.list
    POST   /calendar/v3/calendars/{calendar}/events           events.insert
    GET    /calendar/v3/calendars/{calendar}/events/{event}   events.get
    PATCH  /calendar/v3/calendars/{calendar}/events/{event}   events.patch

Every request carries a token as Authorization: Bearer <token>. Any token
is taken but refused-key; that token and none are 401. An id in a path is
decoded, as Calendar decodes it. fields is honoured, and a selection of a
field an event doesn't have is 400. So is a query parameter the operation
doesn't take, syncToken among them, and a field of an event it doesn't
know: stricter than Calendar, so that a misspelt name is caught.

What comes back is made from the request alone, so the same request always
gets the same answer, and nothing is kept or contacted. An event added gets
an id made from what was sent. A change answers the event as changed, as
Calendar's patch merges it: a field given replaces the event's, start and
end merge into the event's own, and null takes a field out.

The calendars and their events, all in UTC, the calendars' time zone:

    primary, or ada@example.org        Ada's own
        fakeplanning01    Planning, in Room 4, 2026-11-24 14:00 to 15:00
        fakebirthdate01   Ada's birthday, all day on 2026-11-25
        fakestandup01     Standup, each Monday 14:30 to 14:45 from 2026-11-02,
                          52 times. An occurrence's id is the series' and its
                          start: fakestandup01_20261123T143000Z
        fakedentist01     Dentist, tentative, 2026-11-27 19:00 to 20:00
        fakeprivate01     an event with no title, 2026-11-24 17:00 to 18:00
        fakecancelled01   Lunch, cancelled: listed only with showDeleted,
                          and 410 to a change
    en.usa#holiday@group.v.calendar.google.com
                          holidays, which Ada can read and not change: 403
        20261126_thanksgiving   Thanksgiving Day, all day on 2026-11-26
    rate-limited          403 to every request, as Calendar refuses one over
                          its rate limit

Any other calendar or event is 404, and another path or method 404.

It's the Google package's own fake: its conformance.json names it for
www.googleapis.com. What Google's APIs share is repeated in the fake of
Tasks beside it, since the run reads each fake as one file.
"""
import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, unquote

# What Google's APIs share:
#
#     error         Google's form of a refusal, as Calendar's and Tasks'
#                   references show it
#     unauthorized  the 401 for a request without a token, or with
#                   REFUSED_KEY
#     parameters    a query's parameters, held to the operation's own
#     selected      a value cut to a fields selection, as Google's partial
#                   response gives it
#     instant       an RFC 3339 time, read

# The token the fakes refuse, as Google refuses one it didn't issue.
REFUSED_KEY = "refused-key"

# The parameters every operation of Google's APIs takes.
STANDARD = ("alt", "fields", "key", "oauth_token", "prettyPrint", "quotaUser", "userIp")

_KEY = re.compile(r"Bearer [\x21-\x7e]+")
_JSON = {"content-type": "application/json; charset=UTF-8"}
_RFC3339 = re.compile(r"(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(\.\d{1,9})?(?:([Zz])|([+-])(\d{2}):(\d{2}))?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\*")


def said(status, value):
    return status, dict(_JSON), json.dumps(value, separators=(",", ":")).encode("utf-8")


def error(status, reason, message, domain="global", **more):
    """A refusal in the form Google's references give: the status, and one
    error with its domain, reason and message."""
    one = dict({"domain": domain, "reason": reason, "message": message}, **more)
    return said(status, {"error": {"errors": [one], "code": status, "message": message}})


def unauthorized(headers):
    """The 401 for a request without a token or with the refused one, and
    None for any other."""
    token = headers.get("authorization", "")
    if _KEY.fullmatch(token) is None or token == "Bearer " + REFUSED_KEY:
        return error(401, "authError", "Invalid Credentials", locationType="header", location="Authorization")
    return None


def segments(path):
    """A request's path, before its query, as its segments, each decoded."""
    route = path.partition("?")[0]
    return [unquote(segment) for segment in route[1:].split("/")]


def parameters(path, takes):
    """A query's parameters by name, and None; or None and the 400 for a
    parameter given twice or one the operation doesn't take. Stricter than
    Google, which ignores a name it doesn't know: a misspelt one is caught."""
    given = {}
    for name, value in parse_qsl(path.partition("?")[2], keep_blank_values=True):
        if name in given or (name not in takes and name not in STANDARD):
            return None, error(400, "invalidParameter", "Invalid parameter: " + name, location=name, locationType="parameter")
        given[name] = value
    return given, None


def flag(given, name, default):
    """A boolean parameter, or None when it isn't true or false."""
    value = given.get(name)
    if value is None:
        return default
    return {"true": True, "false": False}.get(value)


def count(given, name, default, most):
    """An integer parameter of 1 or more, no more than most; None when it
    isn't one."""
    value = given.get(name)
    if value is None:
        return default
    if re.fullmatch(r"[0-9]{1,9}", value) is None or int(value) < 1:
        return None
    return min(int(value), most)


def instant(text, local=False):
    """An RFC 3339 time as an aware datetime, or None. A time with no offset
    is None, unless local is true: it is then read as UTC."""
    found = _RFC3339.fullmatch(text) if isinstance(text, str) else None
    if found is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in found.group(1, 2, 3, 4, 5, 6))
    if found.group(8):
        zone = timezone.utc
    elif found.group(9):
        hours, minutes = int(found.group(10)), int(found.group(11))
        if hours > 23 or minutes > 59:
            return None
        sign = 1 if found.group(9) == "+" else -1
        zone = timezone(sign * timedelta(hours=hours, minutes=minutes))
    elif local:
        zone = timezone.utc
    else:
        return None
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=zone)
    except ValueError:
        return None


def date_of(text):
    """A date, YYYY-MM-DD, as midnight UTC, or None."""
    if not isinstance(text, str) or _DATE.fullmatch(text) is None:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def stamp(moment):
    """A time as Google writes one: UTC, with milliseconds."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def digest(*parts):
    """The bytes of a SHA-256 of the parts, for ids and etags made from a
    request."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).digest()


def etag(value):
    return '"%d"' % (int.from_bytes(digest(value)[:6], "big"))


def body_of(body):
    """A request's body as a JSON object, and None; or None and the 400."""
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError:
        value = None
    if not isinstance(value, dict):
        return None, error(400, "parseError", "Parse Error")
    return value, None


# A fields selection, as Google's partial response reads one:
#     items(id,summary,start),nextPageToken    start/dateTime    *


def selected(value, fields, shape):
    """A resource cut to a fields selection, and None; or None and the 400
    for a selection that isn't one, or names a field the resource doesn't
    have. shape is the resource's fields: a name's own shape, or None for a
    field with no fields of its own. No selection gives the whole."""
    if fields is None:
        return value, None
    try:
        tree, at = _choices(fields, 0)
        if at != len(fields):
            raise ValueError(fields)
        _known(tree, shape)
    except ValueError:
        return None, error(400, "invalidParameter", "Invalid field selection " + fields, location="fields",
                           locationType="parameter")
    return _cut(value, tree), None


def _choices(text, at):
    """The choices from at, up to a ")" or the end: {name: its own choices,
    or None for the whole}, and where they end."""
    tree = {}
    while True:
        names = []
        while True:
            found = _FIELD.match(text, at)
            if found is None:
                raise ValueError(text)
            names.append(found.group())
            at = found.end()
            if text[at:at + 1] != "/":
                break
            at += 1
        below = None
        if text[at:at + 1] == "(":
            below, at = _choices(text, at + 1)
            if text[at:at + 1] != ")":
                raise ValueError(text)
            at += 1
        for name in reversed(names[1:]):
            below = {name: below}
        _graft(tree, names[0], below)
        if text[at:at + 1] != ",":
            return tree, at
        at += 1


def _graft(tree, name, below):
    if name in tree and (tree[name] is None or below is None):
        tree[name] = None
    elif name in tree:
        for one, more in below.items():
            _graft(tree[name], one, more)
    else:
        tree[name] = below


def _known(tree, shape):
    for name, below in tree.items():
        if name == "*":
            continue
        if not isinstance(shape, dict) or name not in shape:
            raise ValueError(name)
        if below is not None:
            if shape[name] is None:
                raise ValueError(name)
            _known(below, shape[name])


def _cut(value, tree):
    if tree is None:
        return value
    if isinstance(value, list):
        return [_cut(one, tree) for one in value]
    if not isinstance(value, dict):
        return value
    if "*" in tree:
        return {name: _cut(one, tree.get(name)) for name, one in value.items()}
    return {name: _cut(value[name], below) for name, below in tree.items() if name in value}


# The fake.

OWNER = "ada@example.org"
HOLIDAYS = "en.usa#holiday@group.v.calendar.google.com"
RATE_LIMITED = "rate-limited"
NOW = "2026-11-22T12:00:00.000Z"
DEFAULT_RESULTS, MOST_RESULTS = 250, 2500

_BASE32HEX = "0123456789abcdefghijklmnopqrstuv"


def _timed(text):
    return {"dateTime": text, "timeZone": "UTC"}


def _day(text):
    return {"date": text}


# Each calendar: its name, whether Ada may change it, and its events. A
# name that starts with _ is the fake's own, never an event's field.
CALENDARS = {
    "primary": {"summary": OWNER, "writer": True, "events": [
        {"id": "fakeplanning01", "status": "confirmed", "summary": "Planning", "location": "Room 4",
         "description": "The quarter's plan.", "start": _timed("2026-11-24T14:00:00Z"), "end": _timed("2026-11-24T15:00:00Z")},
        {"id": "fakebirthdate01", "status": "confirmed", "summary": "Ada's birthday", "transparency": "transparent",
         "start": _day("2026-11-25"), "end": _day("2026-11-26")},
        {"id": "fakestandup01", "status": "confirmed", "summary": "Standup", "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=52"],
         "start": _timed("2026-11-02T14:30:00Z"), "end": _timed("2026-11-02T14:45:00Z"), "_weeks": 52},
        {"id": "fakedentist01", "status": "tentative", "summary": "Dentist",
         "start": _timed("2026-11-27T19:00:00Z"), "end": _timed("2026-11-27T20:00:00Z")},
        {"id": "fakeprivate01", "status": "confirmed", "visibility": "private",
         "start": _timed("2026-11-24T17:00:00Z"), "end": _timed("2026-11-24T18:00:00Z")},
        {"id": "fakecancelled01", "status": "cancelled", "summary": "Lunch",
         "start": _timed("2026-11-24T17:00:00Z"), "end": _timed("2026-11-24T18:00:00Z")},
    ]},
    HOLIDAYS: {"summary": "Holidays in United States", "writer": False, "events": [
        {"id": "20261126_thanksgiving", "status": "confirmed", "summary": "Thanksgiving Day", "description": "Public holiday",
         "transparency": "transparent", "visibility": "public", "start": _day("2026-11-26"), "end": _day("2026-11-27")},
    ]},
}
_ALSO = {OWNER: "primary"}

# What an event holds, for a fields selection: a field's own fields, or
# None for one with none.
_TIME = {"date": None, "dateTime": None, "timeZone": None}
_PERSON = {"id": None, "email": None, "displayName": None, "self": None}
_ATTENDEE = dict(_PERSON, organizer=None, resource=None, optional=None, responseStatus=None, comment=None, additionalGuests=None)
EVENT = {
    "kind": None, "etag": None, "id": None, "status": None, "htmlLink": None, "created": None, "updated": None,
    "summary": None, "description": None, "location": None, "colorId": None, "creator": _PERSON, "organizer": _PERSON,
    "start": _TIME, "end": _TIME, "endTimeUnspecified": None, "recurrence": None, "recurringEventId": None,
    "originalStartTime": _TIME, "transparency": None, "visibility": None, "iCalUID": None, "sequence": None,
    "attendees": _ATTENDEE, "guestsCanInviteOthers": None, "guestsCanModify": None, "guestsCanSeeOtherGuests": None,
    "reminders": {"useDefault": None, "overrides": {"method": None, "minutes": None}}, "eventType": None,
    "hangoutLink": None, "conferenceData": None, "attachments": None, "extendedProperties": None, "source": None,
}
EVENTS = {"kind": None, "etag": None, "summary": None, "description": None, "updated": None, "timeZone": None,
          "accessRole": None, "defaultReminders": {"method": None, "minutes": None}, "nextPageToken": None,
          "nextSyncToken": None, "items": EVENT}

# The fields an addition or a change may give: the fake reads the first
# five, takes the rest as they are, and passes over the read-only ones.
_READ = ("summary", "description", "location", "start", "end")
_TAKEN = ("id", "status", "transparency", "visibility", "colorId", "recurrence", "attendees", "reminders",
          "guestsCanInviteOthers", "guestsCanModify", "guestsCanSeeOtherGuests", "extendedProperties", "source")
_READ_ONLY = ("kind", "etag", "htmlLink", "created", "updated", "creator", "organizer", "iCalUID", "sequence",
              "recurringEventId", "originalStartTime", "eventType", "hangoutLink")
_ENUMS = {"status": ("confirmed", "tentative", "cancelled"), "transparency": ("opaque", "transparent"),
          "visibility": ("default", "public", "private", "confidential")}

# The parameters each operation takes, besides Google's standard ones.
_TAKES = {
    "list": ("alwaysIncludeEmail", "maxAttendees", "maxResults", "orderBy", "pageToken", "q", "showDeleted",
             "showHiddenInvitations", "singleEvents", "timeMax", "timeMin", "timeZone"),
    "get": ("alwaysIncludeEmail", "maxAttendees", "timeZone"),
    "insert": ("conferenceDataVersion", "maxAttendees", "sendNotifications", "sendUpdates", "supportsAttachments"),
    "patch": ("alwaysIncludeEmail", "conferenceDataVersion", "maxAttendees", "sendNotifications", "sendUpdates",
              "supportsAttachments"),
}

_NOT_FOUND = error(404, "notFound", "Not Found")


def _bad(reason, message):
    return error(400, reason, message)


def answer(method, path, headers, body):
    """The fake's answer to one request: a status, headers and a body."""
    parts = segments(path)
    if len(parts) not in (5, 6) or parts[:3] != ["calendar", "v3", "calendars"] or parts[4] != "events":
        return _NOT_FOUND
    operation = {("GET", 5): "list", ("POST", 5): "insert", ("GET", 6): "get", ("PATCH", 6): "patch"}.get((method, len(parts)))
    if operation is None:
        return _NOT_FOUND
    refused = unauthorized(headers)
    if refused:
        return refused
    given, refused = parameters(path, _TAKES[operation])
    if refused:
        return refused
    name = _ALSO.get(parts[3], parts[3])
    if name == RATE_LIMITED:
        return error(403, "rateLimitExceeded", "Rate Limit Exceeded", domain="usageLimits")
    if name not in CALENDARS:
        return _NOT_FOUND
    calendar = CALENDARS[name]
    if operation == "list":
        return _list(name, calendar, given)
    if operation in ("insert", "patch"):
        if not calendar["writer"]:
            return error(403, "requiredAccessLevel", "You need to have writer access to this calendar.")
        if given.get("sendUpdates", "none") not in ("all", "externalOnly", "none"):
            return _bad("invalidParameter", "Invalid value for sendUpdates")
        sent, refused = body_of(body)
        if refused:
            return refused
    if operation == "insert":
        return _insert(name, calendar, given, sent)
    held = _find(calendar, parts[5])
    if held is None:
        return _NOT_FOUND
    if operation == "get":
        return _shown(_resource(name, held), given, EVENT)
    if held["status"] == "cancelled":
        return error(410, "deleted", "Resource has been deleted")
    return _patch(name, held, given, sent)


def _shown(value, given, shape):
    shown, refused = selected(value, given.get("fields"), shape)
    return refused or said(200, shown)


# Events and their times.


def _moment(when):
    """Where a start or an end falls: a date at midnight UTC, the calendars'
    zone; a time with no offset beside a time zone is read as UTC too."""
    if "date" in when:
        return date_of(when["date"])
    return instant(when.get("dateTime"), local="timeZone" in when)


def _basic(moment):
    return moment.strftime("%Y%m%dT%H%M%SZ")


def _occurrences(held):
    """An event as each of its occurrences: a weekly series' instances, or
    the event alone."""
    weeks = held.get("_weeks")
    if not weeks:
        return [held]
    start, end = _moment(held["start"]), _moment(held["end"])
    found = []
    for week in range(weeks):
        begins, ends = start + timedelta(weeks=week), end + timedelta(weeks=week)
        one = {name: value for name, value in held.items() if name not in ("recurrence", "_weeks")}
        one.update(id=held["id"] + "_" + _basic(begins), recurringEventId=held["id"],
                   start=_timed(stamp(begins)[:19] + "Z"), end=_timed(stamp(ends)[:19] + "Z"),
                   originalStartTime=_timed(stamp(begins)[:19] + "Z"))
        found.append(one)
    return found


def _find(calendar, event_id):
    """An event or an occurrence of one, by its id, or None."""
    for held in calendar["events"]:
        if held["id"] == event_id:
            return held
        for one in _occurrences(held) if held.get("_weeks") else ():
            if one["id"] == event_id:
                return one
    return None


def _resource(name, held):
    """An event as Calendar answers one."""
    organizer = {"email": OWNER, "self": True} if name == "primary" else {
        "email": name, "displayName": CALENDARS[name]["summary"], "self": True}
    link = base64.urlsafe_b64encode((held["id"] + " " + organizer["email"]).encode("utf-8")).decode("ascii").rstrip("=")
    event = {"kind": "calendar#event", "id": held["id"], "status": held["status"],
             "htmlLink": "https://www.google.com/calendar/event?eid=" + link, "created": NOW, "updated": NOW}
    for field in ("summary", "description", "location", "colorId"):
        if field in held:
            event[field] = held[field]
    event.update(creator={"email": OWNER, "self": True} if name == "primary" else dict(organizer), organizer=organizer)
    event.update({field: value for field, value in held.items() if not field.startswith("_") and field not in event})
    event.setdefault("iCalUID", held["id"].partition("_")[0] + "@google.com")
    event.setdefault("sequence", 0)
    event.setdefault("reminders", {"useDefault": True})
    event.setdefault("eventType", "default")
    event["etag"] = etag(event)
    return event


def _list(name, calendar, given):
    single, deleted = flag(given, "singleEvents", False), flag(given, "showDeleted", False)
    limit = count(given, "maxResults", DEFAULT_RESULTS, MOST_RESULTS)
    if single is None or deleted is None or limit is None or flag(given, "showHiddenInvitations", False) is None:
        return _bad("invalidParameter", "Invalid value")
    order = given.get("orderBy")
    if order not in (None, "startTime", "updated"):
        return _bad("invalidParameter", "Invalid value for orderBy")
    if order == "startTime" and not single:
        return _bad("badRequest", "The requested ordering is not available for the particular query.")
    bounds = []
    for bound in ("timeMin", "timeMax"):
        if bound in given and instant(given[bound]) is None:
            return _bad("badRequest", "Bad Request")
        bounds.append(instant(given[bound]) if bound in given else None)
    low, high = bounds
    if low is not None and high is not None and high <= low:
        return _bad("timeRangeEmpty", "The specified time range is empty.")
    offset = 0
    if "pageToken" in given:
        token = given["pageToken"]
        if re.fullmatch(r"page-[0-9]{1,9}", token) is None:
            return _bad("invalidParameter", "Invalid page token")
        offset = int(token[5:])

    words = given.get("q", "").lower().split()
    found = []
    for held in calendar["events"]:
        for one in (_occurrences(held) if single else [held]):
            begins = _moment(one["start"])
            ends = _moment(one["end"]) + (timedelta(weeks=one.get("_weeks", 1) - 1) if not single else timedelta())
            text = " ".join(one.get(field, "") for field in ("summary", "description", "location")).lower()
            if (one["status"] == "cancelled" and not deleted) or (low is not None and ends <= low) \
                    or (high is not None and begins >= high) or not all(word in text for word in words):
                continue
            found.append((begins, one))
    if order == "startTime":
        found.sort(key=lambda pair: (pair[0], pair[1]["id"]))
    items = [_resource(name, one) for _, one in found]
    listed = {"kind": "calendar#events", "summary": calendar["summary"], "updated": NOW, "timeZone": "UTC",
              "accessRole": "owner" if calendar["writer"] else "reader",
              "defaultReminders": [{"method": "popup", "minutes": 10}] if calendar["writer"] else [],
              "items": items[offset:offset + limit]}
    if offset + limit < len(items):
        listed["nextPageToken"] = "page-%d" % (offset + limit)
    listed["etag"] = etag(listed)
    return _shown(listed, given, EVENTS)


def _fields_of(sent):
    """An addition's or a change's fields, and None; or None and the 400 for
    one the fake doesn't know or one of the wrong form."""
    fields = {}
    for field, value in sent.items():
        if field in _READ_ONLY:
            continue
        if field not in _READ + _TAKEN:
            return None, _bad("invalid", 'Invalid JSON payload received. Unknown name "%s"' % field)
        if value is not None and field in ("summary", "description", "location") and not isinstance(value, str):
            return None, _bad("invalid", "Invalid value for " + field)
        if value is not None and field in _ENUMS and value not in _ENUMS[field]:
            return None, _bad("invalid", "Invalid value for " + field)
        fields[field] = value
    return fields, None


def _times(event):
    """The 400 when an event's start and end aren't both dates or both times
    in order, and None when they are."""
    moments = []
    for which in ("start", "end"):
        when = event.get(which)
        if when is None:
            return _bad("required", "Missing %s time." % which)
        if not isinstance(when, dict) or set(when) - set(_TIME):
            return _bad("invalid", "Invalid %s time." % which)
        if ("date" in when) == ("dateTime" in when):
            return _bad("invalid", "Invalid %s time." % which)
        moment = _moment(when)
        if moment is None:
            if "dateTime" in when and instant(when["dateTime"], local=True) is not None:
                return _bad("required", "Missing time zone definition for %s time." % which)
            return _bad("invalid", "Invalid %s time." % which)
        moments.append(("date" in when, moment))
    (start_day, start), (end_day, end) = moments
    if start_day != end_day:
        return _bad("invalid", "The start and end times must both be dates or both be times.")
    if end <= start:
        return _bad("timeRangeEmpty", "The specified time range is empty.")
    return None


def _clean(when):
    return {name: value for name, value in when.items() if value is not None} if isinstance(when, dict) else when


def _insert(name, calendar, given, sent):
    fields, refused = _fields_of(sent)
    if refused:
        return refused
    event = {field: (_clean(value) if field in ("start", "end") else value) for field, value in fields.items() if value is not None}
    refused = _times(event)
    if refused:
        return refused
    if "id" in event:
        chosen = event["id"]
        if not isinstance(chosen, str) or not 5 <= len(chosen) <= 1024 or any(c not in _BASE32HEX for c in chosen):
            return _bad("invalid", "Invalid resource id value.")
        if _find(calendar, chosen) is not None:
            return error(409, "duplicate", "The requested identifier already exists.")
    else:
        event["id"] = "".join(_BASE32HEX[byte % 32] for byte in digest(name, sent)[:26])
    event.setdefault("status", "confirmed")
    return _shown(_resource(name, event), given, EVENT)


def _patch(name, held, given, sent):
    fields, refused = _fields_of(sent)
    if refused:
        return refused
    if "id" in fields and fields["id"] != held["id"]:
        return _bad("invalid", "Invalid resource id value.")
    event = {field: value for field, value in held.items() if field != "_weeks"}
    for field, value in fields.items():
        if field in ("start", "end") and isinstance(value, dict) and isinstance(event.get(field), dict):
            value = dict(event[field], **value)
        if value is None:
            event.pop(field, None)
        else:
            event[field] = _clean(value) if field in ("start", "end") else value
    refused = _times(event)
    if refused:
        return refused
    if "status" not in event:
        event["status"] = "confirmed"
    return _shown(_resource(name, event), given, EVENT)
