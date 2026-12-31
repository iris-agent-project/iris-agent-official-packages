"""The Tailscale package: its manifest and conformance run, what its program
decides to say, and the program with its library in a network that doesn't
exist.

The library is built for Linux, so a test that starts the program is skipped
elsewhere. The tests of a whole network need the stand-in too, a program that
build/tailscale/README.md says how to build: TAILSCALE_STANDIN names it.
"""
import base64
import datetime
import importlib.util
import json
import os
import shutil
import signal
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from my_agent_sdk_dev import conformance
from my_agent_sdk_dev import definition
from my_agent_sdk_dev import folder as package_folder
from my_agent_sdk_dev import mcp_client
from my_agent_sdk_dev import view
from tests import support as base

FOLDER = base.package("tailscale")
STANDIN = os.environ.get("TAILSCALE_STANDIN")
NAME = "my-agent.tail0a1b2c.ts.net"
DAY = 24 * 3600


def starts_the_library(case):
    return base.starts_a_program(unittest.skipUnless(sys.platform == "linux", "Tailscale's library is built for Linux.")(case))


def judged():
    return package_folder.judge(FOLDER, definition.load(), official=True)


def loaded(name):
    spec = importlib.util.spec_from_file_location("tailscale_" + name, os.path.join(FOLDER, "program", name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


says = loaded("says")


class Package(unittest.TestCase):
    def test_it_is_taken_as_an_official_package_alone(self):
        verdict, _ = judged()
        self.assertTrue(verdict["ok"], verdict)
        verdict, _ = package_folder.judge(FOLDER, definition.load())
        self.assertEqual((verdict["ok"], verdict.get("code")), (False, "compiled-file"))

    def test_it_reaches_its_three_and_not_the_log_service(self):
        way_in = base.declared(FOLDER)["wayIn"]
        self.assertEqual(way_in["reaches"], [
            "login.tailscale.com", "controlplane.tailscale.com", {"under": "tailscale.com", "startsWith": "derp"}])

    def test_each_message_it_may_say_is_declared(self):
        declared = {one["id"] for one in base.declared(FOLDER)["wayIn"]["messages"]}
        for state in ("Running", "NeedsLogin", "NeedsMachineAuth", "Starting"):
            heard = says.Watch(0).look(seen(state=state), False, 0, 0)
            self.assertEqual(set(heard.messages), declared)


def seen(**given):
    """The library's state, of a machine that has only begun."""
    held = {"state": "NoState", "page": "", "address": "", "name": "", "certified": "", "ends": "", "online": False,
            "relayed": False, "strange": False}
    held.update(given)
    return held


def running(**given):
    return seen(**dict({"state": "Running", "online": True, "address": "100.64.0.1", "name": NAME, "relayed": True}, **given))


def at(moment):
    return datetime.datetime.fromtimestamp(moment, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Says(unittest.TestCase):
    """What it says, from how the client stands."""

    def setUp(self):
        self.now, self.today, self.published = 100.0, 1_800_000_000, False
        self.watch = says.Watch(self.now)

    def look(self, state, after=1):
        self.now += after
        self.today += after
        return self.watch.look(state, self.published, self.today, self.now)

    def test_a_new_machine_is_signed_in(self):
        self.assertIsNone(self.look(seen()).state)
        self.assertIsNone(self.look(seen(state="NeedsLogin")).state)
        heard = self.look(seen(state="NeedsLogin", page="https://login.tailscale.com/a/1"))
        self.assertEqual(heard.state, ("sign_in", {"page": "https://login.tailscale.com/a/1"}))
        self.assertFalse(heard.asks_for_page)
        # Connected to Tailscale and to no relay yet.
        self.assertIsNone(self.look(seen(state="Starting", online=True)).state)
        self.assertEqual(self.look(running()).state, ("connected", {"address": "100.64.0.1"}))

    def test_a_page_nobody_opened_is_asked_for_again(self):
        waits = seen(state="NeedsLogin", page="https://login.tailscale.com/a/1")
        self.assertFalse(self.look(waits).asks_for_page)
        self.assertTrue(self.look(waits, after=3600).asks_for_page)
        self.assertFalse(self.look(waits).asks_for_page)

    def test_a_network_that_does_not_answer(self):
        for state in ("NoState", "NeedsLogin", "Starting"):
            self.setUp()
            self.assertIsNone(self.look(seen(state=state), after=5).state)
            self.assertEqual(self.look(seen(state=state), after=5).state, ("not_connected", {"why": "unreachable"}))

    def test_a_short_loss_is_not_said_and_a_longer_one_is(self):
        self.look(running())
        self.assertIsNone(self.look(running(online=False), after=9).state)
        self.assertEqual(self.look(running(online=False)).state, ("not_connected", {"why": "unreachable"}))
        self.assertEqual(self.look(running()).state[0], "connected")
        # Tailscale answers, and no relay does.
        self.assertIsNone(self.look(running(relayed=False), after=9).state)
        self.assertEqual(self.look(running(relayed=False)).state, ("not_connected", {"why": "unreachable"}))

    def test_an_ended_sign_in_and_a_removed_machine(self):
        for ends, why in ((-5, "ended"), (90 * DAY, "removed"), (None, "removed")):
            self.setUp()
            self.look(running())
            gone = seen(state="NeedsLogin", ends="" if ends is None else at(self.today + ends))
            heard = self.look(gone)
            self.assertEqual(heard.state, ("not_connected", {"why": why}))
            self.assertTrue(heard.asks_for_page)
            # Why it is off isn't said over while no page comes.
            heard = self.look(gone, after=60)
            self.assertIsNone(heard.state)
            self.assertFalse(heard.asks_for_page)
            self.assertEqual(self.look(dict(gone, page="https://login.tailscale.com/a/2")).state[0], "sign_in")
            self.assertEqual(self.look(running()).state[0], "connected")

    def test_a_sign_in_that_ends_soon_offers_a_page(self):
        far = self.look(running(ends=at(self.today + 30 * DAY), page="https://login.tailscale.com/a/3"))
        self.assertFalse(far.asks_for_page)
        self.assertNotIn("page", far.state[1])
        soon = at(self.today + 13 * DAY)
        heard = self.look(running(ends=soon))
        self.assertTrue(heard.asks_for_page)
        self.assertEqual(says.moment(soon), heard.state[1]["ends"])
        heard = self.look(running(ends=soon, page="https://login.tailscale.com/a/3"))
        self.assertFalse(heard.asks_for_page)
        self.assertEqual(heard.state[1]["page"], "https://login.tailscale.com/a/3")

    def test_a_page_is_asked_for_as_soon_as_the_end_is_near(self):
        soon = at(self.today + 13 * DAY)
        # Straight after a start, and once a sign-in with no end is given one.
        self.assertTrue(self.look(running(ends=soon)).asks_for_page)
        self.setUp()
        self.assertFalse(self.look(running()).asks_for_page)
        self.assertTrue(self.look(running(ends=soon)).asks_for_page)

    def test_a_name_counts_once_it_can_have_a_certificate(self):
        self.assertNotIn("name", self.look(running()).state[1])
        self.assertEqual(self.look(running(certified=NAME)).state[1]["name"], NAME)
        self.published = True
        heard = self.look(running(certified=NAME))
        self.assertFalse(heard.messages["certificates-off"])
        heard = self.look(running())
        self.assertEqual((heard.state[1]["name"], heard.messages["certificates-off"]), (NAME, True))

    def test_a_network_that_approves_machines(self):
        heard = self.look(seen(state="NeedsMachineAuth", online=True))
        self.assertEqual(heard.state, ("sign_in", {"page": says.APPROVES}))
        self.assertTrue(heard.messages["approve-machine"])
        self.assertFalse(self.look(running()).messages["approve-machine"])

    def test_a_network_with_only_its_own_relays(self):
        self.assertFalse(self.look(running(relayed=False, strange=True)).messages["own-relays"])
        heard = self.look(running(relayed=False, strange=True), after=10)
        self.assertEqual(heard.state, ("not_connected", {"why": "unreachable"}))
        self.assertTrue(heard.messages["own-relays"])
        self.assertFalse(self.look(running(strange=True)).messages["own-relays"])


@starts_the_library
class Run(unittest.TestCase):
    def test_the_conformance_run_passes(self):
        report = conformance.check(FOLDER, official=True)
        self.assertTrue(report["ok"], json.dumps(report, indent=1))


class Echo(socketserver.BaseRequestHandler):
    """A front that answers what it was sent."""

    def handle(self):
        while chunk := self.request.recv(65536):
            self.request.sendall(chunk)


class Front(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


@starts_the_library
@unittest.skipUnless(STANDIN, "TAILSCALE_STANDIN names no stand-in.")
class Network(unittest.TestCase):
    """The program and its library in the stand-in network, by the system's
    own exchange."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="ts-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.standin = subprocess.Popen([STANDIN, self.folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.ended)
        self.given = json.loads(self.standin.stdout.readline())
        verdict, (entries, chosen) = judged()
        contents = sorted((entry.path.decode("utf-8"), entry.content()) for entry in entries)
        self.view = view.View(contents, chosen["layout"]["program"]["python"])
        self.addCleanup(self.view.close)
        path = os.path.join(self.folder, "front")
        front = Front(path, Echo)
        self.addCleanup(front.server_close)
        self.addCleanup(front.shutdown)
        threading.Thread(target=front.serve_forever, daemon=True).start()
        self.env = dict(self.view.environment(self.given["proxy"], front=path), SSL_CERT_FILE=self.given["authority"])
        self.program, self.identity, self.messages = None, None, {}

    def ended(self):
        self.standin.kill()
        self.standin.wait()
        self.standin.stdin.close()
        self.standin.stdout.close()

    def tell(self, do, **given):
        self.standin.stdin.write(json.dumps(dict(given, do=do)).encode("ascii") + b"\n")
        self.standin.stdin.flush()
        answer = json.loads(self.standin.stdout.readline())
        self.assertNotIn("error", answer, do)
        return answer.get("is")

    def start(self):
        self.program = mcp_client.Program([self.view.interpreter, "-E", "-s", "-B", self.view.program], self.view.scratch, self.env)
        self.addCleanup(self.program.stop)
        self.assertEqual(self.ask("start", identity=self.identity, name="my-agent"), {"done": True})

    def ask(self, what, **given):
        return self.program.ask("my-agent/" + what, given)["result"]

    def taken(self, one):
        """Keeps what a notification hands over, as the system does, and
        answers what it said: a state, a message's id and whether it is on, or
        None for the identity."""
        params = one["params"]
        if one["method"] == "my-agent/identity":
            self.identity = params["identity"]
            return None
        if one["method"] == "my-agent/message":
            self.messages[params["id"]] = params["on"]
            return params["id"], params["on"]
        return params

    def until(self, wanted, within):
        """What the program says until wanted, in order."""
        end, said = time.monotonic() + within, []
        while True:
            one = self.program.hear(max(0, end - time.monotonic()))
            self.assertIsNotNone(one, "It said only %s." % said)
            taken = self.taken(one)
            if taken is not None:
                said.append(taken)
                if wanted(taken):
                    return said

    def hears(self, state, within=30, **given):
        """The state it says next with what is given, and all that it said
        until then."""
        said = self.until(lambda one: isinstance(one, dict) and one["state"] == state and all(
            one.get(key) == value for key, value in given.items()), within)
        return said[-1], said

    def hears_message(self, id, on, within=30):
        if self.messages.get(id, False) != on:
            self.until(lambda one: one == (id, on), within)

    def joined(self):
        self.start()
        page = self.hears("sign-in")[0]["page"]
        self.assertTrue(page.startswith("https://login.tailscale.com/"), page)
        self.tell("sign-in", page=page)
        return self.hears("connected")[0]

    def stopped(self):
        self.assertEqual(self.program.signal(signal.SIGTERM, 5), 0)
        # What it said as it stopped, its last identity among it.
        try:
            while one := self.program.hear(0):
                self.taken(one)
        except mcp_client.Wrong as wrong:
            self.assertEqual(wrong.code, "program-ended")

    def test_a_phone_reaches_the_front_and_nothing_else(self):
        said = self.joined()
        self.assertEqual(set(said), {"state", "address"})
        self.assertEqual(self.tell("phone", address=said["address"], bytes=3_000_000), 3_000_000)
        self.assertEqual(self.tell("phone", address=said["address"], bytes=100_000, at_once=30), 30 * 100_000)
        for port in (22, 80, 8471):
            self.assertIs(self.tell("phone-port", address="%s:%d" % (said["address"], port)), False)
        # Two relays, and Tailscale. The phone goes by the same proxy.
        self.assertEqual(self.tell("asked"), [
            "CONNECT controlplane.tailscale.com:443", "CONNECT derp1.tailscale.com:443", "CONNECT derp2.tailscale.com:443"])

    def test_it_comes_back_as_the_same_machine(self):
        first = self.joined()
        self.stopped()
        self.start()
        said, before = self.hears("connected")
        self.assertEqual((said["address"], before), (first["address"], [said]))
        self.assertEqual(self.tell("machines"), ["my-agent"])

    def test_a_sign_in_that_ends(self):
        self.joined()
        # Within 14 days a page comes, with nothing cut off.
        soon = self.tell("ends", seconds=13 * DAY)
        said, before = self.hears("connected", ends=soon)
        while "page" not in said:
            said, more = self.hears("connected", ends=soon)
            before += more
        self.assertTrue(said["page"].startswith("https://login.tailscale.com/"), said)
        self.assertEqual({one["state"] for one in before}, {"connected"})
        self.assertEqual(self.tell("phone", address=said["address"], bytes=1000), 1000)

    def test_an_ended_sign_in_is_signed_in_again(self):
        first = self.joined()
        self.tell("ends", seconds=-5)
        _, before = self.hears("sign-in")
        self.assertIn({"state": "not-connected", "why": "ended"}, before)
        self.tell("sign-in", page=before[-1]["page"])
        self.assertEqual(self.hears("connected")[0]["address"], first["address"])

    def test_a_removed_machine_is_signed_in_again(self):
        self.joined()
        self.tell("ends", seconds=90 * DAY)
        self.hears("connected")
        self.tell("remove")
        _, before = self.hears("sign-in", within=50)
        self.assertIn({"state": "not-connected", "why": "removed"}, before)
        self.tell("sign-in", page=before[-1]["page"])
        self.hears("connected")

    def test_the_internet_goes_and_comes_back(self):
        first = self.joined()
        self.tell("down", on=True)
        _, before = self.hears("not-connected", why="unreachable")
        self.assertEqual(self.ask("publish", answer="made-up"), {"done": False, "code": "unreachable"})
        self.tell("down", on=False)
        self.assertEqual(self.hears("connected", within=60)[0]["address"], first["address"])

    def test_an_answer_for_a_certificate(self):
        self.joined()
        self.assertEqual(self.ask("publish", answer="made-up_1"), {"done": False, "code": "refused"})
        self.tell("names", on=True)
        self.hears("connected", name=NAME)
        for answer in ("made-up_1", "made-up_2"):
            self.assertEqual(self.ask("publish", answer=answer), {"done": True})
        self.assertEqual(self.tell("published"), ["_acme-challenge.%s TXT made-up_%d" % (NAME, n) for n in (1, 2)])
        self.tell("names", on=False)
        self.hears_message("certificates-off", True)
        # It says so again after a restart, and keeps the name.
        self.stopped()
        self.messages = {}
        self.start()
        self.hears("connected", name=NAME)
        self.hears_message("certificates-off", True)
        self.tell("names", on=True)
        self.hears_message("certificates-off", False)

    def test_a_network_that_approves_machines(self):
        self.tell("asks-approval", on=True)
        self.start()
        self.tell("sign-in", page=self.hears("sign-in")[0]["page"])
        self.hears("sign-in", page=says.APPROVES)
        self.hears_message("approve-machine", True)
        self.tell("approve")
        self.hears("connected")
        self.hears_message("approve-machine", False)

    def test_a_network_with_only_its_own_relays_asks_for_no_other_host(self):
        self.tell("own-relays")
        self.start()
        self.tell("sign-in", page=self.hears("sign-in")[0]["page"])
        self.hears("not-connected", why="unreachable")
        self.hears_message("own-relays", True)
        self.assertEqual(self.tell("asked"), ["CONNECT controlplane.tailscale.com:443"])

    def test_it_signs_out(self):
        self.joined()
        self.stopped()
        self.start()
        self.assertEqual(self.ask("sign-out"), {"done": True})

    def test_a_sign_out_that_tailscale_does_not_hear(self):
        self.joined()
        self.tell("down", on=True)
        self.program.send({"jsonrpc": "2.0", "id": 99, "method": "my-agent/sign-out", "params": {}})
        self.program.ids = 98
        self.assertEqual(self.answered(99, 45), {"done": False, "code": "unreachable"})

    def answered(self, id, within):
        until = time.monotonic() + within
        while True:
            line = self.program._lines.get(timeout=max(0, until - time.monotonic()))
            said = json.loads(line)
            if said.get("id") == id:
                return said["result"]

    def test_an_identity_that_is_not_one_starts_a_new_machine(self):
        self.identity = base64.b64encode(b"not an identity").decode("ascii")
        self.joined()


if __name__ == "__main__":
    unittest.main()
