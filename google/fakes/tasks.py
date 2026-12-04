"""A fake of Google Tasks, as Tasks API v1's reference gives it:

    GET    /tasks/v1/users/@me/lists             tasklists.list
    GET    /tasks/v1/lists/{list}/tasks          tasks.list
    POST   /tasks/v1/lists/{list}/tasks          tasks.insert
    GET    /tasks/v1/lists/{list}/tasks/{task}   tasks.get
    PATCH  /tasks/v1/lists/{list}/tasks/{task}   tasks.patch

Every request carries a token as Authorization: Bearer <token>. Any token
is taken but refused-key; that token and none are 401. An id in a path is
decoded, as Tasks decodes it. fields is honoured, and a selection of a field
a task doesn't have is 400. So is a query parameter the operation doesn't
take, dueMin among them, and a field of a task it doesn't know: stricter
than Tasks, so that a misspelt name is caught.

What comes back is made from the request alone, so the same request always
gets the same answer, and nothing is kept or contacted. A task added gets an
id made from what was sent. A change answers the task as changed, as Tasks'
patch merges it: a field given replaces the task's, and null takes it out. A
due time keeps its date alone, as midnight UTC.

tasks.list shows a task done only with showCompleted, which is true when
left out; one hidden, as a task done in Google's own apps is, only with
showHidden too; and one deleted only with showDeleted. The lists:

    My Tasks, the default one, @default or MTIzNDU2Nzg5MDEyMzQ1Njc4OTA6MDow
        ZmFrZS10YXNrLW1pbGswMQ   Buy milk, open, due 2026-11-24, with notes
        ZmFrZS10YXNrLXBsdW1iMQ   Call the plumber, open, with no due date
        ZmFrZS10YXNrLXRheGVzMQ   File the taxes, done, through this interface
        ZmFrZS10YXNrLXBsYW50MQ   Water the plants, done in Google's own app:
                                 hidden
        ZmFrZS10YXNrLW9sZC0wMQ   An old errand, deleted
    Groceries, MTIzNDU2Nzg5MDEyMzQ1Njc4OTA6MTow
        ZmFrZS10YXNrLWVnZ3MwMQ   Eggs, open
    rate-limited                 429 to every request, as Tasks refuses one
                                 over its rate limit

Any other list or task is 404, and another path or method 404.

It's the Google package's own fake: its conformance.json names it for
tasks.googleapis.com. What Google's APIs share is repeated in the fake of
Calendar beside it, since the run reads each fake as one file.
"""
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

DEFAULT = "MTIzNDU2Nzg5MDEyMzQ1Njc4OTA6MDow"
GROCERIES = "MTIzNDU2Nzg5MDEyMzQ1Njc4OTA6MTow"
RATE_LIMITED = "rate-limited"
NOW = "2026-11-22T12:00:00.000Z"
DEFAULT_TASKS, MOST_TASKS, MOST_LISTS = 20, 100, 1000
LONGEST_TITLE, LONGEST_NOTES = 1024, 8192

LISTS = {
    DEFAULT: {"title": "My Tasks", "tasks": [
        {"id": "ZmFrZS10YXNrLW1pbGswMQ", "title": "Buy milk", "notes": "Oat milk, two cartons.", "status": "needsAction",
         "due": "2026-11-24T00:00:00.000Z"},
        {"id": "ZmFrZS10YXNrLXBsdW1iMQ", "title": "Call the plumber", "status": "needsAction"},
        {"id": "ZmFrZS10YXNrLXRheGVzMQ", "title": "File the taxes", "status": "completed",
         "completed": "2026-11-20T15:00:00.000Z", "due": "2026-11-20T00:00:00.000Z"},
        {"id": "ZmFrZS10YXNrLXBsYW50MQ", "title": "Water the plants", "status": "completed",
         "completed": "2026-11-21T09:00:00.000Z", "hidden": True},
        {"id": "ZmFrZS10YXNrLW9sZC0wMQ", "title": "An old errand", "status": "needsAction", "deleted": True},
    ]},
    GROCERIES: {"title": "Groceries", "tasks": [
        {"id": "ZmFrZS10YXNrLWVnZ3MwMQ", "title": "Eggs", "status": "needsAction"},
    ]},
}
_ALSO = {"@default": DEFAULT}

# What a resource holds, for a fields selection: a field's own fields, or
# None for one with none.
TASK = {"kind": None, "id": None, "etag": None, "title": None, "updated": None, "selfLink": None, "parent": None,
        "position": None, "notes": None, "status": None, "due": None, "completed": None, "deleted": None,
        "hidden": None, "links": {"type": None, "description": None, "link": None}, "webViewLink": None,
        "assignmentInfo": None}
TASKS = {"kind": None, "etag": None, "nextPageToken": None, "items": TASK}
LIST = {"kind": None, "id": None, "etag": None, "title": None, "updated": None, "selfLink": None}
LISTS_SHAPE = {"kind": None, "etag": None, "nextPageToken": None, "items": LIST}

# The fields an addition or a change may give, and the read-only ones it
# passes over.
_WRITABLE = ("title", "notes", "status", "due", "completed", "deleted")
_READ_ONLY = ("kind", "id", "etag", "updated", "selfLink", "parent", "position", "hidden", "links", "webViewLink",
              "assignmentInfo")

# The parameters each operation takes, besides Google's standard ones.
_TAKES = {"lists": ("maxResults", "pageToken"),
          "list": ("maxResults", "pageToken", "showCompleted", "showDeleted", "showHidden"),
          "insert": ("parent", "previous"), "get": (), "patch": ()}

_NOT_FOUND = error(404, "notFound", "Requested entity was not found.")


def _bad(message):
    return error(400, "invalid", message)


def answer(method, path, headers, body):
    """The fake's answer to one request: a status, headers and a body."""
    parts = segments(path)
    if parts == ["tasks", "v1", "users", "@me", "lists"]:
        operation = "lists" if method == "GET" else None
    elif len(parts) in (5, 6) and parts[:3] == ["tasks", "v1", "lists"] and parts[4] == "tasks":
        operation = {("GET", 5): "list", ("POST", 5): "insert", ("GET", 6): "get", ("PATCH", 6): "patch"}.get((method, len(parts)))
    else:
        operation = None
    if operation is None:
        return _NOT_FOUND
    refused = unauthorized(headers)
    if refused:
        return refused
    given, refused = parameters(path, _TAKES[operation])
    if refused:
        return refused
    if operation == "lists":
        return _lists(given)
    list_id = _ALSO.get(parts[3], parts[3])
    if list_id == RATE_LIMITED:
        return error(429, "rateLimitExceeded", "Rate Limit Exceeded", domain="usageLimits")
    if list_id not in LISTS:
        return _NOT_FOUND
    if operation == "list":
        return _list(list_id, given)
    if operation in ("insert", "patch"):
        sent, refused = body_of(body)
        if refused:
            return refused
    if operation == "insert":
        return _insert(list_id, given, sent)
    found = [held for held in LISTS[list_id]["tasks"] if held["id"] == parts[5]]
    if not found:
        return _NOT_FOUND
    if operation == "get":
        return _shown(_resource(list_id, found[0], 0), given, TASK)
    return _patch(list_id, found[0], given, sent)


def _shown(value, given, shape):
    shown, refused = selected(value, given.get("fields"), shape)
    return refused or said(200, shown)


def _page(given, most, default):
    """The page asked for, (offset, size), or None for a parameter of the
    wrong form."""
    size = count(given, "maxResults", default, most)
    token = given.get("pageToken", "page-0")
    if size is None or re.fullmatch(r"page-[0-9]{1,9}", token) is None:
        return None
    return int(token[5:]), size


def _paged(listed, items, page):
    offset, size = page
    listed["items"] = items[offset:offset + size]
    if offset + size < len(items):
        listed["nextPageToken"] = "page-%d" % (offset + size)
    listed["etag"] = etag(listed)
    return listed


def _lists(given):
    page = _page(given, MOST_LISTS, MOST_LISTS)
    if page is None:
        return _bad("Invalid value")
    items = [{"kind": "tasks#taskList", "id": list_id, "etag": etag(list_id), "title": held["title"],
              "updated": NOW, "selfLink": "https://www.googleapis.com/tasks/v1/users/@me/lists/" + list_id}
             for list_id, held in LISTS.items()]
    return _shown(_paged({"kind": "tasks#taskLists"}, items, page), given, LISTS_SHAPE)


def _resource(list_id, held, position):
    """A task as Tasks answers one."""
    task = {"kind": "tasks#task", "id": held["id"], "title": held.get("title", ""), "updated": NOW,
            "selfLink": "https://www.googleapis.com/tasks/v1/lists/%s/tasks/%s" % (list_id, held["id"]),
            "position": "%020d" % position}
    for field in ("notes", "status", "due", "completed", "deleted", "hidden"):
        if field in held:
            task[field] = held[field]
    task.update(links=[], webViewLink="https://tasks.google.com/task/" + held["id"])
    task["etag"] = etag(task)
    return task


def _list(list_id, given):
    page = _page(given, MOST_TASKS, DEFAULT_TASKS)
    done = flag(given, "showCompleted", True)
    hidden, deleted = flag(given, "showHidden", False), flag(given, "showDeleted", False)
    if page is None or done is None or hidden is None or deleted is None:
        return _bad("Invalid value")
    items = [_resource(list_id, held, position) for position, held in enumerate(LISTS[list_id]["tasks"])
             if (done or held["status"] != "completed") and (hidden or not held.get("hidden"))
             and (deleted or not held.get("deleted"))]
    return _shown(_paged({"kind": "tasks#tasks"}, items, page), given, TASKS)


def _fields_of(sent):
    """An addition's or a change's fields, and None; or None and the 400 for
    one the fake doesn't know or one of the wrong form."""
    fields = {}
    for field, value in sent.items():
        if field in _READ_ONLY:
            continue
        if field not in _WRITABLE:
            return None, _bad('Invalid JSON payload received. Unknown name "%s"' % field)
        if value is None:
            fields[field] = None
        elif field == "title" and not (isinstance(value, str) and len(value) <= LONGEST_TITLE):
            return None, _bad("Invalid value for title")
        elif field == "notes" and not (isinstance(value, str) and len(value) <= LONGEST_NOTES):
            return None, _bad("Invalid value for notes")
        elif field == "status" and value not in ("needsAction", "completed"):
            return None, _bad("Invalid value for status")
        elif field == "deleted" and not isinstance(value, bool):
            return None, _bad("Invalid value for deleted")
        elif field in ("due", "completed"):
            moment = instant(value)
            if moment is None:
                return None, _bad("Invalid value for %s: %s" % (field, value))
            fields[field] = (moment.astimezone(timezone.utc).strftime("%Y-%m-%d") + "T00:00:00.000Z"
                             if field == "due" else stamp(moment))
        else:
            fields[field] = value
    return fields, None


def _done(task):
    """A task marked done has the time it was done: now, unless given."""
    if task.get("status") == "completed" and "completed" not in task:
        task["completed"] = NOW
    return task


def _insert(list_id, given, sent):
    fields, refused = _fields_of(sent)
    if refused:
        return refused
    if "parent" in given and not any(held["id"] == given["parent"] for held in LISTS[list_id]["tasks"]):
        return _NOT_FOUND
    task = {field: value for field, value in fields.items() if value is not None}
    task.setdefault("status", "needsAction")
    made = digest(list_id, sent, given.get("parent"))[:16]
    task["id"] = "".join("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"[byte % 64] for byte in made)
    return _shown(_resource(list_id, _done(task), 0), given, TASK)


def _patch(list_id, held, given, sent):
    fields, refused = _fields_of(sent)
    if refused:
        return refused
    task = dict(held)
    for field, value in fields.items():
        if value is None:
            task.pop(field, None)
        else:
            task[field] = value
    position = LISTS[list_id]["tasks"].index(held)
    return _shown(_resource(list_id, _done(task), position), given, TASK)
