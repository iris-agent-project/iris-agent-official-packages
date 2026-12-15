"""What the Google sign-in's tests share, beyond tests/support.py: the sign-in
module and the package's fake loaded as a test loads them, a double of the
SDK's credentials that holds to the credentials contract's operations, forms
and bounds, a double of the SDK's HTTP that reaches only the package's
declared addresses, and a browser that asks the fake's sign-in page for a
code."""
import base64
import hashlib
import importlib.util
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qs, parse_qsl, quote, urlsplit

from tests import support as base

GOOGLE = base.package("google")
DECLARED = base.declared(GOOGLE)
fake = base.fake_module(GOOGLE, "fakes/sign_in.py")


def _load(path):
    spec = importlib.util.spec_from_file_location("google_program_" + os.path.splitext(os.path.basename(path))[0],
                                                  os.path.join(GOOGLE, *path.split("/")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


signin = _load("program/signin.py")

OAUTH2 = signin.oauth2_of(DECLARED)
NEEDS = signin.needs_of(DECLARED)
# Each need's scopes, by their ids: what the system asks a sign-in for when every
# scope was left on at install.
SCOPES = {need["id"]: [scope["id"] for scope in need["scopes"]] for need in DECLARED["needs"]}
RELAY = OAUTH2["through"]["token"]
REVOKE = OAUTH2["revoke"]
ADA = "ada@example.org"


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class PartError(Exception):
    """A failure of the extension credentials component: its closed code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Begun(object):
    def __init__(self, state, need, expires_in, scopes):
        self.state, self.need, self.expires_in, self.scopes = state, need, expires_in, scopes


class Store(object):
    """What the system holds for the program: one ES256 key, the pending sign-in,
    and the connection. Each bracket the program works under is one of its
    brackets, made by connect, finish, renewal or disconnect. scopes is
    what a sign-in is asked for: the need's scopes left on, every one unless
    a test sets them."""

    def __init__(self, need="calendar"):
        self.need = need
        self.scopes = None
        self.secret = secrets.randbelow(fake._N - 1) + 1
        self.pending = None
        self.taken = False
        self.connection = None
        self.saved = []
        self.dropped = 0
        self.busy = False
        self.stale = False
        self.not_due = False
        self.failed = []
        self.disconnected = []
        self.begun = 0

    def connect(self):
        return Bracket(self, "connect")

    def finish(self):
        return Bracket(self, "finish")

    def renewal(self):
        return Bracket(self, "renewal")

    def disconnect(self):
        return Bracket(self, "disconnect")

    def new_key(self):
        """A key the refresh token wasn't given to."""
        self.secret = secrets.randbelow(fake._N - 1) + 1


class Bracket(object):
    """The SDK's credentials, as one bracket holds them."""

    def __init__(self, store, kind):
        self.store, self.kind = store, kind
        self.proofs = []
        self.read = False
        self.signed = []

    def _only(self, *kinds):
        if self.kind not in kinds:
            raise ValueError("not under this bracket")

    def begin_sign_in(self):
        self._only("connect")
        if self.store.busy:
            raise PartError("busy")
        self.store.begun += 1
        state = b64(secrets.token_bytes(32))
        self.store.pending = {"state": state, "need": self.store.need}
        scopes = SCOPES.get(self.store.need, []) if self.store.scopes is None else self.store.scopes
        return Begun(state, self.store.need, 600, list(scopes))

    def drop_sign_in(self):
        self._only("connect")
        self.store.dropped += 1
        self.store.pending = None

    def take_sign_in(self, state):
        self._only("finish")
        pending = self.store.pending
        if pending is None or pending["state"] != state:
            raise PartError("no-sign-in")
        self.store.pending, self.store.taken = None, True
        return pending["need"]

    def sign(self, nonce=None, jti=None):
        self._only("finish", "renewal")
        if self.kind == "finish" and not self.store.taken:
            raise PartError("wrong-step")
        if self.kind == "renewal" and not self.read:
            raise PartError("wrong-step")
        if len(self.proofs) == 2:
            raise PartError("spent")
        if jti is not None and (self.kind != "finish" or re.fullmatch(r"[A-Za-z0-9_-]{43}", jti) is None):
            raise PartError("bad-request")
        if nonce is not None and re.fullmatch(r"[\x21\x23-\x5b\x5d-\x7e]{1,512}", nonce) is None:
            raise PartError("bad-request")
        self.proofs.append((nonce, jti))
        return proof(self.store.secret, jti=jti or b64(secrets.token_bytes(32)), nonce=nonce)

    def save_sign_in(self, access_token, refresh_token, scopes, subject, label, expires_in=None):
        self._only("finish")
        for value in (access_token, refresh_token):
            if not isinstance(value, str) or re.fullmatch(r"[\x21-\x7e]{1,8192}", value) is None:
                raise PartError("bad-request")
        if not refresh_token:
            raise PartError("no-refresh-token")
        if expires_in is not None and (type(expires_in) is not int or not 1 <= expires_in <= 86400):
            raise PartError("bad-request")
        if scopes is not None and (len(scopes) > 64 or any(not 1 <= len(one) <= 200 for one in scopes)):
            raise PartError("bad-request")
        if not 1 <= len(subject) <= 255 or not 1 <= len(label) <= 254:
            raise PartError("bad-request")
        self.store.taken = False
        covered = list(SCOPES[self.store.need]) if scopes is None else list(scopes)
        self.store.connection = {"access": access_token, "refresh": refresh_token, "expires_in": expires_in,
                                 "scopes": scopes, "covered": covered, "subject": subject, "label": label}
        self.store.saved.append(dict(self.store.connection))

    def refresh_token(self):
        self._only("renewal", "disconnect")
        if self.kind == "renewal" and self.store.not_due:
            raise PartError("not-due")
        if self.read:
            raise PartError("spent")
        self.read = True
        return self.store.connection["refresh"]

    def save_renewal(self, access_token, expires_in=None, refresh_token=None, scopes=None):
        self._only("renewal")
        if not self.read:
            raise PartError("wrong-step")
        if self.store.stale:
            raise PartError("stale")
        self.store.connection["access"] = access_token
        if refresh_token is not None:
            self.store.connection["refresh"] = refresh_token
        self.store.saved.append({"renewal": True, "access": access_token, "expires_in": expires_in,
                                 "refresh": refresh_token, "scopes": scopes})

    def renewal_failed(self, outcome):
        self._only("renewal")
        if outcome not in ("invalid_grant", "invalid_dpop_proof", "refused", "unreachable"):
            raise PartError("bad-request")
        self.store.failed.append(outcome)

    def disconnected(self, outcome):
        self._only("disconnect")
        if outcome not in ("revoked", "gone", "refused", "unreachable"):
            raise PartError("bad-request")
        self.store.disconnected.append(outcome)
        if outcome in ("revoked", "gone"):
            self.store.connection = None


def proof(secret, htu=None, htm="POST", jti=None, nonce=None, iat=None, typ="dpop+jwt", alg="ES256", sign_with=None):
    """A DPoP proof of the key, as the store makes one; the arguments make a
    wrong one."""
    jwk = fake.jwk_of(fake.public_key(secret))
    head = b64(json.dumps({"typ": typ, "alg": alg, "jwk": jwk}, separators=(",", ":")).encode("ascii"))
    claims = {"htm": htm, "htu": htu or fake.TOKEN, "iat": int(time.time()) if iat is None else iat,
              "jti": jti or b64(secrets.token_bytes(32))}
    if nonce is not None:
        claims["nonce"] = nonce
    body = b64(json.dumps(claims, separators=(",", ":")).encode("ascii"))
    signature = fake.sign_es256(sign_with or secret, (head + "." + body).encode("ascii"),
                                secrets.randbelow(fake._N - 1) + 1)
    return head + "." + body + "." + b64(signature)


class Answer(object):
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class Net(object):
    """The SDK's HTTP, for a program that reaches the relay's token address
    and Google's revocation address and no other. Each request is kept."""

    def __init__(self, reaches=(RELAY, REVOKE)):
        self.reaches = reaches
        self.sent = []
        self.override = None

    def post(self, url, headers=None, body=None, timeout=30, limit=1048576):
        if url not in self.reaches:
            raise PartError("not-declared")
        self.sent.append({"url": url, "headers": dict(headers or {}), "body": body})
        if self.override is not None:
            made = self.override(url, headers, body)
            if made is not None:
                return made
        parts = urlsplit(url)
        status, said, content = fake.answer("POST", parts.path, {k.lower(): v for k, v in (headers or {}).items()},
                                            body or b"")
        return Answer(status, {k.lower(): v for k, v in said.items()}, content)

    def form(self, index=-1):
        return dict(parse_qsl(self.sent[index]["body"].decode("ascii")))


def browse(start, login_hint=None):
    """What the account's browser comes back with from the sign-in page: the
    fake's answer to the authorize address inside the start address, as a
    dict of what its return carries (code, state, scope or error)."""
    fragment = parse_qs(urlsplit(start).fragment, strict_parsing=True)
    authorize = fragment["authorize"][0]
    if login_hint:
        authorize += "&login_hint=" + quote(login_hint)
    parts = urlsplit(authorize)
    status, said, _ = fake.answer("GET", parts.path + "?" + parts.query, {}, b"")
    if status != 302:
        return {"status": status}
    back = urlsplit(said["location"])
    return {key: value[0] for key, value in parse_qs(back.query).items()}
