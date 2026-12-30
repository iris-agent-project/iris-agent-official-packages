"""One home for one call: what it has, what it offers, and the requests to it.

Everything here comes from Home Assistant's regular interface at the time of
the call. The one list of our own is what counts as everyday. Whatever isn't
on it, a kind of device that Home Assistant adds later among them, is
sensitive.
"""
import collections
import time

from my_agent_sdk import Failure, credentials, http

STATES, SERVICES, ROOM = "/api/states", "/api/services", "/api/intent/handle"
LIST_ITEMS = "/api/services/todo/get_items"

# The everyday kinds. A cover is everyday only where it says that it's one of
# COVERS: a garage door, a gate and a cover that says nothing aren't.
EVERYDAY = ("light", "switch", "fan", "media_player", "climate", "humidifier", "vacuum")
COVERS = ("blind", "curtain", "shade", "shutter", "awning")
# What's everyday on a to-do list: adding, and ticking off. None is every value.
LISTS = {"add_item": None, "update_item": ("item", "status")}
# "Toggle" doesn't say which way these go.
NO_TOGGLE = ("lock", "valve", "cover")

# The kinds of value that a word or a number can say. An action that needs any
# other can't be done from here.
SIMPLE = ("number", "boolean", "select", "text", "state", "color_temp", "date", "time", "datetime", "duration")

# What a device says about itself that helps nobody here.
HIDDEN = frozenset(("friendly_name", "supported_features", "icon", "attribution", "assumed_state", "editable", "device_class",
                    "entity_id", "restored", "is_closed", "unit_of_measurement"))
HIDDEN_ENDS = ("_id", "_picture", "_list", "_template", "_token")

# One call has 60 seconds at the system. It stops asking well before that.
SECONDS = 50
ONE_REQUEST = 20
MOST_BYTES = 16 << 20
NAME, STATE, DETAIL, ITEM = 120, 160, 80, 200


class Refused(Exception):
    """Home Assistant refused what the signed-in user asked, and the sign-in
    itself is good."""


def text(value, most):
    """A value from the home as one line of at most `most` characters."""
    line = " ".join("".join(c if c.isprintable() else " " for c in str(value)).split())
    return line if len(line) <= most else line[:most - 1] + "…"


def kind_of(device):
    return device["entity_id"].split(".", 1)[0]


def name_of(device):
    return text(device["attributes"].get("friendly_name") or device["entity_id"], NAME)


def side_of(device):
    """Whether a device is everyday or sensitive."""
    kind = kind_of(device)
    if kind == "cover":
        return "everyday" if device["attributes"].get("device_class") in COVERS else "sensitive"
    return "everyday" if kind in EVERYDAY or kind == "todo" else "sensitive"


# A light's profile is the name of a set of values that Home Assistant doesn't
# list, so an agent can only guess it.
UNLISTED = frozenset(('profile',))


def fields_of(spec):
    """An action's values, those in a group among them. Where one is offered
    on two scales, only percent is kept."""
    found = {}
    for name, field in (spec.get("fields") or {}).items():
        if not isinstance(field, dict):
            continue
        found.update(fields_of(field) if "fields" in field else {name: field})
    return {name: field for name, field in found.items() if name + "_pct" not in found and name not in UNLISTED}


def selector_of(field):
    """How a value is chosen: its form, and that form's own limits."""
    selector = field.get("selector")
    if not isinstance(selector, dict) or not selector:
        return "text", {}
    form, limits = next(iter(selector.items()))
    return form, limits if isinstance(limits, dict) else {}


def options_of(limits):
    return [str(one.get("value")) if isinstance(one, dict) else str(one) for one in limits.get("options") or []]


def fits(wanted, devices):
    """Whether any of the devices has what an action or a value asks for."""
    if not wanted:
        return True
    for device in devices:
        has = device["attributes"]
        features = has.get("supported_features")
        features = features if type(features) is int else 0
        if "supported_features" in wanted and not any(type(bits) is int and features & bits == bits for bits in wanted["supported_features"]):
            continue
        if all(any(one in allowed for one in (has.get(name) if isinstance(has.get(name), list) else [has.get(name)]))
               for name, allowed in (wanted.get("attribute") or {}).items()):
            return True
    return False


def number(value):
    return "%g" % value if type(value) in (int, float) else str(value)


def said_of(name, field):
    """One value of an action in words: its name, its limits, and whether it's
    required."""
    form, limits = selector_of(field)
    low, high = limits.get("min"), limits.get("max")
    if form in ("number", "color_temp"):
        said = "number"
        if low is not None and high is not None:
            said += " %s to %s" % (number(low), number(high))
        said += " " + str(limits.get("unit_of_measurement") or limits.get("unit") or "")
    elif form == "boolean":
        said = "true or false"
    elif form == "select" and options_of(limits):
        options = options_of(limits)
        said = "one of " + ", ".join(options) if len(options) <= 8 else "a name, such as %s or %s" % (options[0], options[1])
    else:
        said = "text" if form in ("text", "state", "select") else form
    return text("%s: %s, %s" % (name, said.strip(), "required" if field.get("required") else "optional"), 300)


class Home(object):
    """The home one call works at. It's made in the call and dropped with it."""

    def __init__(self, name=None):
        self.ends = time.monotonic() + SECONDS
        self.headers = (credentials.get(connection=name) if name else credentials.get()).headers()
        self.address = credentials.address()
        self._states = self._services = None
        # Actions that need more than words and numbers, as (kind, action).
        self.beyond = set()

    # The requests.

    def send(self, method, path, json=None):
        left = self.ends - time.monotonic()
        if left < 1:
            raise Failure("unreachable")
        return http.request(method, self.address + path, headers=self.headers, json=json,
                            timeout=min(ONE_REQUEST, left), limit=MOST_BYTES)

    def ask(self, method, path, json=None):
        """One request's answer. Home Assistant answers 401 to a dead sign-in
        and to a user who may not do this, and counts both as a failed
        sign-in, so nothing is ever asked twice."""
        answer = self.send(method, path, json)
        if answer.status == 401:
            # The states and the actions are for every user.
            if path in (STATES, SERVICES) or "www-authenticate" in answer.headers or self.send("GET", SERVICES).status == 401:
                raise Failure("needs-reconnecting")
            raise Refused()
        if answer.status == 403:
            raise Failure("home-assistant-blocks-my-agent")
        return answer

    def read(self, method, path, json=None):
        answer = self.ask(method, path, json)
        if answer.status >= 500:
            raise Failure("home-assistant-trouble")
        if answer.status != 200:
            raise Failure("home-assistant-lacks-this")
        try:
            return answer.json()
        except (ValueError, RecursionError):
            raise Failure("not-home-assistant") from None

    # What the home has.

    def states(self, again=False):
        """Every device the user may read."""
        if self._states is None or again:
            said = self.read("GET", STATES)
            if not isinstance(said, list):
                raise Failure("not-home-assistant")
            self._states = []
            for one in said:
                if isinstance(one, dict) and isinstance(one.get("entity_id"), str) and "." in one["entity_id"]:
                    has = one.get("attributes")
                    self._states.append({"entity_id": one["entity_id"], "state": str(one.get("state")),
                                         "attributes": has if isinstance(has, dict) else {}})
        return self._states

    def kinds(self, devices=None):
        counted = collections.Counter(kind_of(one) for one in (self.states() if devices is None else devices))
        return [{"kind": text(kind, NAME), "count": count} for kind, count in counted.most_common()]

    def room(self, words):
        """The room of this name and the ids of what's in it, or None. This
        address can also act, so this is the one request ever sent to it, and
        only Check the home may reach it."""
        answer = self.ask("POST", ROOM, {"name": "HassGetState", "data": {"area": words}})
        try:
            found = answer.json()["data"]["success"] if answer.status == 200 else []
            areas = [one["name"] for one in found if one["type"] == "area"]
            return (text(areas[0], NAME), {one["id"] for one in found if one["type"] == "entity"}) if areas else None
        except (ValueError, KeyError, TypeError, RecursionError):
            return None

    def items(self, device):
        """What's still to do on a list."""
        said = self.read("POST", LIST_ITEMS + "?return_response", {"entity_id": device["entity_id"]})
        try:
            items = said["service_response"][device["entity_id"]]["items"]
            return [str(one["summary"]) for one in items if one["status"] == "needs_action"]
        except (KeyError, TypeError):
            raise Failure("home-assistant-lacks-this") from None

    # What the home offers.

    def services(self):
        if self._services is None:
            said = self.read("GET", SERVICES)
            if not isinstance(said, list):
                raise Failure("not-home-assistant")
            self._services = {one["domain"]: one["services"] for one in said
                              if isinstance(one, dict) and isinstance(one.get("domain"), str) and isinstance(one.get("services"), dict)}
        return self._services

    def controllable(self, device):
        return any(isinstance(spec, dict) and "target" in spec for spec in self.services().get(kind_of(device), {}).values())

    def actions(self, kind, devices):
        """What Home Assistant offers for any of these devices, each action
        with its values. Only an action on a device is one, and only where
        words and numbers can say what it needs. The others are in
        self.beyond."""
        found = {}
        for action, spec in self.services().get(kind, {}).items():
            if not isinstance(spec, dict) or "target" not in spec or action.startswith("get_") or action == "toggle" and kind in NO_TOGGLE:
                continue
            targets = (spec["target"] or {}).get("entity") or [{}]
            targets = targets if isinstance(targets, list) else [targets]
            if not any(fits({"supported_features": one["supported_features"]} if one.get("supported_features") else None, devices) for one in targets):
                continue
            fields = fields_of(spec)
            simple = {name: field for name, field in fields.items()
                      if selector_of(field)[0] in SIMPLE and not selector_of(field)[1].get("multiple") and fits(field.get("filter"), devices)}
            if any(field.get("required") and name not in simple for name, field in fields.items()):
                self.beyond.add((kind, action))
                continue
            found[action] = simple
        return found

    def everyday_actions(self, kind, devices):
        """The part of actions() that the everyday tool does."""
        found = self.actions(kind, devices)
        if kind != "todo":
            return found
        return {action: {name: field for name, field in found[action].items() if kept is None or name in kept}
                for action, kept in LISTS.items() if action in found}

    def offers(self, devices):
        """What can be done with these devices, by kind and by side."""
        groups = collections.defaultdict(list)
        for device in devices:
            groups[kind_of(device), side_of(device)].append(device)
        offered = []
        for (kind, side), those in sorted(groups.items()):
            actions = self.actions(kind, those)
            if side == "everyday":
                everyday = self.everyday_actions(kind, those)
                offered.append((kind, "everyday", everyday))
                offered.append((kind, "sensitive", {name: fields for name, fields in actions.items() if name not in everyday}))
            else:
                offered.append((kind, "sensitive", actions))
        return [{"kind": kind, "control": side,
                 "actions": [{"action": action, "values": [said_of(*one) for one in fields.items()]} for action, fields in actions.items()]}
                for kind, side, actions in offered if actions]

    # What's said of one device.

    def shown(self, device, room=None):
        kind, has = kind_of(device), device["attributes"]
        state = device["state"] + (" %s" % has["unit_of_measurement"] if has.get("unit_of_measurement") else "")
        said = {"name": name_of(device), "id": text(device["entity_id"], 255), "state": text(state, STATE)}
        if room:
            said["room"] = room
        if has.get("device_class"):
            said["what"] = text(has["device_class"], NAME)
        if self.controllable(device):
            said["control"] = side_of(device)
        details = ["%s: %s" % (text(name, NAME), value) for name, value in measures(has).items()]
        if details:
            said["details"] = details[:30]
        return said

    def line(self, device):
        """A device on one line, for a long list."""
        return " | ".join(part.replace("|", "/") for part in (name_of(device), text(device["entity_id"], 255), self.shown(device)["state"]))


def measures(has):
    """What a device says of itself, on the scale that its actions take, with
    nothing that holds a picture, an address or a token."""
    found = {}
    for name, value in has.items():
        if name in HIDDEN or name.endswith(HIDDEN_ENDS) or value is None:
            continue
        if name == "brightness" and type(value) in (int, float):
            found["brightness_pct"] = round(value / 255 * 100)
        elif name == "hvac_modes" and isinstance(value, list):
            found[name] = text(", ".join(str(one) for one in value), DETAIL)
        elif isinstance(value, bool):
            found[name] = "true" if value else "false"
        elif type(value) in (int, float):
            found[name] = value
        elif isinstance(value, str) and len(value) <= DETAIL and "token=" not in value and "://" not in value and not value.startswith("/"):
            found[name] = text(value, DETAIL)
    return found


def opened(name):
    """The home of a call, or None and why. The program is told only that
    there are several homes, never which, and it never chooses one."""
    try:
        return Home(name), None
    except ValueError:
        # A name off the form that a connection's name has.
        return None, NO_SUCH_HOME
    except Failure as refused:
        if refused.code == "several":
            return None, SEVERAL_HOMES
        if refused.code == "no-connection" and name:
            return None, NO_SUCH_HOME
        raise


SEVERAL_HOMES = ("Nothing was looked at or done: you can use more than one home, and this call named none. If the account said which, call again with that "
                 "as the home, written as a name: for \"at the cabin\", Cabin. If it didn't, ask which. Never choose one.")
NO_SUCH_HOME = ("Nothing was looked at or done: no home that you can use goes by exactly that name, capitals included. "
                "If only one home is connected, leave the home out. Otherwise ask the account for its name.")
