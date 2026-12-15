"""A fake of Google's sign-in and of the account-linking relay in front of its
token address, as the OAuth 2.0 and DPoP references and the relay's contract
give them:

    GET   /google/start          the relay's start page (the publisher's host):
                                 it sends the browser on to the sign-in
                                 address its fragment holds
    GET   /o/oauth2/v2/auth      the sign-in page (accounts.google.com): the
                                 account's browser asks for a code
    POST  /token                 Google's token address (oauth2.googleapis.com)
    POST  /revoke                Google's revocation address
    POST  /v1/google/token       the relay's address (the publisher's host)

What it checks, as the real ones do:

    the sign-in page   response_type code, the client ID, the return address,
                       a scope, a state, an S256 challenge of 43 characters,
                       and no parameter it doesn't know; the account is the
                       one named by login_hint, or ada@example.org
    the relay          a POST of a form of at most 8 KiB, no query, exactly
                       the fields of an exchange or of a renewal, none empty
                       or twice, no client_id and no client_secret, one DPoP
                       header, and an exchange's redirect_uri the registered
                       return address; it adds the client ID and secret, and
                       answers Account-Linking: passed with Google's own status,
                       body and DPoP-Nonce
    Google's token     the client ID and secret (a call that goes round the
                       relay has none: invalid_client); a DPoP proof whose
                       signature, typ, alg, htm, htu, iat, jti and nonce hold
                       (an unseen nonce is 400 use_dpop_nonce, with a new one
                       in DPoP-Nonce); a code spent once, and only with its
                       verifier (the S256 challenge it was given); for an
                       exchange, the proof's jti the unpadded base64url
                       SHA-256 of the code; a refresh token only with the
                       key it was given to; a jti once
    the revocation     400 invalid_token for a token revoked or unknown

The code, the refresh token and the access token say what they are for, so
the fake keeps nothing but what was spent, revoked, rotated or seen, and
that in one place its three addresses share. An account is named by its
address:

    ada@example.org         a verified account, granted what was asked
    unverified@example.org  an email Google hasn't verified
    norefresh@example.org   an answer with no refresh token
    noscope@example.org     an answer with no scope member
    partial@example.org     granted its identity and none of the rest
    noid@example.org        an answer with no id_token
    rotate@example.org      a renewal gives a new refresh token, and the old
                            one is spent
    deny@example.org        refuses at the sign-in page: access_denied

Nothing leaves the fake. It's the Google package's own: its conformance.json
names it for each host it answers. A test of the fake calls reset() first,
configure(...) to make a call fail, and reads state().
"""
import base64
import hashlib
import json
import sys
import time
import types
from urllib.parse import parse_qsl, urlencode, urlsplit

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REDIRECT = "https://account-linking-972174195251.us-central1.run.app/google"
CLIENT_ID = "972174195251-f3s54h6kc0lht2rrn6ig62ukafdoc7se.apps.googleusercontent.com"
CLIENT_SECRET = "GOCSPX-fake-secret"
IDENTITY = ("openid", "email", "profile")
IDENTITY_ONLY = ("openid", "email")

_JSON = {"content-type": "application/json; charset=UTF-8", "cache-control": "no-store"}
_SHARED = "google_sign_in_fake_state"


def state():
    """What the fake keeps: the codes spent, the proofs' jtis seen, the refresh
    token families revoked or at which generation, the nonce Google asks for,
    the relay's mode (None, "refused", "failed" or "host") and a count of tokens made.
    One object for all three of the fake's hosts, which the run loads
    apart."""
    held = sys.modules.get(_SHARED)
    if held is None:
        held = types.ModuleType(_SHARED)
        sys.modules[_SHARED] = held
        reset()
    return held


def reset():
    """Forgets everything the fake kept."""
    held = sys.modules.get(_SHARED)
    if held is None:
        held = types.ModuleType(_SHARED)
        sys.modules[_SHARED] = held
    held.spent, held.jtis, held.revoked, held.generation = set(), set(), set(), {}
    held.nonce, held.relay, held.made = "fake-nonce-1", None, 0
    held.proofs = []
    return held


def configure(**kept):
    """Sets what the fake keeps: nonce, relay."""
    for name, value in kept.items():
        setattr(state(), name, value)


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _json(status, value, headers=None):
    return status, dict(_JSON, **(headers or {})), json.dumps(value, separators=(",", ":")).encode("utf-8")


def _oauth_error(status, code, description, headers=None):
    return _json(status, {"error": code, "error_description": description}, headers)


def _header(headers, name):
    for one, value in headers.items():
        if one.lower() == name:
            return value
    return None


# ES256 over P-256, in plain integers: the run has no crypto library, and the
# fake needs to check a proof's signature, and a test to make one.

_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0]:
        if (a[1] + b[1]) % _P == 0:
            return None
        slope = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, _P) % _P
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P) % _P
    x = (slope * slope - a[0] - b[0]) % _P
    return x, (slope * (a[0] - x) - a[1]) % _P


def _times(k, point):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point = _add(point, point)
        k >>= 1
    return out


def _on_curve(point):
    x, y = point
    return 0 < x < _P and 0 < y < _P and (y * y - (x * x * x - 3 * x + _B)) % _P == 0


def public_key(secret):
    """The public key of a private one, an integer from 1 to n - 1: the JWK's
    x and y."""
    return _times(secret, _G)


def jwk_of(point):
    return {"kty": "EC", "crv": "P-256", "x": _b64(point[0].to_bytes(32, "big")), "y": _b64(point[1].to_bytes(32, "big"))}


def thumbprint(jwk):
    """RFC 7638's thumbprint of a P-256 JWK."""
    text = '{"crv":"P-256","kty":"EC","x":"%s","y":"%s"}' % (jwk["x"], jwk["y"])
    return _b64(hashlib.sha256(text.encode("ascii")).digest())


def sign_es256(secret, message, nonce_k):
    """A JWS signature of the message: r and s as 64 bytes. nonce_k is the
    signature's own secret number, from 1 to n - 1."""
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    r = _times(nonce_k, _G)[0] % _N
    s = pow(nonce_k, -1, _N) * (z + r * secret) % _N
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def verify_es256(jwk, message, signature):
    if len(signature) != 64:
        return False
    r, s = int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
    if not (0 < r < _N and 0 < s < _N):
        return False
    point = (int.from_bytes(_unb64(jwk["x"]), "big"), int.from_bytes(_unb64(jwk["y"]), "big"))
    if not _on_curve(point):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, _N)
    found = _add(_times(z * w % _N, _G), _times(r * w % _N, point))
    return found is not None and found[0] % _N == r


def _proof(text, jti_of_code, nonce_wanted):
    """The check of a DPoP proof: the key's thumbprint, or an error answer."""
    refused = lambda why: _oauth_error(400, "invalid_dpop_proof", why)
    try:
        head, claims, sig = text.split(".")
        header = json.loads(_unb64(head))
        body = json.loads(_unb64(claims))
        signature = _unb64(sig)
    except (ValueError, TypeError):
        return None, refused("The proof isn't a compact JWS.")
    jwk = header.get("jwk") if isinstance(header, dict) else None
    if (not isinstance(header, dict) or not isinstance(body, dict) or header.get("typ") != "dpop+jwt"
            or header.get("alg") != "ES256" or not isinstance(jwk, dict)
            or sorted(jwk) != ["crv", "kty", "x", "y"] or jwk["kty"] != "EC" or jwk["crv"] != "P-256"):
        return None, refused("The proof's header isn't a DPoP proof's.")
    try:
        if not verify_es256(jwk, (head + "." + claims).encode("ascii"), signature):
            return None, refused("The proof's signature doesn't hold.")
    except (ValueError, TypeError, KeyError):
        return None, refused("The proof's key can't be read.")
    if body.get("htm") != "POST" or body.get("htu") != TOKEN:
        return None, refused("The proof is for another method or address.")
    if type(body.get("iat")) is not int or abs(time.time() - body["iat"]) > 300:
        return None, refused("The proof's time is out.")
    jti = body.get("jti")
    if not isinstance(jti, str) or not jti:
        return None, refused("The proof has no jti.")
    if jti_of_code is not None and jti != jti_of_code:
        return None, refused("The proof's jti isn't the code's hash.")
    if body.get("nonce") != nonce_wanted:
        return None, _oauth_error(400, "use_dpop_nonce", "Authorization server requires nonce in DPoP proof.",
                                  {"dpop-nonce": nonce_wanted})
    if jti in state().jtis:
        return None, refused("The proof's jti was used before.")
    state().jtis.add(jti)
    return thumbprint(jwk), None


# Accounts

def _account(user):
    return {"verified": user != "unverified@example.org", "refresh": user != "norefresh@example.org",
            "scope": user != "noscope@example.org", "partial": user == "partial@example.org",
            "id": user != "noid@example.org", "rotates": user == "rotate@example.org"}


def _make_refresh(user, generation, jkt):
    return "1//0Fake-" + _b64(json.dumps({"u": user, "g": generation, "k": jkt}, separators=(",", ":")).encode("utf-8"))


REFUSED_REFRESH_TOKEN = "refused-refresh-token"


def _read_refresh(token):
    """A refresh token's family, or None for one that is none. A token this
    fake didn't make, such as the conformance run's own, is a token of a
    verified account that no key was given to, but the one the run has
    refused."""
    try:
        if not token.startswith("1//0Fake-"):
            if token and token != REFUSED_REFRESH_TOKEN and token.isascii() and token.isprintable() and " " not in token:
                return {"u": "conformance@example.com", "g": 0, "k": None}
            return None
        held = json.loads(_unb64(token[len("1//0Fake-"):]))
        return held if sorted(held) == ["g", "k", "u"] else None
    except (ValueError, TypeError, AttributeError):
        return None


def _access(user):
    state().made += 1
    return "ya29.Fake" + _b64(hashlib.sha256(("%s %d" % (user, state().made)).encode("utf-8")).digest())[:30]


def _id_token(user, verified):
    payload = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "1" + str(abs(hash_of(user)))[:20],
               "email": user, "email_verified": verified}
    return ".".join([_b64(b'{"alg":"RS256","typ":"JWT"}'), _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
                     _b64(b"fake-signature")])


def hash_of(text):
    """A number from text, the same on every run."""
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


# The sign-in page

def _authorize(query):
    given = {}
    for name, value in parse_qsl(query, keep_blank_values=True):
        if name in given:
            return _oauth_error(400, "invalid_request", "A parameter was given twice.")
        given[name] = value
    known = {"response_type", "client_id", "redirect_uri", "scope", "state", "code_challenge", "code_challenge_method",
             "access_type", "include_granted_scopes", "prompt", "login_hint"}
    if (set(given) - known or given.get("response_type") != "code" or given.get("client_id") != CLIENT_ID
            or given.get("redirect_uri") != REDIRECT or given.get("code_challenge_method") != "S256"
            or len(given.get("code_challenge", "")) != 43 or not given.get("state") or not given.get("scope")):
        return _oauth_error(400, "invalid_request", "The sign-in address is wrong.")
    if given.get("prompt") == "none":
        return _oauth_error(400, "invalid_request", "No prompt none.")
    user = given.get("login_hint", "ada@example.org")
    if user == "deny@example.org":
        back = REDIRECT + "?" + urlencode({"error": "access_denied", "state": given["state"]})
        return 302, {"location": back, "cache-control": "no-store"}, b""
    asked = given["scope"].split(" ")
    granted = [one for one in asked if one in IDENTITY_ONLY] if _account(user)["partial"] else asked
    code = "4/0Fake-" + _b64(json.dumps({"c": given["code_challenge"], "s": granted, "u": user},
                                        separators=(",", ":")).encode("utf-8"))
    back = REDIRECT + "?" + urlencode({"state": given["state"], "code": code, "scope": " ".join(granted)})
    return 302, {"location": back, "cache-control": "no-store"}, b""


# Google's token address

def _google_token(form, dpop):
    """Google's answer to a token call whose fields are form."""
    held = state()
    if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
        return _oauth_error(401, "invalid_client", "The OAuth client was not found.")
    kind = form.get("grant_type")
    if kind not in ("authorization_code", "refresh_token"):
        return _oauth_error(400, "unsupported_grant_type", "Invalid grant_type.")
    if dpop is None:
        return _oauth_error(400, "invalid_dpop_proof", "A DPoP proof is required.")
    code = refresh = None
    if kind == "authorization_code":
        try:
            code = json.loads(_unb64(form["code"][len("4/0Fake-"):])) if form["code"].startswith("4/0Fake-") else None
        except (ValueError, KeyError, TypeError):
            code = None
        wanted = _b64(hashlib.sha256(form.get("code", "").encode("ascii", "replace")).digest())
    else:
        refresh = _read_refresh(form.get("refresh_token", ""))
        wanted = None
    jkt, refused = _proof(dpop, wanted, held.nonce)
    if refused:
        return refused
    if kind == "authorization_code":
        sent = form.get("code", "")
        if (code is None or sent in held.spent or not isinstance(code, dict) or sorted(code) != ["c", "s", "u"]
                or _b64(hashlib.sha256(form.get("code_verifier", "").encode("ascii", "replace")).digest()) != code["c"]
                or form.get("redirect_uri") != REDIRECT):
            held.spent.add(sent)
            return _oauth_error(400, "invalid_grant", "Bad Request")
        held.spent.add(sent)
        user, granted = code["u"], code["s"]
        traits = _account(user)
        out = {"access_token": _access(user), "expires_in": 3599, "token_type": "Bearer"}
        if traits["scope"]:
            out["scope"] = " ".join(granted)
        if traits["refresh"]:
            out["refresh_token"] = _make_refresh(user, 0, jkt)
        if traits["id"] and "openid" in granted:
            out["id_token"] = _id_token(user, traits["verified"])
        held.generation[user] = 0
        return _json(200, out, {"dpop-nonce": held.nonce})
    if refresh is None or form["refresh_token"] in held.revoked:
        return _oauth_error(400, "invalid_grant", "Token has been expired or revoked.")
    user = refresh["u"]
    if refresh["g"] != held.generation.get(user, 0):
        return _oauth_error(400, "invalid_grant", "Token has been expired or revoked.")
    if refresh["k"] is not None and refresh["k"] != jkt:
        return _oauth_error(400, "invalid_dpop_proof", "The proof's key isn't the token's.")
    traits = _account(user)
    out = {"access_token": _access(user), "expires_in": 3599, "token_type": "Bearer"}
    if traits["scope"]:
        out["scope"] = "openid email"
    if traits["rotates"]:
        held.generation[user] = refresh["g"] + 1
        held.revoked.add(form["refresh_token"])
        out["refresh_token"] = _make_refresh(user, refresh["g"] + 1, jkt)
    return _json(200, out, {"dpop-nonce": held.nonce})


def _revoke(form):
    refresh = _read_refresh(form.get("token", ""))
    if refresh is None or form["token"] in state().revoked:
        return _oauth_error(400, "invalid_token", "Token expired or revoked")
    state().revoked.add(form["token"])
    return 200, {"content-type": "application/json; charset=UTF-8"}, b"{}"


# The relay

_EXCHANGE = ("grant_type", "code", "redirect_uri", "code_verifier")
_RENEWAL = ("grant_type", "refresh_token")


def _relay(headers, body, path):
    refused = lambda status, code, why: _oauth_error(status, code, why, {"account-linking": "refused"})
    if "?" in path:
        return refused(400, "invalid_request", "A query.")
    if len(body) > 8192:
        return refused(413, "invalid_request", "Too large.")
    if (_header(headers, "content-type") or "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        return refused(400, "invalid_request", "Another content type.")
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=bool(body))
    except ValueError:
        return refused(400, "invalid_request", "Not a form.")
    form = {}
    for name, value in pairs:
        if name in form or not value:
            return refused(400, "invalid_request", "A field twice, or empty.")
        form[name] = value
    kind = form.get("grant_type")
    if kind not in ("authorization_code", "refresh_token"):
        return refused(400, "unsupported_grant_type" if kind else "invalid_request", "No grant type.")
    if sorted(form) != sorted(_EXCHANGE if kind == "authorization_code" else _RENEWAL):
        return refused(400, "invalid_request", "The call's fields aren't the call's.")
    if kind == "authorization_code" and form["redirect_uri"] != REDIRECT:
        return refused(400, "invalid_request", "Not the registered return address.")
    dpop = _header(headers, "dpop")
    if not dpop:
        return refused(400, "invalid_request", "No DPoP proof.")
    mode = state().relay
    if mode == "refused":
        return refused(400, "invalid_request", "The relay refuses this call.")
    if mode == "failed":
        return _oauth_error(502, "temporarily_unavailable", "The provider couldn't be reached.", {"account-linking": "failed"})
    if mode == "host":
        return 502, {"content-type": "text/html"}, b"<html>Bad gateway</html>"
    status, said, content = _google_token(dict(form, client_id=CLIENT_ID, client_secret=CLIENT_SECRET), dpop)
    passed = {"account-linking": "passed"}
    if "dpop-nonce" in said:
        passed["dpop-nonce"] = said["dpop-nonce"]
    return status, dict(_JSON, **passed), content


def answer(method, path, headers, body):
    """The fake's answer to one request: a status, headers and a body."""
    target = urlsplit(path)
    where = target.path
    if where == "/o/oauth2/v2/auth" and method == "GET":
        return _authorize(target.query)
    if where == "/google/start" and method == "GET":
        # The relay's start page: it sends the browser on to the sign-in address in its fragment, which a
        # browser would then do, and the answer is what the provider's return then carries.
        given = dict(parse_qsl(target.fragment, keep_blank_values=True))
        address = urlsplit(given.get("authorize", ""))
        if sorted(given) != ["authorize", "return"] or address.path != "/o/oauth2/v2/auth":
            return _oauth_error(400, "invalid_request", "Start again from the system:")
        return _authorize(address.query)
    if where == "/v1/google/token":
        if method != "POST":
            return _oauth_error(405, "invalid_request", "POST only.", {"account-linking": "refused", "allow": "POST"})
        return _relay(headers, body, path)
    if where in ("/token", "/revoke") and method == "POST":
        try:
            form = dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
        except ValueError:
            return _oauth_error(400, "invalid_request", "Not a form.")
        if where == "/revoke":
            return _revoke(form)
        return _google_token(form, _header(headers, "dpop"))
    return _oauth_error(404, "invalid_request", "Not found.")
