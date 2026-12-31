"""What the packages' tests share; it holds no test of its own.

Where each package is, a fake of a package's own loaded as the conformance
run loads it, and a package's program started in a view like a worker's,
behind the SDK's stand-ins for the worker's broker and for the system's
extension credentials component. The tests need the My Agent
SDK to import, and a program starts only on the Python the SDK's definition
names: a test that starts one is skipped on any other.
"""
import importlib.util
import json
import os
import sys
import unittest

from my_agent_sdk_dev import asked
from my_agent_sdk_dev import conformance
from my_agent_sdk_dev import definition
from my_agent_sdk_dev import fake_component
from my_agent_sdk_dev import folder as package_folder
from my_agent_sdk_dev import standin_broker
from my_agent_sdk_dev import view

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NEEDS = definition.load().lowest()["python"]
HAS = "%d.%d" % sys.version_info[:2]
starts_a_program = unittest.skipUnless(
    HAS == NEEDS, "The run starts a package's program with Python %s, and this is Python %s." % (NEEDS, HAS))


def package(name):
    """A package's folder, by its folder's name."""
    return os.path.join(TOP, name)


def declared(folder):
    """A package's manifest."""
    with open(os.path.join(folder, "manifest.json"), "rb") as held:
        return json.loads(held.read().decode("utf-8"))


def fake_module(folder, path):
    """A fake of the package's own as a module, for a test of the fake by
    itself."""
    name = "fake_" + os.path.basename(folder).replace("-", "_") + "_" + os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, os.path.join(folder, *path.split("/")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def own_fake(folder, path):
    """The function answer of a fake of the package's own, as the run reads
    it."""
    with open(os.path.join(folder, *path.split("/")), "rb") as held:
        return conformance._own_fake(path, held.read().decode("utf-8"))


def served():
    """Every version of the SDK that a package here may be made for: those a
    release serves, and the next one, where there is one."""
    held = definition.load()
    return held.serves + ([held.next] if held.next is not None else [])


class Started(object):
    """A package's program started in a view, behind a stand-in broker, and
    a client on it. fakes maps each reached host to its fake. The address
    that a package asks its administrator for is given as the conformance run
    gives it, and its fake is under "address", as in conformance.json."""

    def __init__(self, case, folder, fakes):
        verdict, accepted = package_folder.judge(folder, definition.resolve(None, served()))
        case.assertTrue(verdict["ok"], verdict)
        entries, chosen = accepted
        contents = {entry.path.decode("utf-8"): entry.content() for entry in entries}
        manifest = json.loads(contents["manifest.json"].decode("utf-8"))
        given, client = conformance.given_place(manifest), None
        if given is not None:
            fakes = {given if host == conformance.ADDRESS else host: fake for host, fake in fakes.items()}
            client = (conformance.ORIGIN, conformance.RETURN)
        self.broker = standin_broker.Broker(standin_broker.addresses(manifest, given), fakes, standin_broker.place_of(manifest),
                                            scopes=standin_broker.scopes_of(manifest, given))
        case.addCleanup(self.broker.close)
        self.part = fake_component.Component(manifest, self.broker, None if given is None else asked.whole(given), client)
        case.addCleanup(self.part.close)
        # The connection a package with a connected account calls with.
        self.connection = self.part.seed() if self.part.needs else None
        self.view = view.View(sorted(contents.items()), chosen["layout"]["program"]["python"])
        case.addCleanup(self.view.close)
        self.program = self.view.start(self.broker.address, credentials=self.part.path)
        case.addCleanup(self.program.stop)
        self.program.handshake()

    def call(self, name, arguments):
        """A call's result. The call is opened as the Agent MCP opens one, and
        closed after."""
        call = self.part.open_call(name)
        try:
            return self.program.ask("tools/call", {"name": name, "arguments": arguments,
                                                   "_meta": {"my-agent/call": call}})["result"]
        finally:
            self.part.close_call(call)

    def act(self, act, given=(), **record):
        """An account's act's answer: its result, or its error. record is what
        the system issues it with, and given what the act carries."""
        id = self.part.issue(act, **record)
        return self.program.ask("my-agent/act", dict(given, act=act, act_id=id))

    def logged(self):
        """What the program has logged, once it has ended."""
        self.program.end(5)
        return self.program.logged().decode("utf-8")


def step(report, name):
    """One step's line of a report, or None when the step wasn't run."""
    for line in report["steps"]:
        if line["step"] == name:
            return line
    return None
