"""Check the home: it finds devices by any of their words, and changes
nothing.

An answer has two parts that are never mixed. `notes` are this program's own
words. `from_the_home` is what people and devices wrote there: names, states,
rooms and list items.
"""
import collections
import difflib
import re

import home as homes
from home import NAME, Refused, kind_of, name_of, text
from my_agent_sdk import log

# With at most FULL devices, each comes with its details. Up to SHORT, each is
# one line. More than that are counted, and the agent looks again.
FULL, SHORT = 20, 90
MOST_ROOMS_ASKED, MOST_LISTS, MOST_ITEMS = 10, 3, 200

# Words that say nothing about which device is meant.
STOP = frozenset("the a an of to for in on at is are and or our my we what which who how do does it i with all any every everything "
                 "anything something right now off please there home house device devices".split())

ONLY_COUNTS = "This says how many there are of each kind, not which. Look again with a word: a room, a name, or one of these kinds."
NOTHING_FOUND = ("Nothing has any of those words in its name, room or kind. It may have another name, so don't say that the home hasn't got it. "
                 "Look again with another word, or with one of these kinds.")
SOME_WORDS = "Nothing has all of those words, so these have some of them. What was meant may be here under another name."
ABOUT_ROOMS = "A device that nobody put in a room isn't listed under it. Look by its name or kind too."
TOO_MANY = "There are too many to list. Look again with one more word, such as a room or one of these kinds."
LINES = ("Each of short_devices is name | id | state, with the rest left out. For more about one, such as its brightness or what it plays, "
         "look for it by its full name.")
SHARED = ("Some devices share a name. Act on one only when the account said which. Otherwise ask, by room and not by id. "
          "To learn which is in a room, look with the room's name and this name.")
SENSITIVE = ("Nothing here can control what says sensitive, such as a lock, a garage door or a script. "
             "The account does that in Home Assistant itself. If it asked for other things too, do those now.")
LIST_REFUSED = "Home Assistant doesn't let the user this home is connected with read what's on a list. Trying again won't help."
ROOM_REFUSED = "Home Assistant doesn't let the user this home is connected with look by room. Look by a name or a kind."
MORE_ITEMS = "Only the first %d items of a list are given." % MOST_ITEMS


def stem(word):
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def words_of(said):
    """The words of a text, in any language, each without a plural's s."""
    return [stem(word) for word in re.findall(r"[^\W_]+", re.sub(r"\bto[- ]do\b", "todo", str(said).casefold()))]


def about(device):
    """The words a device is found by, apart from its room's."""
    kind = kind_of(device)
    return set(words_of(" ".join((str(device["attributes"].get("friendly_name") or ""), kind.replace("_", " "), kind.replace("_", ""),
                                  str(device["attributes"].get("device_class") or "").replace("_", " ")))))


def nearest(said, devices, most=5):
    """The names that look most like what was asked for, whole or by a word
    of theirs."""
    asked, scores = words_of(said), {}
    for name in {name_of(device) for device in devices}:
        alike = [likeness(said.casefold(), name.casefold())]
        alike += [likeness(one, word) for one in asked if one not in STOP for word in words_of(name)]
        scores[name] = max(alike)
    return [name for name in sorted(scores, key=lambda name: (-scores[name], name)) if scores[name] >= 0.5][:most]


def likeness(one, other):
    return difflib.SequenceMatcher(None, one, other).ratio()


def shared_names(devices):
    counted = collections.Counter((kind_of(device), name_of(device)) for device in devices)
    return ["%s (%s): %d" % (name, text(kind, NAME), count) for (kind, name), count in counted.items() if count > 1]


def check(words, name):
    home, why = homes.opened(name)
    if home is None:
        return {"notes": [why], "from_the_home": {}}
    said = looked(home, words)
    log.event("home.checked", found=said.get("found", 0))
    return dict(said, home=name) if name else said


def rooms_named(home, words):
    """The rooms that a run of the words names: {room: (its words, the ids of
    what's in it)}, and whether Home Assistant refused to say."""
    raw, found, asked = re.findall(r"[\w'’-]+", words), {}, []
    for size in range(min(4, len(raw)), 0, -1):
        for start in range(len(raw) - size + 1):
            run = " ".join(raw[start:start + size])
            if any(word not in STOP for word in words_of(run)) and run not in asked:
                asked.append(run)
    for run in asked[:MOST_ROOMS_ASKED]:
        try:
            room = home.room(run)
        except Refused:
            return found, True
        if room and room[0] not in found:
            found[room[0]] = (set(words_of(run)), room[1])
    return found, False


def looked(home, words):
    wanted = [word for word in dict.fromkeys(words_of(words)) if word not in STOP]
    devices = home.states()
    if not wanted:
        return {"notes": [ONLY_COUNTS], "from_the_home": {"kinds": home.kinds()}}
    rooms, refused = rooms_named(home, words)
    notes = [ROOM_REFUSED] if refused else []
    # Only what the user may read is listed: the look by room doesn't check.
    matched = []
    for device in devices:
        inside = [(room, its) for room, (its, ids) in rooms.items() if device["entity_id"] in ids]
        hay = about(device).union(*(its for _, its in inside))
        met = [word for word in wanted if word in hay]
        if met:
            matched.append((len(met), inside[0][0] if inside else None, device))
    if not matched:
        return {"found": 0, "notes": [NOTHING_FOUND] + notes,
                "from_the_home": {"nearest_names": nearest(words, devices), "kinds": home.kinds()}}
    best = max(count for count, _, _ in matched)
    found = sorted(((room, device) for count, room, device in matched if count == best), key=lambda one: kind_of(one[1]))
    if best < len(wanted):
        notes.append(SOME_WORDS)
    told = {}
    if rooms:
        notes.append(ABOUT_ROOMS)
        told["rooms"] = sorted(rooms)
    only = [device for _, device in found]
    if len(found) > SHORT:
        return {"found": len(found), "notes": [TOO_MANY] + notes, "from_the_home": dict(told, kinds=home.kinds(only))}
    # A long list keeps the details of what can be controlled, where that's little.
    control = [device["entity_id"] for device in only if home.controllable(device)]
    whole = [(room, device) for room, device in found
             if len(found) <= FULL or len(control) <= FULL and device["entity_id"] in control]
    if whole:
        told["devices"] = [home.shown(device, room) for room, device in whole]
    if len(whole) < len(found):
        kept = {device["entity_id"] for _, device in whole}
        told["short_devices"] = [home.line(device) for device in only if device["entity_id"] not in kept]
        notes.append(LINES)
    offers = home.offers(only)
    if offers:
        told["actions"] = offers
        if any(one["control"] == "sensitive" for one in offers):
            notes.append(SENSITIVE)
    same = shared_names(only)
    if same:
        told["same_names"] = same
        notes.append(SHARED)
    lists = [device for device in only if kind_of(device) == "todo"]
    if 0 < len(lists) <= MOST_LISTS:
        try:
            told["lists"] = [listed(home, device) for device in lists]
            if any(len(one["items"]) == MOST_ITEMS for one in told["lists"]):
                notes.append(MORE_ITEMS)
        except Refused:
            notes.append(LIST_REFUSED)
    return {"found": len(found), "notes": notes, "from_the_home": told}


def listed(home, device, items=None):
    items = home.items(device) if items is None else items
    return {"name": name_of(device), "id": text(device["entity_id"], 255), "items": [text(one, homes.ITEM) for one in items[:MOST_ITEMS]]}
