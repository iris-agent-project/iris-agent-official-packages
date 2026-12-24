"""The 1Password package: its manifest and conformance run, and its program,
started in a view like a worker's, behind the SDK's stand-in broker and the
package's own stand-in for 1Password.

1Password's library, which the package carries, is built for Linux: a test that
starts the program is skipped elsewhere.
"""
import json
import os
import sys
import unittest

from my_agent_sdk_dev import conformance
from my_agent_sdk_dev import definition
from my_agent_sdk_dev import fake_component
from my_agent_sdk_dev import folder as package_folder
from my_agent_sdk_dev import standin_broker
from my_agent_sdk_dev import view
from tests import support as base

FOLDER = base.package("1password")
HOSTS = ("my.1password.com", "my.1password.ca", "my.1password.eu")
MAIL, SHOP, DEPLOY = range(3)


def starts_the_library(case):
    return base.starts_a_program(unittest.skipUnless(
        sys.platform == "linux", "1Password's library is built for Linux.")(case))


def judged():
    return package_folder.judge(FOLDER, definition.load(), official=True)


class Package(unittest.TestCase):
    def test_it_is_taken_as_an_official_package_alone(self):
        verdict, _ = judged()
        self.assertTrue(verdict["ok"], verdict)
        verdict, _ = package_folder.judge(FOLDER, definition.load())
        self.assertEqual((verdict["ok"], verdict.get("code")), (False, "compiled-file"))

    def test_every_address_allows_the_same_paths(self):
        reaches = base.declared(FOLDER)["reaches"]
        self.assertEqual([one["host"] for one in reaches], list(HOSTS))
        self.assertEqual([one["paths"] for one in reaches], [reaches[0]["paths"]] * 3)

    def test_it_can_ask_for_no_deletion(self):
        methods = {method for one in base.declared(FOLDER)["reaches"] for path in one["paths"] for method in path["methods"]}
        self.assertEqual(methods, {"GET", "POST", "PATCH"})


@starts_the_library
class Run(unittest.TestCase):
    def test_the_conformance_run_passes(self):
        report = conformance.check(FOLDER, official=True)
        self.assertTrue(report["ok"], json.dumps(report, indent=1))


@starts_the_library
class Program(unittest.TestCase):
    """The program's six requests, each asked as the system asks it."""

    def setUp(self):
        self.fake = base.fake_module(FOLDER, "fakes/service.py")
        self.seen, self.instead = [], None
        verdict, (entries, chosen) = judged()
        contents = {entry.path.decode("utf-8"): entry.content() for entry in entries}
        manifest = json.loads(contents["manifest.json"].decode("utf-8"))

        def answer(method, path, headers, body):
            self.seen.append((method, path.partition("?")[0]))
            said = self.instead(method, path) if self.instead else None
            return said or self.fake.answer(method, path, headers, body)

        self.broker = standin_broker.Broker(standin_broker.addresses(manifest), {host: answer for host in HOSTS},
                                            standin_broker.place_of(manifest))
        self.addCleanup(self.broker.close)
        self.part = fake_component.Component(manifest, self.broker)
        self.addCleanup(self.part.close)
        self.view = view.View(sorted(contents.items()), chosen["layout"]["program"]["python"])
        self.addCleanup(self.view.close)
        self.program = self.view.start(self.broker.address, credentials=self.part.path)
        self.addCleanup(self.program.stop)
        self.program.handshake()
        self.entries = list(self.fake.contents())

    def ask(self, ask, key=None, **fields):
        """What a request answers, or the code it fails with."""
        request = self.part.open_store(key or self.fake.TOKEN)
        try:
            result = self.program.ask("my-agent/store", dict(fields, request=request, ask=ask))["result"]
        finally:
            self.part.close_store(request)
        held = result["structuredContent"]
        return held["code"] if result["isError"] else held

    def asks(self, *paths):
        """The requests since the last look, by the end of each path."""
        seen, self.seen = self.seen, []
        return [(method, path.rsplit("/", 1)[1]) for method, path in seen]

    def test_a_key_opens_its_vaults_and_a_refused_one_none(self):
        places = self.ask("prove")["places"]
        self.assertEqual(sorted((one["name"], one["saves"]) for one in places), [("Agents", None), ("Team", None)])
        self.assertEqual(self.ask("prove", key=self.fake.REFUSED_TOKEN), "refused")
        for key in ("not-a-token", "ops_e30", "ops_!!"):
            self.seen = []
            self.assertEqual(self.ask("prove", key=key), "refused")
            self.assertEqual(self.seen, [])

    def test_an_account_at_an_address_of_its_own_is_asked_nothing(self):
        held = json.loads(self.fake.unb64(self.fake.TOKEN[4:]))
        held["signInAddress"] = "https://company.1password.com"
        key = "ops_" + self.fake.b64(json.dumps(held).encode("ascii"))
        self.assertEqual(self.ask("prove", key=key), "failed")
        self.assertEqual(self.seen, [])

    def test_a_list_says_logins_and_keys_and_no_value(self):
        vault = self.entries[MAIL].partition(".")[0]
        self.fake.ITEMS[self.fake._id("note")] = dict(self.fake.ITEMS[self.entries[SHOP].partition(".")[2]], template="003")
        self.fake.ITEMS[self.fake._id("bare")] = {
            "template": "005", "vault": vault, "version": 1, "changed": "2026-01-20T11:00:00Z",
            "overview": {"title": "A bare password"}, "details": {"password": "bare-made-up", "sections": []}}
        said = self.ask("list")
        found = {one["name"]: one for one in said["entries"]}
        self.assertEqual({name: one["kind"] for name, one in found.items()}, {
            "Example mail": "login", "Example shop": "login", "Example deploy key": "key", "A bare password": "key"})
        self.assertEqual(found["Example mail"], {
            "id": self.entries[MAIL], "kind": "login", "name": "Example mail", "place": vault,
            "sites": ["https://mail.example.org", "https://webmail.example.org"], "changed": "2026-05-01T09:30:00Z"})
        self.assertNotIn("horse", json.dumps(said))
        self.assertEqual(self.ask("read", entry=found["A bare password"]["id"])["value"], "bare-made-up")

    def test_a_read_and_a_code(self):
        self.assertEqual(self.ask("read", entry=self.entries[MAIL]), {
            "value": "correct-horse-battery-staple", "username": "ada@example.org", "version": "1"})
        self.assertEqual(self.ask("read", entry=self.entries[DEPLOY]), {"value": "sk-example-0123456789", "version": "1"})
        self.assertRegex(self.ask("code", entry=self.entries[MAIL])["code"], "^[0-9]{6}$")
        self.assertEqual(self.ask("code", entry=self.entries[SHOP]), "not-found")
        self.assertEqual(self.ask("read", entry=self.entries[MAIL][:-1] + "a"), "not-found")
        self.assertEqual(self.ask("read", entry="../vaults"), "not-found")

    def test_a_session_is_kept_for_the_same_key_and_opened_again_when_it_ends(self):
        self.ask("read", entry=self.entries[MAIL])
        self.assertIn(("POST", "start"), self.asks())
        self.ask("read", entry=self.entries[SHOP])
        self.assertNotIn(("POST", "start"), self.asks())
        self.fake.end_sessions()
        self.assertEqual(self.ask("read", entry=self.entries[SHOP])["value"], "shop-password-made-up")
        self.assertIn(("POST", "start"), self.asks())
        # Another key never uses it.
        self.assertEqual(self.ask("read", key=self.fake.REFUSED_TOKEN, entry=self.entries[SHOP]), "refused")

    def test_a_save_is_sent_once_and_a_vault_that_is_read_alone_says_so(self):
        agents, team = (self.entries[one].partition(".")[0] for one in (MAIL, DEPLOY))
        self.fake.VAULTS[team]["acl"] = self.fake.READS
        login = {"kind": "login", "name": "New", "value": "made-up-new", "site": "https://new.example.com", "username": "bob"}
        made = self.ask("save", place=agents, **login)
        self.assertEqual([one for one in self.asks() if one[0] == "PATCH"], [("PATCH", "items")])
        held = self.fake.contents()[made["entry"]]
        self.assertEqual((held["value"], held["username"], held["sites"]), ("made-up-new", "bob", ["https://new.example.com"]))
        key = self.ask("save", place=agents, kind="key", name="New key", value="made-up-key")
        self.assertEqual(self.ask("read", entry=key["entry"])["value"], "made-up-key")
        self.assertEqual(self.ask("save", place=team, **login), "read-only")
        self.assertEqual(self.ask("save", place="a" * 26, **login), "not-found")

    def test_an_answer_lost_or_unreadable_is_unreachable_and_the_next_request_works(self):
        self.ask("prove")
        before = set(self.fake.ITEMS)
        for answer in ((200, {}, b"not json"), (200, {"content-type": "application/json"}, b"{}"), (500, {}, b""), (503, {}, b"{}")):
            self.instead = lambda method, path: answer if method == "GET" else None
            with self.subTest(answer=answer):
                self.assertEqual(self.ask("read", entry=self.entries[MAIL]), "unreachable")
            self.instead = None
            self.assertEqual(self.ask("read", entry=self.entries[MAIL])["version"], "1")
        self.assertEqual(set(self.fake.ITEMS), before)

    def test_asked_too_often_says_so(self):
        self.instead = lambda method, path: (429, {"content-type": "application/json"}, b"{}")
        self.assertEqual(self.ask("list"), "limited")

    def test_a_change_moves_the_password_alone(self):
        before = self.fake.contents()[self.entries[MAIL]]
        said = self.ask("update", entry=self.entries[MAIL], version="1", value="made-up-changed")
        after = self.fake.contents()[self.entries[MAIL]]
        self.assertEqual(said, {"version": "2"})
        self.assertEqual(after.pop("value"), "made-up-changed")
        del before["value"], before["version"], before["changed"], after["version"], after["changed"]
        self.assertEqual(after, before)
        history = self.fake.ITEMS[self.entries[MAIL].partition(".")[2]]["details"]["passwordHistory"]
        self.assertEqual([one["value"] for one in history], ["correct-horse-battery-staple"])
        self.assertEqual(self.ask("update", entry=self.entries[MAIL], version="1", value="x"), "changed")

    def test_a_change_made_while_it_writes_is_not_written_over(self):
        id = self.entries[MAIL].partition(".")[2]
        touched = []

        def between(method, path):
            if method == "PATCH" and not touched:
                touched.append(self.fake.touch(self.entries[MAIL]))
        self.instead = between
        self.assertEqual(self.ask("update", entry=self.entries[MAIL], version="1", value="x"), "changed")
        self.assertEqual(self.fake.contents()[self.entries[MAIL]]["value"], "correct-horse-battery-staple")
        self.assertEqual(self.fake.ITEMS[id]["version"], 2)

    def test_an_item_that_cannot_be_written_back_whole_is_left_alone(self):
        details = self.fake.ITEMS[self.entries[MAIL].partition(".")[2]]["details"]
        whole = json.dumps(details)
        key = {"kty": "oct", "k": self.fake.b64(b"k" * 32), "kid": "a" * 26, "ext": True}
        for name, change in (
                ("a file", lambda: details["sections"].append({"name": "f", "title": "", "fields": [{
                    "k": "file", "n": "f1", "t": "a.txt", "v": {
                        "fileName": "a.txt", "documentId": "a" * 26, "unencryptedSize": 3, "encryptedSize": 19,
                        "integrityHash": self.fake.b64(b"h" * 32), "nonce": self.fake.b64(b"n" * 12),
                        "encryptionKey": dict(key, alg="A256GCM", key_ops=["encrypt", "decrypt"])}}]})),
                ("a web form's own field", lambda: details["fields"].append({"name": "remember", "type": "C", "value": "x"}))):
            change()
            held = json.dumps(details)
            with self.subTest(name):
                self.assertEqual(self.ask("update", entry=self.entries[MAIL], version="1", value="x"), "failed")
                self.assertEqual(json.dumps(details), held)
            details.clear()
            details.update(json.loads(whole))

    def test_nothing_it_is_given_or_answers_is_logged(self):
        self.ask("list")
        self.ask("read", entry=self.entries[MAIL])
        self.ask("prove", key="ops_" + self.fake.b64(b'{"signInAddress": "https://my.1password.com"}'))
        self.program.end(5)
        logged = self.program.logged().decode("utf-8")
        for private in ("ops_", "horse", "ada@", "Example", "Agents", self.entries[MAIL]):
            self.assertNotIn(private, logged)


class StandIn(unittest.TestCase):
    """The stand-in's own cryptography, against published values."""

    def setUp(self):
        self.fake = base.fake_module(FOLDER, "fakes/service.py")

    def test_aes_and_gcm(self):
        # FIPS 197, C.3, and the GCM specification's test case 14.
        block = self.fake._block(self.fake._rounds(bytes(range(32))), bytes.fromhex("00112233445566778899aabbccddeeff"))
        self.assertEqual(block.hex(), "8ea2b7ca516745bfeafc49904b496089")
        self.assertEqual(self.fake.seal(bytes(32), bytes(12), bytes(16)).hex(),
                         "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919")
        with self.assertRaises(ValueError):
            self.fake.unseal(bytes(32), bytes(12), bytes(32))

    def test_no_session_answers_nothing(self):
        for path in ("/api/v1/vaults", "/api/v2/account/keysets"):
            self.assertEqual(self.fake.answer("GET", path, {}, b"")[0], 401)


if __name__ == "__main__":
    unittest.main()
