"""The Home Assistant package's sign-in: connecting a home, renewing its
access and disconnecting it, with the package's program behind the SDK's
stand-ins and the package's own made-up home."""
import hashlib
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from my_agent_sdk_dev import conformance
from tests import support as base

FOLDER = base.package("home-assistant")
FAKE = base.fake_module(FOLDER, "fakes/home_assistant.py")


@base.starts_a_program
class SignIn(unittest.TestCase):
    def setUp(self):
        self.home = FAKE.Home()
        self.sent = []

        def kept(method, path, headers, body):
            self.sent.append((path, body.decode("utf-8")))
            return self.home.answer(method, path, headers, body)
        self.started = base.Started(self, FOLDER, {"address": kept})
        self.part = self.started.part

    def done(self, answered):
        self.assertIs(answered["result"]["isError"], False, answered)
        return answered["result"]["structuredContent"]

    def refused(self, answered):
        self.assertIs(answered["result"]["isError"], True, answered)
        return answered["result"]["structuredContent"]

    def connect(self):
        """The address the person's browser is sent to."""
        return self.done(self.started.act("connect", {"origin": conformance.ORIGIN}, need="home", scopes=["check"]))["start"]

    def browse(self, start):
        """What the browser comes back with, signed in at the home."""
        split = urlsplit(start)
        status, headers, _ = self.home.answer("GET", split.path + "?" + split.query, {}, b"")
        self.assertEqual(status, 302)
        back = urlsplit(headers["location"])
        self.assertEqual("%s://%s%s" % back[:3], conformance.RETURN)
        return {name: values[0] for name, values in parse_qs(back.query).items()}

    def finish(self, state, **given):
        return self.started.act("finish", dict(given, state=state), state=hashlib.sha256(state.encode("utf-8")).hexdigest())

    def test_it_signs_in_at_the_approved_address_whatever_is_advertised(self):
        # The made-up home advertises its sign-in at another port.
        start = self.connect()
        self.assertTrue(start.startswith(conformance.GIVEN + "/auth/authorize?"), start)
        asked = {name: values[0] for name, values in parse_qs(urlsplit(start).query).items()}
        self.assertEqual((asked["client_id"], asked["redirect_uri"], asked["code_challenge_method"]),
                         (conformance.ORIGIN, conformance.RETURN, "S256"))
        self.done(self.finish(**self.browse(start)))
        self.assertEqual([path for path, _ in self.sent], ["/auth/token"])
        self.assertEqual({seen.host for seen in self.started.broker.since(0)}, {conformance.GIVEN})
        (saved,) = self.part.saved("save-sign-in")
        self.assertEqual((saved["connection"].access, saved["connection"].refresh), ("home-access-1", "home-refresh-1"))

    def test_the_code_is_useless_without_the_verifier_that_never_leaves(self):
        start = self.connect()
        back = self.browse(start)
        self.done(self.finish(**back))
        verifier = parse_qs(self.sent[0][1])["code_verifier"][0]
        self.assertNotIn(verifier, start)
        self.assertEqual(FAKE.b64(hashlib.sha256(verifier.encode("ascii")).digest()), parse_qs(urlsplit(start).query)["code_challenge"][0])

    def test_a_state_is_taken_once(self):
        back = self.browse(self.connect())
        self.done(self.finish(**back))
        self.assertEqual(self.refused(self.finish(**back))["code"], "connect-ended")
        self.assertEqual(self.refused(self.finish("a-state-nobody-began", code="x"))["code"], "connect-ended")
        self.assertEqual(len(self.part.saved("save-sign-in")), 1)

    def test_a_sign_in_that_was_declined(self):
        back = self.browse(self.connect())
        said = self.refused(self.finish(back["state"], error="access_denied"))
        self.assertEqual((said["code"], said.get("provider")), ("declined", "access_denied"))
        self.assertEqual(self.sent, [])

    def test_home_assistant_refuses_the_exchange_or_isnt_one(self):
        for answered, code in ((FAKE.said(400, {"error": "invalid_request"}), "provider-refused"),
                               (FAKE.said(403, {"error": "access_denied"}), "provider-refused"),
                               ((200, {}, b"<html>A router</html>"), "not-connectable"), (FAKE.said(200, []), "not-connectable")):
            with self.subTest(code=code, answered=answered):
                back = self.browse(self.connect())
                self.home.broken = {"/auth/token": answered}
                self.assertEqual(self.refused(self.finish(**back))["code"], code)
                self.home.broken = {}
        self.assertEqual(self.part.saved("save-sign-in"), [])

    def renewed(self):
        """What a call says of a connection whose access is about to end."""
        self.started.connection.expires, self.started.connection.renewed = time.time() + 5, 0.0
        return self.started.call("check_the_home", {"words": "kitchen"})

    def test_a_renewal_keeps_the_refresh_token(self):
        self.assertIs(self.renewed()["isError"], False)
        connection = self.started.connection
        self.assertEqual((connection.access, connection.live), ("home-access-2", True))
        self.assertEqual(len(self.part.saved("save-renewal")), 1)
        self.assertEqual(connection.refresh, parse_qs([body for path, body in self.sent if path == "/auth/token"][0])["refresh_token"][0])

    def test_only_an_ended_sign_in_asks_the_person_to_reconnect(self):
        for answered, live in ((FAKE.said(500, {}), True), (FAKE.said(200, {}), True), (FAKE.said(400, {"error": "invalid_request"}), True),
                               (FAKE.said(400, {"error": "invalid_grant"}), False)):
            with self.subTest(answered=answered):
                self.home.broken = {"/auth/token": answered}
                self.renewed()
                self.assertIs(self.started.connection.live, live)

    def test_a_disconnect_ends_the_sign_in_at_the_home(self):
        self.done(self.started.act("disconnect", connection=self.started.connection))
        ((path, body),) = self.sent
        self.assertEqual((path, list(parse_qs(body))), ("/auth/revoke", ["token"]))
        self.assertEqual(self.part.saved("disconnected")[0]["outcome"], "revoked")

    def test_a_disconnect_that_the_home_didnt_take_says_so(self):
        self.home.broken = {"/auth/revoke": (503, {}, b"")}
        self.assertEqual(self.refused(self.started.act("disconnect", connection=self.started.connection))["code"], "provider-refused")
        self.assertEqual(self.part.saved("disconnected")[0]["outcome"], "refused")


if __name__ == "__main__":
    unittest.main()
