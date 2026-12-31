"""The Tailscale package's program: it keeps this machine in a Tailscale
network, and says how that stands.

Tailscale's own client does the joining, in the library beside this file. The
library passes each connection from the network to the front by itself. This
program starts it, looks at it once a second, and tells the system what
changed. What to say is worked out in says.py.
"""
import json
import os
import threading
import time

from my_agent_sdk import Failure, log, network

import library
import says

# The seconds between looks at the client.
LOOKS_EVERY = 1


class Machine:
    """This machine in the network."""

    def __init__(self):
        self.client = None
        self.said = None
        self.messages = {}
        # The client's identity as it gave it last, and whether an answer for
        # a certificate was ever published, which is kept beside it.
        self.identity, self.published = None, False
        self.lock = threading.Lock()

    def start(self, identity, name):
        kept = opened(identity)
        self.identity, self.published = kept["identity"], kept["published"]
        self.client = library.Client()
        if self.client.start(self.identity, name, network.front_path()):
            raise Failure("failed")
        threading.Thread(target=self.watched, daemon=True).start()

    def watched(self):
        try:
            self.watch()
        except Exception:
            # A program that says nothing more looks well and isn't. The system
            # starts one that ends again.
            log.event("tailscale.watch-failed")
            os._exit(1)

    def watch(self):
        watched = says.Watch(time.monotonic())
        while True:
            self.keep()
            state = self.client.state()
            if state is not None:
                heard = watched.look(state, self.published, time.time(), time.monotonic())
                if heard.asks_for_page:
                    self.client.sign_in()
                self.say(heard)
            time.sleep(LOOKS_EVERY)

    def say(self, heard):
        """Tells the system what changed since it was last told."""
        if heard.state is not None and heard.state != self.said:
            what, given = heard.state
            getattr(network, what)(**given)
            self.said = heard.state
        for id, on in heard.messages.items():
            if self.messages.get(id, False) != on:
                network.message(id, on)
                self.messages[id] = on

    def keep(self):
        """Hands the system the identity, when it changed."""
        with self.lock:
            changed = self.client.identity()
            if changed is not None:
                self.identity = changed
                network.keep(closed(self.identity, self.published))

    def publish(self, answer):
        code = self.client.publish(answer)
        if code:
            raise Failure(code)
        with self.lock:
            if not self.published:
                self.published = True
                if self.identity is not None:
                    network.keep(closed(self.identity, True))


def closed(identity, published):
    """What the system keeps for this package, as bytes."""
    return json.dumps({"identity": identity, "published": published}, separators=(",", ":")).encode("ascii")


def opened(kept):
    """What closed made. Anything else is no identity, and the machine then
    signs in as a new one."""
    try:
        held = json.loads(kept)
        if isinstance(held["identity"], dict) and isinstance(held["published"], bool):
            return held
    except (TypeError, ValueError, KeyError):
        pass
    return {"identity": None, "published": False}


machine = Machine()


@network.on("start")
def start(identity, name):
    machine.start(identity, name)


@network.on("publish")
def publish(answer):
    machine.publish(answer)


@network.on("sign-out")
def sign_out():
    code = machine.client.sign_out()
    if code:
        raise Failure(code)


@network.on("stop")
def stop():
    # The last second's identity.
    if machine.client is not None:
        machine.keep()


network.run()
