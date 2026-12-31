"""What to say to the system, from how Tailscale's client stands.

It holds no connection and no clock of its own, so that each case can be tried
by itself.
"""
import datetime

# Where an administrator approves a machine, in a network that asks for it.
APPROVES = "https://login.tailscale.com/admin/machines"
# The seconds without a connection before it is said: a client that starts, or
# whose relay changes, is back sooner.
PATIENCE = 10
# How long before a sign-in ends a page to sign in again is asked for.
AGAIN = 14 * 24 * 3600
# How often a page is asked for while one is wanted. The client keeps one that
# still works, and gets another for one that doesn't.
ASKS_EVERY = 3600


class Heard:
    """What one look comes to. state is one of the network module's three, with
    what it is given, or None for nothing new."""

    def __init__(self):
        self.state, self.messages, self.asks_for_page = None, {}, False


class Watch:
    def __init__(self, now):
        # When the client was last connected, or began.
        self.well = now
        # Whether it is connected, and whether it was and lost its sign-in.
        self.connected, self.lost = False, False
        # When a page was last asked for. The client asks for one as it starts.
        self.asked = now

    def look(self, seen, published, today, now):
        """seen is the library's state, published whether an answer for a
        certificate was ever published, today the time and now a clock that
        only goes forward."""
        heard = Heard()
        heard.messages = {
            "approve-machine": seen["state"] == "NeedsMachineAuth",
            "own-relays": False,
            "certificates-off": False,
        }
        ends = moment(seen["ends"])
        if seen["state"] == "Running" and seen["online"] and seen["relayed"] and seen["address"]:
            if not self.connected:
                # A page wanted from here on is one to sign in again at.
                self.connected, self.lost, self.asked = True, False, None
            self.well = now
            self.running(heard, seen, published, ends, today, now)
        elif seen["state"] == "NeedsLogin":
            self.signed_out(heard, seen, ends, today, now)
        elif seen["state"] == "NeedsMachineAuth":
            heard.state = ("sign_in", {"page": APPROVES})
        elif now - self.well >= PATIENCE:
            heard.state = ("not_connected", {"why": "unreachable"})
            heard.messages["own-relays"] = seen["strange"] and seen["online"] and not seen["relayed"]
        return heard

    def running(self, heard, seen, published, ends, today, now):
        given = {"address": seen["address"]}
        # A name counts once a certificate can be had for it. One that had a
        # certificate stays the machine's name when they are turned off.
        name = seen["certified"] or (seen["name"] if published else "")
        if name:
            given["name"] = name
        heard.messages["certificates-off"] = published and not seen["certified"]
        if ends is not None:
            given["ends"] = ends
        if ends is not None and ends.timestamp() - today <= AGAIN:
            self.asks(heard, now)
            if seen["page"]:
                given["page"] = seen["page"]
        else:
            self.asked = None
        heard.state = ("connected", given)

    def signed_out(self, heard, seen, ends, today, now):
        if self.connected:
            # Why comes first, since the page that follows doesn't say it. The
            # client's own mark for an ended sign-in isn't set: the date tells.
            self.connected, self.lost, self.asked = False, True, None
            ended = ends is not None and ends.timestamp() <= today
            heard.state = ("not_connected", {"why": "ended" if ended else "removed"})
            self.asks(heard, now)
            return
        self.asks(heard, now)
        if seen["page"]:
            heard.state = ("sign_in", {"page": seen["page"]})
        elif now - self.well >= PATIENCE and not self.lost:
            heard.state = ("not_connected", {"why": "unreachable"})

    def asks(self, heard, now):
        if self.asked is None or now - self.asked >= ASKS_EVERY:
            heard.asks_for_page, self.asked = True, now


def moment(text):
    return datetime.datetime.fromisoformat(text) if text else None
