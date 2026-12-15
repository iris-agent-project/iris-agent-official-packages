"""The Google package's sign-in, as its program does it: connecting an
account, renewing its access and disconnecting it. The program's sign-in
module runs against doubles of the SDK's credentials and HTTP and against the
package's own fake of Google's sign-in and the relay. These are the linker's
tests that still apply to a provider's logic, ported when the linker left
the system, and the credentials contract's conformance scenarios as far as they are
pure logic."""
import base64
import hashlib
import json
import unittest
from urllib.parse import parse_qs, parse_qsl, urlsplit

from tests import google_doubles as d
from tests.google_doubles import Answer, Net, PartError, Store, fake, signin

ORIGIN = "https://instance.example.org"
CALENDAR = ["https://www.googleapis.com/auth/calendar.events.readonly", "https://www.googleapis.com/auth/calendar.events"]


class Surface(object):
    """The SDK's credentials as a program sees them: the surface of whichever
    bracket the act runs under."""

    bracket = None

    def __getattr__(self, name):
        return getattr(self.bracket, name)


class Case(unittest.TestCase):
    def setUp(self):
        fake.reset()
        self.store = Store()
        self.net = Net()
        self.surface = Surface()
        self.now = 0.0
        self.google = signin.Google(self.surface, self.net, d.OAUTH2, d.NEEDS, clock=lambda: self.now)

    def under(self, bracket):
        self.surface.bracket = bracket
        self.bracket = bracket
        return bracket

    def connect(self, origin=ORIGIN):
        self.under(self.store.connect())
        return self.google.connect(origin)

    def finish(self, **given):
        self.under(self.store.finish())
        return self.google.finish(**given)

    def renew(self):
        self.under(self.store.renewal())
        return self.google.renew()

    def disconnect(self):
        self.under(self.store.disconnect())
        return self.google.disconnect()

    def sign_in(self, user=d.ADA):
        back = d.browse(self.connect(), user)
        self.finish(state=back["state"], code=back["code"])
        return back

    def refuses(self, wanted, call, *args, **given):
        with self.assertRaises(signin.ActRefusal) as held:
            call(*args, **given)
        self.assertEqual(held.exception.code, wanted)
        return held.exception


class Start(Case):
    def test_the_start_address_and_the_sign_in_address_inside_it(self):
        start = self.connect()
        page, _, fragment = start.partition("#")
        self.assertEqual(page, d.OAUTH2["redirect"] + "/start")
        self.assertEqual(list(parse_qs(fragment, strict_parsing=True)), ["return", "authorize"])
        self.assertEqual(parse_qs(fragment)["return"], [ORIGIN])
        authorize = urlsplit(parse_qs(fragment)["authorize"][0])
        self.assertEqual(authorize.scheme + "://" + authorize.netloc + authorize.path, d.OAUTH2["authorize"])
        query = parse_qsl(authorize.query, strict_parsing=True)
        self.assertEqual([name for name, _ in query], [
            "response_type", "client_id", "redirect_uri", "scope", "state", "code_challenge",
            "code_challenge_method", "access_type", "prompt"])
        given = dict(query)
        self.assertEqual(given["response_type"], "code")
        self.assertEqual(given["client_id"], d.OAUTH2["clientId"])
        self.assertEqual(given["redirect_uri"], d.OAUTH2["redirect"])
        # The need's scopes, then the identity's, each once.
        self.assertEqual(given["scope"], " ".join(CALENDAR + ["openid", "email"]))
        self.assertEqual(given["state"], self.store.pending["state"])
        self.assertRegex(given["code_challenge"], r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(given["code_challenge_method"], "S256")
        self.assertEqual((given["access_type"], given["prompt"]), ("offline", "consent"))
        # Google never folds in an earlier grant: the token holds the scopes
        # asked, and none an administrator turned off or the account untick.
        self.assertNotIn("include_granted_scopes", given)

    def test_the_declared_start_page_is_used_as_it_is(self):
        oauth2 = dict(d.OAUTH2, start="https://account-linking-972174195251.us-central1.run.app/google/begin")
        google = signin.Google(self.surface, self.net, oauth2, d.NEEDS)
        self.under(self.store.connect())
        self.assertTrue(google.connect(ORIGIN).startswith("https://account-linking-972174195251.us-central1.run.app/google/begin#return="))

    def test_each_sign_in_has_its_own_verifier_and_state(self):
        one = parse_qs(urlsplit(parse_qs(self.connect().partition("#")[2])["authorize"][0]).query)
        two = parse_qs(urlsplit(parse_qs(self.connect().partition("#")[2])["authorize"][0]).query)
        self.assertNotEqual(one["code_challenge"], two["code_challenge"])
        self.assertNotEqual(one["state"], two["state"])

    def test_the_challenge_is_the_verifiers_s256(self):
        verifier = signin.verifier()
        self.assertRegex(verifier, r"^[A-Za-z0-9_-]{43}$")
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(signin.challenge(verifier), expected)
        # RFC 7636, appendix B.
        self.assertEqual(signin.challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")

    def test_an_origin_not_as_a_browser_writes_one_is_refused_before_anything_is_asked(self):
        for origin in ("", "instance.example.org", "https://", "ftp://instance.example.org", "https://Instance.example.org",
                       "https://instance.example.org/", "https://instance.example.org:443", "http://instance.example.org:80",
                       "https://instance.example.org:0443", "https://instance.example.org:99999", "https://instance.example.org:",
                       "https://u@instance.example.org", "https://instance.example.org/path", "https://instance..example.org",
                       "https://-instance.example.org", "https://" + "a" * 300, None, 7):
            with self.subTest(origin=origin):
                self.refuses("failed", self.connect, origin)
        self.assertEqual(self.store.begun, 0)

    def test_an_origin_as_a_browser_writes_one_is_taken(self):
        for origin in ("https://instance.example.org", "http://localhost:8080", "http://127.0.0.1:3000", "https://[::1]:8443",
                       "https://instance.example.org:8443", "http://instance.example.org:443"):
            with self.subTest(origin=origin):
                self.assertIn("#return=", self.connect(origin))

    def test_a_provider_this_program_doesnt_serve_is_refused_before_anything_is_asked(self):
        for name, oauth2 in (
                ("an own parameter", dict(d.OAUTH2, authorizeParameters=[{"name": "state", "value": "x"}])),
                ("an empty name", dict(d.OAUTH2, authorizeParameters=[{"name": "", "value": "x"}])),
                ("http", dict(d.OAUTH2, authorize="http://accounts.google.com/o/oauth2/v2/auth")),
                ("a query", dict(d.OAUTH2, token="https://oauth2.googleapis.com/token?a=b")),
                ("no relay", {k: v for k, v in d.OAUTH2.items() if k != "through"}),
                ("an unknown binding", dict(d.OAUTH2, binding="mtls")),
                ("no client", dict(d.OAUTH2, clientId=""))):
            with self.subTest(name):
                google = signin.Google(self.surface, self.net, oauth2, d.NEEDS)
                self.under(self.store.connect())
                with self.assertRaises(signin.ActRefusal) as held:
                    google.connect(ORIGIN)
                self.assertEqual(held.exception.code, "failed")
        self.assertEqual(self.store.begun, 0)

    def test_a_start_page_that_isnt_one_segment_is_refused_and_the_sign_in_given_up(self):
        google = signin.Google(self.surface, self.net, {k: v for k, v in dict(d.OAUTH2, redirect="https://account-linking-972174195251.us-central1.run.app/a/b").items() if k != "start"},
                               d.NEEDS)
        self.under(self.store.connect())
        with self.assertRaises(signin.ActRefusal):
            google.connect(ORIGIN)
        self.assertEqual(self.store.dropped, 1)

    def test_the_part_refusing_the_sign_in_is_said_as_busy_or_failed(self):
        self.store.busy = True
        self.refuses("connect-busy", self.connect)

    def test_a_sign_in_the_programs_memory_cant_hold_is_given_up(self):
        old, signin.MOST_PENDING = signin.MOST_PENDING, 2
        self.addCleanup(setattr, signin, "MOST_PENDING", old)
        self.connect()
        self.connect()
        self.refuses("connect-busy", self.connect)
        self.assertEqual(self.store.dropped, 1)
        # One that has ended makes room.
        self.now = 601
        self.assertIn("#return=", self.connect())


class Finish(Case):
    def test_a_full_grant_is_saved_with_what_the_answer_said(self):
        self.sign_in()
        saved, = self.store.saved
        self.assertEqual(saved["label"], d.ADA)
        self.assertRegex(saved["subject"], r"^1[0-9]+$")
        self.assertEqual(saved["expires_in"], 3599)
        self.assertEqual(saved["scopes"], CALENDAR + ["openid", "email"])
        self.assertTrue(saved["access"].startswith("ya29."))
        self.assertTrue(saved["refresh"].startswith("1//"))

    def test_the_exchange_goes_only_through_the_relay_with_the_codes_hash_as_its_jti(self):
        back = d.browse(self.connect(), d.ADA)
        self.finish(state=back["state"], code=back["code"])
        (first, second) = self.net.sent
        for sent in (first, second):
            self.assertEqual(sent["url"], d.RELAY)
            self.assertEqual(sent["headers"]["Content-Type"], "application/x-www-form-urlencoded")
        form = self.net.form()
        # Neither the client's ID nor its secret: the relay adds both.
        self.assertEqual(sorted(form), ["code", "code_verifier", "grant_type", "redirect_uri"])
        self.assertEqual(form["code"], back["code"])
        self.assertEqual(form["redirect_uri"], d.OAUTH2["redirect"])
        # The proofs: the first without a nonce, the second with the one Google gave.
        jti = signin.jti_of(back["code"])
        self.assertEqual(self.bracket.proofs, [(None, jti), (fake.state().nonce, jti)])

    def test_the_pkce_verifier_is_the_one_whose_challenge_was_sent(self):
        start = self.connect()
        challenge = parse_qs(urlsplit(parse_qs(start.partition("#")[2])["authorize"][0]).query)["code_challenge"][0]
        back = d.browse(start)
        self.finish(state=back["state"], code=back["code"])
        self.assertEqual(signin.challenge(self.net.form()["code_verifier"]), challenge)

    def test_a_partial_grant_is_saved_as_the_answer_gave_it(self):
        self.sign_in("partial@example.org")
        self.assertEqual(self.store.saved[0]["scopes"], ["openid", "email"])

    def test_an_answer_with_no_scope_is_saved_with_scopes_none(self):
        self.sign_in("noscope@example.org")
        self.assertIsNone(self.store.saved[0]["scopes"])
        # The part, not the program, then takes the need's scopes.
        self.assertEqual(self.store.connection["covered"], CALENDAR)

    def test_a_second_need_is_a_second_sign_in_of_the_same_account(self):
        self.sign_in()
        self.store.need = "tasks"
        start = self.connect()
        scope = parse_qs(urlsplit(parse_qs(start.partition("#")[2])["authorize"][0]).query)["scope"][0]
        self.assertEqual(scope, "https://www.googleapis.com/auth/tasks.readonly https://www.googleapis.com/auth/tasks openid email")

    def test_a_sign_in_asking_one_scope_sends_google_that_scope_alone(self):
        # Install left only the read scope on: the system asks for it alone.
        self.store.scopes = ["https://www.googleapis.com/auth/calendar.events.readonly"]
        start = self.connect()
        scope = parse_qs(urlsplit(parse_qs(start.partition("#")[2])["authorize"][0]).query)["scope"][0]
        self.assertEqual(scope, "https://www.googleapis.com/auth/calendar.events.readonly openid email")
        back = d.browse(start, d.ADA)
        self.finish(state=back["state"], code=back["code"])
        self.assertEqual(self.store.saved[0]["scopes"], ["https://www.googleapis.com/auth/calendar.events.readonly", "openid", "email"])

    def test_a_sign_in_for_a_need_the_package_hasnt_is_refused_and_given_up(self):
        self.store.need = "drive"
        self.store.scopes = ["https://www.googleapis.com/auth/drive"]
        self.under(self.store.connect())
        with self.assertRaises(signin.ActRefusal) as held:
            self.google.connect(ORIGIN)
        self.assertEqual(held.exception.code, "failed")
        self.assertEqual(self.store.dropped, 1)

    def test_the_provider_declining_is_said_with_its_own_words(self):
        back = d.browse(self.connect(), "deny@example.org")
        self.assertEqual(back["error"], "access_denied")
        held = self.refuses("declined", self.finish, state=back["state"], error="access_denied",
                            description="The user denied access.")
        self.assertEqual((held.provider, held.description), ("access_denied", "The user denied access."))
        self.assertEqual(self.net.sent, [])
        # The sign-in is spent either way.
        self.refuses("connect-ended", self.finish, state=back["state"], error="access_denied")

    def test_what_the_provider_says_passes_only_as_far_as_the_contract_bounds_it(self):
        for given, wanted in ((("access_denied", "x" * 1024), ("access_denied", "x" * 1024)),
                              (("access_denied", "x" * 1025), ("access_denied", None)),
                              (("x" * 65, "line\nbreak"), (None, None)),
                              (("two words", "\x00"), (None, None)),
                              (("a.b-c_d", ""), ("a.b-c_d", None))):
            with self.subTest(given=given):
                self.assertEqual(signin.bounded(*given), wanted)

    def test_a_state_of_another_accounts_sign_in_ends_it_and_leaves_the_other(self):
        start = self.connect()
        mine = self.store.pending
        back = d.browse(start)
        self.refuses("connect-ended", self.finish, state="a" * 43, code=back["code"])
        self.assertEqual(self.store.pending, mine)
        self.assertEqual(self.net.sent, [])

    def test_a_state_finishes_one_sign_in_once(self):
        back = d.browse(self.connect())
        self.finish(state=back["state"], code=back["code"])
        self.refuses("connect-ended", self.finish, state=back["state"], code=back["code"])
        self.assertEqual(len(self.store.saved), 1)

    def test_a_finish_after_the_program_started_again_asks_nothing_of_the_provider(self):
        back = d.browse(self.connect())
        self.google = signin.Google(self.surface, self.net, d.OAUTH2, d.NEEDS)
        self.refuses("connect-ended", self.finish, state=back["state"], code=back["code"])
        self.assertEqual(self.net.sent, [])
        self.assertEqual(self.store.saved, [])

    def test_a_finish_that_is_not_a_code_or_an_error_is_refused(self):
        back = d.browse(self.connect())
        state = back["state"]
        for given in ({"state": "short", "code": "c"}, {"state": state}, {"state": state, "code": "c", "error": "e"},
                      {"state": state, "code": ""}, {"state": state, "code": "has space"},
                      {"state": state, "code": "c" * 2049}):
            with self.subTest(given=given):
                self.refuses("failed", self.finish, **given)
        self.assertEqual(self.net.sent, [])
        self.assertEqual(self.store.pending["state"], state)

    def test_a_nonce_is_asked_for_once_and_then_kept(self):
        self.sign_in()
        self.assertEqual(len(self.net.sent), 2)
        before = len(self.net.sent)
        # The next exchange carries the nonce Google gave, so it is asked once.
        self.sign_in()
        self.assertEqual(len(self.net.sent) - before, 1)
        self.assertEqual(self.bracket.proofs[0][0], fake.state().nonce)

    def test_a_nonce_that_changes_is_followed_once(self):
        self.sign_in()
        fake.configure(nonce="fake-nonce-2")
        self.sign_in()
        self.assertEqual([one[0] for one in self.bracket.proofs], ["fake-nonce-1", "fake-nonce-2"])

    def test_a_provider_that_keeps_asking_for_a_nonce_is_given_two_proofs_and_no_more(self):
        calls = []

        def asks(url, headers, body):
            calls.append(1)
            return Answer(400, {"account-linking": "passed", "dpop-nonce": "n%d" % len(calls)},
                          b'{"error":"use_dpop_nonce","error_description":"Needs a nonce."}')
        self.net.override = asks
        back = d.browse(self.connect())
        held = self.refuses("provider-refused", self.finish, state=back["state"], code=back["code"])
        self.assertEqual(held.provider, "use_dpop_nonce")
        self.assertEqual(len(calls), 2)

    def test_the_proof_is_asked_of_the_part_and_a_failing_part_is_a_failure(self):
        back = d.browse(self.connect())
        self.under(self.store.finish())
        self.bracket.sign = lambda nonce=None, jti=None: (_ for _ in ()).throw(PartError("unavailable"))
        with self.assertRaises(PartError):
            self.google.finish(state=back["state"], code=back["code"])
        self.assertEqual(self.net.sent, [])

    def test_a_provider_that_binds_nothing_is_sent_no_proof(self):
        google = signin.Google(self.surface, self.net, dict(d.OAUTH2, binding="none"), d.NEEDS)
        seen = []

        def plain(url, headers, body):
            seen.append(dict(headers))
            return Answer(200, {"account-linking": "passed"}, json.dumps({
                "access_token": "a", "refresh_token": "r", "id_token": fake._id_token(d.ADA, True)}).encode())
        self.net.override = plain
        self.under(self.store.connect())
        start = google.connect(ORIGIN)
        state = parse_qs(urlsplit(parse_qs(start.partition("#")[2])["authorize"][0]).query)["state"][0]
        self.under(self.store.finish())
        google.finish(state=state, code="4/0abc")
        self.assertEqual(len(seen), 1)
        self.assertNotIn("DPoP", seen[0])
        self.assertEqual(self.bracket.proofs, [])
        self.assertIsNone(self.store.saved[0]["expires_in"])

    def test_an_unverified_email_is_not_connectable(self):
        self.refuses("not-connectable", self.sign_in, "unverified@example.org")
        self.assertEqual(self.store.saved, [])

    def test_an_answer_with_no_refresh_token_is_not_connectable(self):
        self.refuses("not-connectable", self.sign_in, "norefresh@example.org")
        self.assertEqual(self.store.saved, [])

    def test_an_answer_with_no_identity_is_not_connectable(self):
        self.refuses("not-connectable", self.sign_in, "noid@example.org")

    def test_a_code_the_provider_refuses_is_its_own_error_passed_on(self):
        back = d.browse(self.connect())
        # Spent at the provider already.
        fake.state().spent.add(back["code"])
        held = self.refuses("provider-refused", self.finish, state=back["state"], code=back["code"])
        self.assertEqual((held.provider, held.description), ("invalid_grant", "Bad Request"))

    def test_the_relay_and_its_host_failing_are_the_publishers_service_not_answering(self):
        for mode in ("failed", "host"):
            with self.subTest(mode=mode):
                fake.reset()
                fake.configure(relay=mode)
                back = d.browse(self.connect())
                self.refuses("provider-unreachable", self.finish, state=back["state"], code=back["code"])
                self.assertEqual(self.store.saved, [])

    def test_the_relay_refusing_the_call_is_the_programs_own_failure(self):
        fake.configure(relay="refused")
        back = d.browse(self.connect())
        self.refuses("failed", self.finish, state=back["state"], code=back["code"])

    def test_a_network_that_fails_or_an_answer_that_cant_be_read_is_unreachable(self):
        for name, override in (
                ("raises", lambda *a: (_ for _ in ()).throw(PartError("unreachable"))),
                ("not json", lambda *a: Answer(200, {"account-linking": "passed"}, b"<html>")),
                ("no access token", lambda *a: Answer(200, {"account-linking": "passed"}, b'{"refresh_token":"r"}')),
                ("a token with a space", lambda *a: Answer(200, {"account-linking": "passed"}, b'{"access_token":"a b"}')),
                ("an error with no code", lambda *a: Answer(400, {"account-linking": "passed"}, b'{"message":"no"}')),
                ("an error that isn't a string", lambda *a: Answer(400, {"account-linking": "passed"}, b'{"error":5}')),
                ("no relay header", lambda *a: Answer(200, {}, b'{"access_token":"a"}'))):
            with self.subTest(name):
                self.net.override = override
                back = d.browse(self.connect())
                self.refuses("provider-unreachable", self.finish, state=back["state"], code=back["code"])
        self.assertEqual(self.store.saved, [])

    def test_the_part_refusing_the_save_is_said_by_its_reason(self):
        back = d.browse(self.connect())
        self.under(self.store.finish())

        def refuse(*a, **k):
            raise PartError("unavailable")
        self.bracket.save_sign_in = refuse
        with self.assertRaises(signin.ActRefusal) as held:
            self.google.finish(state=back["state"], code=back["code"])
        self.assertEqual(held.exception.code, "failed")

    def test_a_failure_says_one_code_and_nothing_of_what_was_exchanged(self):
        back = d.browse(self.connect())
        fake.state().spent.add(back["code"])
        held = self.refuses("provider-refused", self.finish, state=back["state"], code=back["code"])
        for text in (str(held), repr(held)):
            self.assertNotIn(back["code"], text)


class ReadTokens(unittest.TestCase):
    def read(self, **fields):
        return signin.read_tokens(json.dumps(dict({"access_token": "a"}, **fields)).encode())

    def test_expires_in_outside_a_second_to_a_day_is_the_default(self):
        for value, wanted in ((3599, 3599), (3599.7, 3599), (1, 1), (86400, 86400), (0, None), (-5, None),
                              (86401, None), ("3600", None), (True, None), (None, None)):
            with self.subTest(value=value):
                self.assertEqual(self.read(expires_in=value).expires_in, wanted)
        self.assertIsNone(self.read().expires_in)

    def test_scopes_are_none_where_the_answer_named_none(self):
        self.assertIsNone(self.read().scopes)
        self.assertEqual(self.read(scope="").scopes, [])
        self.assertEqual(self.read(scope="a b  c").scopes, ["a", "b", "c"])

    def test_an_answer_that_cant_be_a_credential_is_not_read(self):
        for fields in ({"scope": ["a"]}, {"refresh_token": "a b"}, {"refresh_token": 5}, {"access_token": ""},
                       {"access_token": "x" * 8193}, {"scope": " ".join("p%d" % i for i in range(65))},
                       {"scope": "x" * 201}):
            with self.subTest(fields=fields):
                self.assertIsNone(signin.read_tokens(json.dumps(dict({"access_token": "a"}, **fields)).encode()))
        for body in (b"", b"[]", b"7", b"\xff"):
            self.assertIsNone(signin.read_tokens(body))

    def test_the_outside_account_is_read_from_the_id_token(self):
        self.assertEqual(signin.identity_of(fake._id_token("a@b.c", True))[1:], ("a@b.c", True))
        self.assertEqual(signin.identity_of(fake._id_token("a@b.c", False))[1:], ("a@b.c", False))
        for bad in (None, "", "a.b", "a..c", "a.!!.c", "a." + d.b64(b"[]") + ".c",
                    "a." + d.b64(b'{"sub":"1"}') + ".c", "a." + d.b64(b'{"sub":"1","email":"no-at"}') + ".c",
                    "a." + d.b64(b'{"sub":"","email":"a@b"}') + ".c", "a." + d.b64(b'{"sub":"1","email":"a b@c"}') + ".c"):
            with self.subTest(bad=bad):
                self.assertIsNone(signin.identity_of(bad))
        # Only a true boolean verifies.
        claims = d.b64(b'{"sub":"1","email":"a@b.c","email_verified":"true"}')
        self.assertFalse(signin.identity_of("a." + claims + ".c")[2])


class Renew(Case):
    def connected(self, user=d.ADA):
        self.sign_in(user)
        self.net.sent.clear()
        self.store.saved.clear()

    def test_a_renewal_saves_the_new_access_token_and_keeps_the_refresh_token(self):
        self.connected()
        self.assertEqual(self.renew(), "renewed")
        saved, = self.store.saved
        self.assertEqual(saved["refresh"], None)
        self.assertEqual(saved["scopes"], ["openid", "email"])
        self.assertEqual(saved["expires_in"], 3599)
        form = self.net.form()
        self.assertEqual(sorted(form), ["grant_type", "refresh_token"])
        self.assertEqual(self.net.sent[0]["url"], d.RELAY)
        # The nonce Google gave at the sign-in is carried, so one proof does.
        self.assertEqual(len(self.bracket.proofs), 1)
        self.assertIsNone(self.bracket.proofs[0][1])

    def test_a_renewal_sends_no_scope(self):
        self.connected()
        self.renew()
        self.assertNotIn("scope", self.net.form())

    def test_a_rotated_refresh_token_is_saved_and_the_old_one_is_spent(self):
        self.connected("rotate@example.org")
        old = self.store.connection["refresh"]
        self.assertEqual(self.renew(), "renewed")
        self.assertNotEqual(self.store.connection["refresh"], old)
        self.assertEqual(self.renew(), "renewed")
        # The old token, sent again, is no longer one.
        self.store.connection["refresh"] = old
        self.assertEqual(self.renew(), "invalid_grant")

    def test_a_refusal_with_invalid_grant_is_reported_as_it_is(self):
        self.connected()
        fake.state().revoked.add(self.store.connection["refresh"])
        self.assertEqual(self.renew(), "invalid_grant")
        self.assertEqual(self.store.failed, ["invalid_grant"])
        self.assertEqual(self.store.saved, [])

    def test_a_refusal_of_the_proof_is_reported_as_the_proofs(self):
        self.connected()
        self.store.new_key()
        self.assertEqual(self.renew(), "invalid_dpop_proof")
        self.assertEqual(self.store.failed, ["invalid_dpop_proof"])

    def test_any_other_refusal_is_refused(self):
        self.connected()
        self.net.override = lambda *a: Answer(400, {"account-linking": "passed"}, b'{"error":"invalid_scope"}')
        self.assertEqual(self.renew(), "refused")
        self.net.override = lambda *a: Answer(400, {"account-linking": "refused"}, b'{"error":"invalid_request"}')
        self.assertEqual(self.renew(), "refused")
        self.assertEqual(self.store.failed, ["refused", "refused"])

    def test_a_service_that_doesnt_answer_is_unreachable_and_the_connection_stays(self):
        self.connected()
        for mode in ("failed", "host"):
            fake.configure(relay=mode)
            self.assertEqual(self.renew(), "unreachable")
        self.net.override = lambda *a: Answer(200, {"account-linking": "passed"}, b"nonsense")
        self.assertEqual(self.renew(), "unreachable")
        self.assertEqual(self.store.failed, ["unreachable"] * 3)
        self.assertIsNotNone(self.store.connection)

    def test_a_renewal_that_isnt_due_asks_nothing_of_the_provider(self):
        self.connected()
        self.store.not_due = True
        self.assertEqual(self.renew(), "skipped")
        self.assertEqual(self.net.sent, [])
        self.assertEqual(self.store.failed, [])

    def test_a_renewal_after_a_sign_in_moved_the_connection_keeps_nothing(self):
        self.connected()
        self.store.stale = True
        self.assertEqual(self.renew(), "stale")
        self.assertEqual(self.store.saved, [])
        self.assertEqual(self.store.failed, [])

    def test_a_part_that_fails_is_not_reported_to_the_part_as_the_providers_fault(self):
        self.connected()
        self.under(self.store.renewal())

        def fail(*a, **k):
            raise PartError("unavailable")
        self.bracket.save_renewal = fail
        with self.assertRaises(PartError):
            self.google.renew()
        self.assertEqual(self.store.failed, [])

    def test_a_renewal_asks_for_its_refresh_token_once(self):
        self.connected()
        self.under(self.store.renewal())
        self.google.renew()
        with self.assertRaises(PartError):
            self.bracket.refresh_token()

    def test_a_renewal_that_is_asked_a_nonce_again_gets_a_second_proof(self):
        self.connected()
        fake.configure(nonce="fake-nonce-9")
        self.assertEqual(self.renew(), "renewed")
        self.assertEqual([one[0] for one in self.bracket.proofs], ["fake-nonce-1", "fake-nonce-9"])


class Disconnect(Case):
    def connected(self):
        self.sign_in()
        self.net.sent.clear()

    def test_google_taking_the_revocation_forgets_the_connection(self):
        self.connected()
        refresh = self.store.connection["refresh"]
        self.disconnect()
        self.assertEqual(self.store.disconnected, ["revoked"])
        self.assertIsNone(self.store.connection)
        sent, = self.net.sent
        self.assertEqual(sent["url"], d.REVOKE)
        self.assertEqual(self.net.form(), {"token": refresh})
        self.assertNotIn("DPoP", sent["headers"])
        # The grant is gone at the provider.
        self.assertIn(refresh, fake.state().revoked)

    def test_a_token_already_revoked_is_gone_and_the_connection_is_forgotten(self):
        self.connected()
        fake.state().revoked.add(self.store.connection["refresh"])
        self.disconnect()
        self.assertEqual(self.store.disconnected, ["gone"])
        self.assertIsNone(self.store.connection)

    def test_a_refusal_leaves_the_connection_and_passes_the_providers_error_on(self):
        self.connected()
        self.net.override = lambda *a: Answer(
            400, {}, b'{"error":"invalid_request","error_description":"Missing required parameter: token"}')
        held = self.refuses("provider-refused", self.disconnect)
        self.assertEqual((held.provider, held.description), ("invalid_request", "Missing required parameter: token"))
        self.assertEqual(self.store.disconnected, ["refused"])
        self.assertIsNotNone(self.store.connection)

    def test_a_provider_that_doesnt_answer_leaves_the_connection(self):
        self.connected()
        for name, override in (("raises", lambda *a: (_ for _ in ()).throw(PartError("unreachable"))),
                               ("503", lambda *a: Answer(503, {}, b"<html>"))):
            with self.subTest(name):
                self.net.override = override
                self.under(self.store.disconnect())
                with self.assertRaises(signin.ActRefusal) as held:
                    self.google.disconnect()
                self.assertEqual(held.exception.code, "provider-unreachable")
        self.assertEqual(self.store.disconnected, ["unreachable", "unreachable"])
        self.assertIsNotNone(self.store.connection)

    def test_a_renewal_after_a_disconnect_is_refused_by_google(self):
        self.connected()
        gone = self.store.connection["refresh"]
        self.disconnect()
        self.store.connection = {"refresh": gone, "access": "x"}
        self.assertEqual(self.renew(), "invalid_grant")


if __name__ == "__main__":
    unittest.main()
