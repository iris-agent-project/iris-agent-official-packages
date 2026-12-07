"""The Google package's own fake of Google's sign-in and the relay, by
itself: that it refuses what the real ones refuse, so a program that passes
against it has sent what they accept."""
import hashlib
import json
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

from tests import google_doubles as d
from tests.google_doubles import fake, proof

RELAY = "/v1/google/token"
CHALLENGE = d.b64(hashlib.sha256(b"v" * 43).digest())
STATE = "s" * 43
QUERY = {"response_type": "code", "client_id": fake.CLIENT_ID, "redirect_uri": fake.REDIRECT,
         "scope": "openid email https://www.googleapis.com/auth/tasks", "state": STATE, "code_challenge": CHALLENGE,
         "code_challenge_method": "S256", "access_type": "offline"}


def post(path, fields, headers=None, **more):
    body = fields if isinstance(fields, bytes) else urlencode(fields).encode()
    sent = {"content-type": "application/x-www-form-urlencoded"}
    sent.update(headers or {})
    status, said, content = fake.answer("POST", path, sent, body)
    return status, {k.lower(): v for k, v in said.items()}, (json.loads(content) if content else None)


class SignInPage(unittest.TestCase):
    def setUp(self):
        fake.reset()

    def ask(self, **change):
        query = dict(QUERY, **change)
        query = {k: v for k, v in query.items() if v is not None}
        return fake.answer("GET", "/o/oauth2/v2/auth?" + urlencode(query), {}, b"")

    def test_it_sends_the_browser_back_with_a_code_and_the_granted_scope(self):
        status, said, _ = self.ask()
        self.assertEqual(status, 302)
        back = urlsplit(said["location"])
        self.assertEqual(back.scheme + "://" + back.netloc + back.path, fake.REDIRECT)
        got = parse_qs(back.query)
        self.assertEqual(got["state"], [STATE])
        self.assertEqual(got["scope"], [QUERY["scope"]])

    def test_it_refuses_what_the_real_page_refuses(self):
        for change in ({"response_type": "token"}, {"client_id": "other"}, {"redirect_uri": "https://x.invalid/"},
                       {"code_challenge_method": "plain"}, {"code_challenge": "short"}, {"state": None},
                       {"scope": None}, {"code_challenge": None}, {"prompt": "none"}, {"unknown": "1"}):
            with self.subTest(change=change):
                self.assertEqual(self.ask(**change)[0], 400)

    def test_an_account_can_deny(self):
        status, said, _ = self.ask(login_hint="deny@example.org")
        self.assertEqual(parse_qs(urlsplit(said["location"]).query)["error"], ["access_denied"])


class Relay(unittest.TestCase):
    def setUp(self):
        fake.reset()
        status, said, _ = fake.answer("GET", "/o/oauth2/v2/auth?" + urlencode(QUERY), {}, b"")
        self.code = parse_qs(urlsplit(said["location"]).query)["code"][0]
        self.secret = 12345
        self.exchange = {"grant_type": "authorization_code", "code": self.code, "redirect_uri": fake.REDIRECT,
                         "code_verifier": "v" * 43}

    def proof(self, **more):
        more.setdefault("jti", d.b64(hashlib.sha256(self.code.encode()).digest()))
        more.setdefault("nonce", fake.state().nonce)
        return proof(self.secret, **more)

    def call(self, fields=None, dpop=True, **headers):
        sent = dict(headers)
        if dpop:
            sent["dpop"] = dpop if isinstance(dpop, str) else self.proof()
        return post(RELAY, self.exchange if fields is None else fields, sent)

    def test_a_good_exchange_is_passed_with_google_answer_and_nonce(self):
        status, said, body = self.call()
        self.assertEqual(status, 200)
        self.assertEqual(said["account-linking"], "passed")
        self.assertEqual(said["cache-control"], "no-store")
        self.assertEqual(said["dpop-nonce"], fake.state().nonce)
        self.assertEqual(body["scope"], QUERY["scope"])
        self.assertIn("refresh_token", body)

    def test_it_refuses_a_call_that_is_not_one_of_the_two(self):
        base = self.exchange
        for name, fields in (
                ("a client id", dict(base, client_id="x")), ("a client secret", dict(base, client_secret="x")),
                ("a field missing", {k: v for k, v in base.items() if k != "code_verifier"}),
                ("an empty field", dict(base, code="")), ("an extra field", dict(base, scope="x")),
                ("another redirect", dict(base, redirect_uri="https://x.invalid/")),
                ("no grant type", {k: v for k, v in base.items() if k != "grant_type"}),
                ("a renewal's field in an exchange", dict(base, refresh_token="r"))):
            with self.subTest(name):
                status, said, body = self.call(fields)
                self.assertEqual((status, said["account-linking"]), (400, "refused"), body)
        self.assertEqual(self.call({"grant_type": "password"})[2]["error"], "unsupported_grant_type")
        # A renewal sends no scope.
        self.assertEqual(self.call({"grant_type": "refresh_token", "refresh_token": "r", "scope": "x"})[0], 400)

    def test_it_refuses_a_call_with_no_proof_or_the_wrong_form(self):
        self.assertEqual(self.call(dpop=False)[0], 400)
        self.assertEqual(self.call(dpop="")[0], 400)
        status, said, _ = post(RELAY + "?a=b", self.exchange, {"dpop": self.proof()})
        self.assertEqual(status, 400)
        status, said, _ = post(RELAY, self.exchange, {"dpop": self.proof(), "content-type": "application/json"})
        self.assertEqual(status, 400)
        status, said, _ = post(RELAY, b"a=1&a=2", {"dpop": self.proof()})
        self.assertEqual(status, 400)
        status, said, _ = post(RELAY, b"x" * 8193, {"dpop": self.proof()})
        self.assertEqual((status, said["account-linking"]), (413, "refused"))
        status, said, _ = fake.answer("GET", RELAY, {}, b"")
        self.assertEqual((status, said["allow"]), (405, "POST"))

    def test_google_wants_a_nonce_it_has_given_and_gives_one(self):
        status, said, body = self.call(dpop=self.proof(nonce=None))
        self.assertEqual((status, body["error"], said["dpop-nonce"]), (400, "use_dpop_nonce", fake.state().nonce))
        status, said, body = self.call(dpop=self.proof(nonce="another"))
        self.assertEqual(body["error"], "use_dpop_nonce")
        # The code isn't spent by a call that was asked to try again.
        self.assertEqual(self.call()[0], 200)

    def test_each_part_of_the_proof_is_checked(self):
        for name, wrong in (
                ("htu", {"htu": "https://account-linking-972174195251.us-central1.run.app/v1/google/token"}), ("htm", {"htm": "GET"}),
                ("alg", {"alg": "none"}), ("typ", {"typ": "JWT"}), ("iat", {"iat": 5}),
                ("jti not the code's hash", {"jti": "x" * 43}),
                ("a signature of another key", {"sign_with": 999})):
            with self.subTest(name):
                status, said, body = self.call(dpop=self.proof(**wrong))
                self.assertEqual((status, body["error"]), (400, "invalid_dpop_proof"), body)
        self.assertEqual(self.call(dpop="not-a-jws")[2]["error"], "invalid_dpop_proof")
        self.assertEqual(self.call()[0], 200)

    def test_a_jti_is_used_once(self):
        mine = self.proof(jti=d.b64(hashlib.sha256(self.code.encode()).digest()))
        self.assertEqual(self.call(dpop=mine)[0], 200)
        self.assertEqual(self.call(dpop=mine)[2]["error"], "invalid_dpop_proof")

    def test_a_code_is_spent_once_and_only_with_its_verifier(self):
        self.assertEqual(self.call(dict(self.exchange, code_verifier="w" * 43))[2]["error"], "invalid_grant")
        # A code that was tried and refused is spent, as Google's are.
        self.assertIn(self.code, fake.state().spent)
        self.assertEqual(self.call(dpop=self.proof(jti=d.b64(b"1" * 32)))[2]["error"], "invalid_dpop_proof")

    def test_the_relay_in_front_of_nothing_reports_what_it_would(self):
        fake.configure(relay="failed")
        status, said, body = self.call()
        self.assertEqual((status, said["account-linking"], body["error"]), (502, "failed", "temporarily_unavailable"))
        fake.configure(relay="host")
        status, said, _ = fake.answer("POST", RELAY, {"content-type": "application/x-www-form-urlencoded",
                                                      "dpop": self.proof()}, urlencode(self.exchange).encode())
        self.assertNotIn("account-linking", said)

    def test_a_refresh_token_is_bound_to_the_key_it_was_given_to(self):
        _, _, tokens = self.call()
        renewal = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
        other = proof(999, nonce=fake.state().nonce)
        status, _, body = post(RELAY, renewal, {"dpop": other})
        self.assertEqual(body["error"], "invalid_dpop_proof")
        status, _, body = post(RELAY, renewal, {"dpop": proof(self.secret, nonce=fake.state().nonce)})
        self.assertEqual(status, 200)
        self.assertNotIn("refresh_token", body)


class Google(unittest.TestCase):
    def setUp(self):
        fake.reset()

    def test_a_call_round_the_relay_has_no_client(self):
        status, said, body = post("/token", {"grant_type": "refresh_token", "refresh_token": "r"},
                                  {"dpop": proof(5, nonce=fake.state().nonce)})
        self.assertEqual((status, body["error"]), (401, "invalid_client"))

    def test_the_revocation_takes_a_token_once(self):
        token = fake._make_refresh(d.ADA, 0, "k")
        self.assertEqual(post("/revoke", {"token": token})[0], 200)
        status, _, body = post("/revoke", {"token": token})
        self.assertEqual((status, body["error"]), (400, "invalid_token"))
        # A token the fake didn't make is taken once, as the conformance run's own is, and the one the run
        # has refused never is.
        self.assertEqual(post("/revoke", {"token": "conformance-refresh-token"})[0], 200)
        self.assertEqual(post("/revoke", {"token": "conformance-refresh-token"})[0], 400)
        self.assertEqual(post("/revoke", {"token": "refused-refresh-token"})[0], 400)
        self.assertEqual(post("/revoke", {"token": "has space"})[0], 400)

    def test_the_es256_arithmetic_is_the_curves(self):
        secret = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721
        jwk = fake.jwk_of(fake.public_key(secret))
        # RFC 6979, appendix A.2.5: the public key of this private key.
        self.assertEqual(int.from_bytes(d.unb64(jwk["x"]), "big"),
                         0x60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6)
        signature = fake.sign_es256(secret, b"sample", 7)
        self.assertTrue(fake.verify_es256(jwk, b"sample", signature))
        self.assertFalse(fake.verify_es256(jwk, b"sampl", signature))
        self.assertFalse(fake.verify_es256(jwk, b"sample", signature[:-1] + bytes([signature[-1] ^ 1])))


if __name__ == "__main__":
    unittest.main()
