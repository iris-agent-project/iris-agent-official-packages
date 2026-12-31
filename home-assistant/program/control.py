"""Control everyday things: one of Home Assistant's own actions, on the
devices a call names and no others.

What a call may do is held here, before anything is sent, and no wording has
to hold it: only everyday kinds, only the kind named, only devices that were
named, and only what each can take. An action is sent once. The answer is what
the home shows afterwards.
"""
import re
import time

import home as homes
from home import EVERYDAY, Refused, kind_of, measures, name_of, selector_of, side_of, text
from look import listed, nearest, shared_names
from my_agent_sdk import Failure, log

# When the home is read again after an action, in seconds after the one before.
LOOKS = (0, 0.4, 0.6, 1.0, 1.4)
MOVING = ("opening", "closing")
# With at most this many devices, the answer describes each.
DESCRIBED = 6
MOST_NAMES = 20
# How a program's request ends when it left and no answer came back.
LOST = ("unreachable", "bad-response", "too-large")
AMOUNT = re.compile(r"\s*([+-]?\d+(?:[.,]\d+)?)\s*(?:%|°?[^\W\d_]{0,12})\s*")
TRUE, FALSE = ("true", "yes", "on", "1"), ("false", "no", "off", "0")
# The same thing by the name that Home Assistant shows it under.
SHOWN_AS = {"position": "current_position", "tilt_position": "current_tilt_position"}

NONE_DONE = "Nothing was done. "
NO_SUCH_KIND = NONE_DONE + "This home has no such kind of device. These are its kinds."
NO_SUCH_DEVICE = NONE_DONE + "No device of that kind goes by exactly that name. Look with check_the_home for the exact name and kind."
OTHER_KIND = NONE_DONE + "No device of that kind has that name. One of another kind does: give its own kind, if that's what was meant."
SAME_NAME = NONE_DONE + ("Several devices share that name. Look with a room's name and this name to see which is where, then give the id. "
                         "If the account didn't say which one, ask.")
SENSITIVE = NONE_DONE + ("That isn't an everyday thing, so this tool never acts on it. No tool here can yet: "
                         "the account does it in Home Assistant itself.")
NO_DEVICE = NONE_DONE + ("No device was named. Look with check_the_home and give the devices. "
                         "Only if the account asked for every one of this kind in the whole home, say every_one.")
BOTH = NONE_DONE + "Give the devices, or every_one, and not both."
EVERY_LIST = NONE_DONE + "Name one list."
NO_SUCH_ACTION = NONE_DONE + "These devices don't have that action. These are the ones they have."
BEYOND = NONE_DONE + ("Home Assistant has that action, and this extension can't do it: it needs more than words and numbers. "
                      "These are the ones it can do.")
NO_SUCH_VALUE = NONE_DONE + "This action takes no such value. These are the ones it takes."
TWICE = NONE_DONE + "A value was given twice."
VALUE_MISSING = NONE_DONE + "This action needs a value that wasn't given. These are the ones it takes."
BAD_VALUE = NONE_DONE + "A value isn't one that this action takes. These are the ones it takes, with their limits."
NONE_CAN = NONE_DONE + "None of these devices can do that with those values. This is what they can do."
ONLY_TICKS = NONE_DONE + "On a list, this tool adds an item, or ticks one off with the status completed."
NO_SUCH_ITEM = NONE_DONE + "The list has no such item left to do. This is what it has."
USER_REFUSED = NONE_DONE + "Home Assistant refused: the user this home is connected with may not do that. Trying again won't help."
HOME_REFUSED = NONE_DONE + "Home Assistant didn't take this action with these values."
LOST_ANSWER = ("It isn't known whether this happened: the action was sent once, and Home Assistant's answer didn't come or said that something "
               "went wrong. Say so, with what the home shows now. Don't send it again unless the account asks.")
UNREAD = "The action was sent, and then the home couldn't be read. It isn't known what it shows now. Say so."
LEFT_OUT = ("Home Assistant says that those in left_out can't do this, or can't take one of these values, such as a brightness for a lamp that only "
            "goes on and off. So nothing was sent to them, and trying again won't help.")
UNAVAILABLE = "Home Assistant can't reach those in unavailable, so nothing was seen to happen there."
UNCHANGED = "Those in unchanged show the same as before. They were already so, or it didn't happen."
STILL_MOVING = "What says opening or closing is still moving. Say that, not that it's done."
OTHER_VALUE = "Those in other_value show another value than the one asked for. Say what they show."
DONE = "This is what the home shows afterwards. Tell the account that, not what was asked for."


class No(Exception):
    """A call that does nothing: why, and what the home says that helps."""

    def __init__(self, why, **told):
        super().__init__(why)
        self.why, self.told = why, told


def act(action, kind, devices, every_one, values, name):
    home, why = homes.opened(name)
    if home is None:
        said = {"outcome": "nothing-done", "notes": [NONE_DONE + why], "from_the_home": {}}
    else:
        try:
            said = done(home, action.strip().lower(), kind.strip().lower(), list(devices), every_one, list(values))
        except No as no:
            said = {"outcome": "nothing-done", "notes": [no.why], "from_the_home": no.told}
        except Refused:
            said = {"outcome": "nothing-done", "notes": [USER_REFUSED], "from_the_home": {}}
    log.event("control." + said["outcome"])
    return dict(said, home=name) if name else said


def named(home, kind, wanted):
    """The devices of the kind that these names or ids say, each once. A name
    that no device has, or that several have, names none of them."""
    those, found = [one for one in home.states() if kind_of(one) == kind], []
    for want in wanted:
        said = " ".join(want.split()).casefold()
        match = [one for one in those if one["entity_id"] == said] or [one for one in those if name_of(one).casefold() == said]
        if not match:
            others = [one for one in home.states() if name_of(one).casefold() == said or one["entity_id"] == said]
            if others:
                raise No(OTHER_KIND, devices=[home.shown(one) for one in others[:DESCRIBED]])
            raise No(NO_SUCH_DEVICE, nearest_names=nearest(want, those, 4))
        if len(match) > 1:
            raise No(SAME_NAME, same_names=shared_names(match), devices=[home.shown(one) for one in match[:DESCRIBED]])
        found += [one for one in match if one not in found]
    return found


def chosen(home, kind, wanted, every_one):
    """The devices a call is about, held to the everyday ones."""
    those = [one for one in home.states() if kind_of(one) == kind]
    if not those:
        raise No(NO_SUCH_KIND, kinds=home.kinds()[:60])
    if kind not in EVERYDAY + ("cover", "todo"):
        raise No(SENSITIVE)
    if every_one and wanted:
        raise No(BOTH)
    if not every_one and not wanted:
        raise No(NO_DEVICE)
    if every_one and kind == "todo":
        raise No(EVERY_LIST)
    found = [one for one in those if side_of(one) == "everyday"] if every_one else named(home, kind, wanted)
    sensitive = [one for one in found if side_of(one) != "everyday"]
    if sensitive or not found:
        raise No(SENSITIVE, devices=[home.shown(one) for one in (sensitive or those)[:DESCRIBED]])
    return found


def value_of(field, given):
    """A value as the action takes it. One outside its limits is refused."""
    form, limits = selector_of(field)
    if form in ("number", "color_temp"):
        read = AMOUNT.fullmatch(given)
        if not read:
            raise ValueError
        amount = float(read.group(1).replace(",", "."))
        low, high = limits.get("min"), limits.get("max")
        if low is not None and amount < low or high is not None and amount > high:
            raise ValueError
        if limits.get("step") == 1 and amount != int(amount):
            raise ValueError
        return int(amount) if amount == int(amount) else amount
    if form == "boolean":
        said = given.strip().lower()
        if said not in TRUE + FALSE:
            raise ValueError
        return said in TRUE
    options = homes.options_of(limits)
    if form == "select" and options and not limits.get("custom_value"):
        for option in options:
            if option.casefold() == given.strip().casefold():
                return option
        raise ValueError
    return given


def done(home, action, kind, wanted, every_one, values):
    found = chosen(home, kind, wanted, every_one)
    offered = home.everyday_actions(kind, found)
    if action not in offered:
        raise No(BEYOND if (kind, action) in home.beyond else NO_SUCH_ACTION, actions=home.offers(found))
    this = [{"kind": kind, "control": "everyday",
             "actions": [{"action": action, "values": [homes.said_of(*one) for one in offered[action].items()]}]}]
    given = {}
    for one in values:
        if one["name"] in given:
            raise No(TWICE)
        given[one["name"]] = one["value"]
    if any(name not in offered[action] for name in given):
        raise No(NO_SUCH_VALUE, actions=this)
    # Home Assistant refuses a whole list for one device that can't do the
    # action, and drops a value that a device can't take and does the rest.
    can = []
    for one in found:
        its = home.everyday_actions(kind, [one])
        if action in its and all(name in its[action] for name in given):
            can.append(one)
    left_out = [one for one in found if one not in can]
    if not can:
        raise No(NONE_CAN, actions=home.offers(found))
    if any(field.get("required") and name not in given for name, field in offered[action].items()):
        raise No(VALUE_MISSING, actions=this)
    try:
        body = {name: value_of(offered[action][name], value) for name, value in given.items()}
    except ValueError:
        raise No(BAD_VALUE, actions=this) from None
    said = on_a_list(home, action, can, body) if kind == "todo" else on_devices(home, kind, action, can, body)
    if left_out:
        said["notes"].append(LEFT_OUT)
        said["from_the_home"]["left_out"] = names(left_out)
    return said


def names(devices):
    return [name_of(one) for one in devices[:MOST_NAMES]] + (["and %d more" % (len(devices) - MOST_NAMES)] if len(devices) > MOST_NAMES else [])


def sent(home, kind, action, body):
    """Sends an action, once, to the address of its kind. True when Home
    Assistant took it, and False when what became of it isn't known."""
    try:
        answer = home.ask("POST", "/api/services/%s/%s" % (kind, action), body)
    except Failure as failed:
        if failed.code in LOST:
            return False
        raise
    if answer.status == 200:
        return True
    if answer.status >= 500:
        return False
    raise No(HOME_REFUSED, **reason(answer))


def reason(answer):
    """Home Assistant's own reason, as its words."""
    try:
        said = answer.json().get("message")
    except (ValueError, AttributeError, RecursionError):
        said = None
    return {"reason": text(said, 300)} if isinstance(said, str) and said else {}


def on_a_list(home, action, lists, body):
    if len(lists) != 1:
        raise No(EVERY_LIST)
    here, before = lists[0], home.items(lists[0])
    if action == "update_item":
        if str(body.setdefault("status", "completed")) != "completed":
            raise No(ONLY_TICKS)
        match = [one for one in before if one.casefold() == str(body["item"]).strip().casefold()]
        if not match:
            raise No(NO_SUCH_ITEM, lists=[listed(home, here, before)])
        body["item"] = match[0]
    took = sent(home, "todo", action, dict(body, entity_id=[here["entity_id"]]))
    try:
        after = home.items(here)
    except (Failure, Refused):
        return {"outcome": "not-known", "notes": [UNREAD], "from_the_home": {}}
    told = {"lists": [listed(home, here, after)]}
    if not took:
        return {"outcome": "not-known", "notes": [LOST_ANSWER], "from_the_home": told}
    if after == before:
        return {"outcome": "no-change-seen", "notes": [DONE, UNCHANGED], "from_the_home": dict(told, unchanged=[name_of(here)])}
    return {"outcome": "changed", "notes": [DONE], "from_the_home": told}


def core(device):
    """What a change shows in. A time that moves by itself isn't one."""
    return device["state"], {name: value for name, value in device["attributes"].items() if not name.endswith(("_at", "_time"))}


def on_devices(home, kind, action, devices, body):
    before = {one["entity_id"]: one for one in devices}
    took = sent(home, kind, action, dict(body, entity_id=list(before)))
    now = {}
    try:
        for wait in LOOKS:
            time.sleep(wait)
            now = {one["entity_id"]: one for one in home.states(again=True) if one["entity_id"] in before}
            if all(core(one) != core(before[id]) or one["state"] == "unavailable" for id, one in now.items()):
                break
    except (Failure, Refused):
        if not now:
            return {"outcome": "not-known", "notes": [UNREAD], "from_the_home": {}}
    shown = list(now.values())
    told = {"devices": [home.shown(one) for one in shown]} if len(shown) <= DESCRIBED else {"states": counted(shown)}
    if not took:
        return {"outcome": "not-known", "notes": [LOST_ANSWER], "from_the_home": told}
    unavailable = [one for one in shown if one["state"] == "unavailable"]
    unchanged = [one for one in shown if one["state"] != "unavailable" and core(one) == core(before[one["entity_id"]])]
    moving = [one for one in shown if one["state"] in MOVING]
    other = [one for one in shown if one not in unavailable and one not in moving and shows_another(one, body)]
    notes = [DONE]
    for those, name, note in ((unavailable, "unavailable", UNAVAILABLE), (unchanged, "unchanged", UNCHANGED), (other, "other_value", OTHER_VALUE)):
        if those:
            told[name] = names(those)
            notes.append(note)
    if moving:
        notes.append(STILL_MOVING)
    still = len(unavailable) + len(unchanged) + len(before) - len(now)
    outcome = "changed" if not still else "partly-changed" if still < len(before) else "no-change-seen"
    return {"outcome": outcome, "notes": notes, "from_the_home": told}


def shows_another(device, body):
    """Whether a number the call gave isn't the one the device now shows."""
    shows = measures(device["attributes"])
    for name, asked in body.items():
        seen = shows.get(name, shows.get(SHOWN_AS.get(name)))
        if type(asked) in (int, float) and type(seen) in (int, float) and abs(asked - seen) > (0.02 if abs(asked) <= 1 and abs(seen) <= 1 else 1):
            return True
    return False


def counted(devices):
    found = {}
    for one in devices:
        state = text(one["state"], homes.STATE)
        found[state] = found.get(state, 0) + 1
    return [{"state": state, "count": count} for state, count in found.items()]
