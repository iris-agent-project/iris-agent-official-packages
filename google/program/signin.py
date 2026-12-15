"""The Google program's sign-in: connecting an account, renewing its access
and disconnecting it.

Google's sign-in is OAuth 2.0 with PKCE (RFC 7636), and its tokens are bound
to a key with DPoP (RFC 9449). The program does all of it. The system keeps the
tokens and the key, and answers a few operations over the SDK's credentials:
the state of a sign-in, a signed proof, a save. This file makes no request
and reads no credential except through the two objects it is given:

    creds   the SDK's `credentials` surface: begin_sign_in, drop_sign_in,
            take_sign_in, sign, save_sign_in, refresh_token, save_renewal,
            renewal_failed, disconnected
    net     the SDK's `http`: post(url, headers=, body=) answering an object
            with status, headers by lowercase name and body as bytes

A call to a token address goes through the publisher's relay, which adds the
registration's client ID and secret; the revocation goes to Google itself.
Nothing here logs or raises a token, a code, a verifier or a proof, and a
failure says one closed code. A provider's own error code and description
pass through as given, bounded, as the contract for an extension's credentials
says they may.
"""
import base64
import hashlib
import json
import os
import re
import time
from urllib.parse import quote_plus, urlsplit

# How long one call to the relay or Google may take. The relay gives Google
# 15 seconds, and the program waits longer, so that a slow Google gets the
# relay's own answer and not a dropped call.
CALL_SECONDS = 25
# The most bytes of an answer the program reads: the relay passes none longer than 64 KiB.
ANSWER_BYTES = 65536
# The most sign-ins under way in this program's memory.
MOST_PENDING = 256
# A proof is made once, and once more with the provider's nonce.
MOST_PROOFS = 2

# The parameters the program sets itself; a package's authorizeParameters may
# name none of them.
OWN = frozenset(("response_type", "client_id", "redirect_uri", "scope", "state", "code_challenge",
                 "code_challenge_method"))

_STATE = re.compile(r"[A-Za-z0-9_-]{16,128}")
_CODE = re.compile(r"[\x21-\x7e]{1,2048}")
_TOKEN = re.compile(r"[\x21-\x7e]{1,8192}")
_NONCE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]{1,512}")
_PROVIDER = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_HOST = re.compile(r"[a-z0-9.-]{1,253}")


class ActRefusal(Exception):
    """An act that fails with one code from the act's closed list:
    connect-busy, connect-ended, declined, provider-refused,
    provider-unreachable, not-connectable or failed. provider and description
    are the provider's own, where the code is one of the first four."""

    def __init__(self, code, provider=None, description=None):
        super().__init__(code)
        self.code = code
        self.provider = provider
        self.description = description


class _Said(Exception):
    """What a call out came to when it didn't give tokens. kind is `relay` (the
    relay refused the call itself), `unreachable` (nobody answered, or what
    answered can't be read) or `provider` (Google refused, with its own code
    and description)."""

    def __init__(self, kind, provider=None, description=None):
        super().__init__(kind)
        self.kind = kind
        self.provider = provider
        self.description = description


class Tokens(object):
    """A token answer, read: access, refresh (or None), expires_in (an integer
    from 1 to 86400, or None), scopes (a list, or None where the answer named
    none) and id_token (or None)."""

    __slots__ = ("access", "refresh", "expires_in", "scopes", "id_token")


# The pieces that need no network and no credentials.

def verifier():
    """A PKCE code verifier: 32 random bytes as 43 base64url characters."""
    return _b64(os.urandom(32))


def challenge(held):
    """The S256 challenge of a verifier (RFC 7636, section 4.2)."""
    return _b64(hashlib.sha256(held.encode("ascii")).digest())


def jti_of(code):
    """The `jti` of an exchange's proof. Google's rule: the unpadded base64url
    SHA-256 of the code, exactly as the program received it."""
    return _b64(hashlib.sha256(code.encode("ascii")).digest())


def scope_of(scopes, identity):
    """A sign-in's scope: the need's scopes, then the identity
    permissions, each once."""
    seen, out = set(), []
    for one in list(scopes) + list(identity):
        if one not in seen:
            seen.add(one)
            out.append(one)
    return out


def needs_of(manifest):
    """The ids of the manifest's needs. A sign-in names one of them, and
    asks Google for the scopes the system gives with it: those left on."""
    return [need["id"] for need in manifest.get("needs", ())]


def oauth2_of(manifest):
    """The oauth2 member of the manifest's one credential requirement."""
    for one in manifest.get("requirements", ()):
        if one.get("requires") == "credential" and "oauth2" in one:
            return one["oauth2"]
    raise ValueError("a manifest with no sign-in")


def authorize_address(oauth2, scopes, state, code_challenge):
    """The address the account's browser goes to at the provider. It asks
    exactly the scopes the system gives, and the manifest doesn't ask Google to
    fold in an earlier grant (include_granted_scopes), so that the token holds
    no scope an administrator turned off or the account didn't tick."""
    query = [
        "response_type=code",
        "client_id=" + quote_plus(oauth2["clientId"]),
        "redirect_uri=" + quote_plus(oauth2["redirect"]),
        "scope=" + quote_plus(" ".join(scope_of(scopes, oauth2["identity"]))),
        "state=" + quote_plus(state),
        "code_challenge=" + code_challenge,
        "code_challenge_method=S256",
    ]
    for one in oauth2.get("authorizeParameters", ()):
        query.append(quote_plus(one["name"]) + "=" + quote_plus(one["value"]))
    return oauth2["authorize"] + "?" + "&".join(query)


def start_page(oauth2):
    """The page the sign-in starts at: the declared `oauth2.start`, and where
    a package doesn't declare one, its return address with /start after it."""
    declared = oauth2.get("start")
    if declared is not None:
        return declared
    path = urlsplit(oauth2["redirect"]).path
    if not path or path == "/" or path.count("/") != 1:
        raise ActRefusal("failed")
    return oauth2["redirect"] + "/start"


def start_address(oauth2, origin, authorize):
    """What the connect act answers: the start page, then `#`, then the
    instance's origin and the provider's address, form-encoded as a
    browser's URLSearchParams writes them."""
    return start_page(oauth2) + "#return=" + quote_plus(origin) + "&authorize=" + quote_plus(authorize)


def valid_origin(text):
    """Whether text is an origin as a browser writes one: http or https, a
    lowercase host, an optional port that isn't the scheme's own, and nothing
    after it, not even a slash."""
    if not isinstance(text, str) or len(text) > 300 or not text.isascii():
        return False
    scheme, found, rest = text.partition("://")
    if not found or scheme not in ("http", "https") or not rest:
        return False
    if rest.startswith("["):
        end = rest.find("]")
        if end < 0:
            return False
        inner, port = rest[1:end], rest[end + 1:]
        if not inner or re.fullmatch(r"[0-9a-f:.]+", inner) is None:
            return False
        if port:
            if not port.startswith(":"):
                return False
            port = port[1:]
            if not port:
                return False
    else:
        host, colon, port = rest.partition(":")
        if colon and not port:
            return False
        if (not host or _HOST.fullmatch(host) is None or host[0] in ".-" or ".." in host):
            return False
    if port:
        if len(port) > 5 or not port.isdigit() or port[0] == "0":
            return False
        number = int(port)
        if number > 65535 or (scheme == "https" and number == 443) or (scheme == "http" and number == 80):
            return False
    return True


def read_tokens(body, identity=False):
    """A token answer as Tokens, or None where it can't be read: not a JSON
    object, an access token or a refresh token that can't be a credential, a
    scope that isn't a string. expires_in outside 1 to 86400 is None, which
    says the access token lasts the default."""
    try:
        said = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(said, dict):
        return None
    held = Tokens()
    held.access = said.get("access_token")
    if not isinstance(held.access, str) or _TOKEN.fullmatch(held.access) is None:
        return None
    held.refresh = said.get("refresh_token")
    if held.refresh is not None and (not isinstance(held.refresh, str) or _TOKEN.fullmatch(held.refresh) is None):
        return None
    held.id_token = said.get("id_token")
    if held.id_token is not None and not isinstance(held.id_token, str):
        return None
    life = said.get("expires_in")
    held.expires_in = None
    if isinstance(life, (int, float)) and not isinstance(life, bool) and 1 <= life <= 86400:
        held.expires_in = int(life)
    held.scopes = None
    if "scope" in said:
        if not isinstance(said["scope"], str):
            return None
        held.scopes = said["scope"].split()
        if len(held.scopes) > 64 or any(len(one) > 200 for one in held.scopes):
            return None
    return held


def identity_of(id_token):
    """The outside account an id_token names: (subject, email, verified), or
    None where it can't be read. Its signature isn't checked: it names the
    connection, it came from the publisher's service over TLS, and that
    service is in the path of every token anyway."""
    if id_token is None:
        return None
    parts = id_token.split(".")
    if len(parts) != 3 or not parts[1]:
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)).decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(claims, dict):
        return None
    subject, email = claims.get("sub"), claims.get("email")
    if not _printable(subject, 255) or not _printable(email, 254) or "@" not in email:
        return None
    return subject, email, claims.get("email_verified") is True


def provider_error(body):
    """The error a provider's answer gives, as (code, description), the
    description None where it is missing or can't pass; or None where the
    answer holds no error code."""
    try:
        said = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(said, dict) or not isinstance(said.get("error"), str) or not said["error"]:
        return None
    code = said["error"] if _PROVIDER.fullmatch(said["error"]) else None
    description = said.get("error_description")
    if not isinstance(description, str) or not 0 < len(description) <= 1024 or not description.isprintable():
        description = None
    return code, description


def bounded(provider, description):
    """A provider's code and description, each as the act may carry it, or
    None."""
    if not isinstance(provider, str) or _PROVIDER.fullmatch(provider) is None:
        provider = None
    if not isinstance(description, str) or not 0 < len(description) <= 1024 or not description.isprintable():
        description = None
    return provider, description


# What an act and a renewal are, over the two objects.

class Google(object):
    """Google's sign-in, over the SDK's credentials and its HTTP.

    oauth2 is the manifest's `oauth2` member, and needs is its needs' ids
    (needs_of). One of these holds the sign-ins
    under way, which is why a restart of the program ends them: the system keeps
    the sign-in's state, and the verifier lives only here.
    """

    def __init__(self, creds, net, oauth2, needs, clock=time.monotonic):
        self.creds, self.net, self.oauth2, self.needs, self.clock = creds, net, oauth2, needs, clock
        self.pending = {}
        # The last nonce Google gave for its token address, which the next
        # proof carries, so that a call doesn't first be refused for it.
        self.nonce = None

    # Connecting

    def connect(self, origin):
        """The connect act: the start address the account's browser goes to."""
        self._check_provider()
        if not valid_origin(origin):
            raise ActRefusal("failed")
        try:
            begun = self.creds.begin_sign_in()
        except Exception as error:
            raise ActRefusal(_connect_code(error)) from None
        try:
            if begun.need not in self.needs:
                raise ActRefusal("failed")
            # Exactly the scopes the system asks this sign-in for: those of the
            # need left on at install.
            scopes = begun.scopes
            held = verifier()
            authorize = authorize_address(self.oauth2, scopes, begun.state, challenge(held))
            start = start_address(self.oauth2, origin, authorize)
        except BaseException:
            self._drop()
            raise
        self._sweep()
        if len(self.pending) >= MOST_PENDING:
            self._drop()
            raise ActRefusal("connect-busy")
        self.pending[begun.state] = (held, self.clock() + begun.expires_in)
        return start

    def finish(self, state, code=None, error=None, description=None):
        """The finish act: the provider's return, as the browser brought it.
        It saves the connection, or raises ActRefusal."""
        if (not isinstance(state, str) or _STATE.fullmatch(state) is None
                or (code is None) == (error is None)
                or (code is not None and (not isinstance(code, str) or _CODE.fullmatch(code) is None))):
            raise ActRefusal("failed")
        self._sweep()
        try:
            need = self.creds.take_sign_in(state)
        except Exception as caught:
            raise ActRefusal(_finish_code(caught)) from None
        held = self.pending.pop(state, None)
        if error is not None:
            # The sign-in is spent, whatever the provider said.
            provider, said = bounded(error, description)
            raise ActRefusal("declined", provider, said)
        if held is None:
            # The program started again since the sign-in began, and its
            # verifier is gone: the account connects again.
            raise ActRefusal("connect-ended")
        self._check_provider()
        asked = need in self.needs
        if not asked:
            raise ActRefusal("failed")
        form = _form(("grant_type", "authorization_code"), ("code", code), ("redirect_uri", self.oauth2["redirect"]),
                     ("code_verifier", held[0]))
        try:
            tokens = self._call(form, jti_of(code))
        except _Said as said:
            raise _refusal(said) from None
        who = identity_of(tokens.id_token)
        if who is None or not tokens.refresh:
            raise ActRefusal("not-connectable")
        subject, email, verified = who
        if not verified:
            raise ActRefusal("not-connectable")
        try:
            self.creds.save_sign_in(tokens.access, tokens.refresh, tokens.scopes, subject, email,
                                    expires_in=tokens.expires_in)
        except Exception as caught:
            raise ActRefusal(_finish_code(caught)) from None

    # Renewing

    def renew(self):
        """One renewal, under the renewal the SDK holds. It says what became
        of it: `renewed`, `skipped` where the system no longer holds the renewal's
        refresh token for this program, `stale` where a sign-in moved the
        connection meanwhile, or the outcome it reported with renewal_failed:
        `invalid_grant`, `invalid_dpop_proof`, `refused` or `unreachable`."""
        try:
            refresh = self.creds.refresh_token()
        except Exception as caught:
            if getattr(caught, "code", None) in ("not-due", "spent", "no-renewal"):
                return "skipped"
            raise
        try:
            tokens = self._call(_form(("grant_type", "refresh_token"), ("refresh_token", refresh)), None)
        except _Said as said:
            outcome = _outcome(said)
            self.creds.renewal_failed(outcome)
            return outcome
        try:
            self.creds.save_renewal(tokens.access, expires_in=tokens.expires_in, refresh_token=tokens.refresh,
                                    scopes=tokens.scopes)
        except Exception as caught:
            if getattr(caught, "code", None) == "stale":
                return "stale"
            raise
        return "renewed"

    # Disconnecting

    def disconnect(self):
        """The disconnect act: the revocation at Google, and what became of
        it told to the system. Where Google took it or said it was already gone,
        the connection is forgotten and this answers. Where Google refused or
        didn't answer, the system leaves the connection, and this raises
        ActRefusal."""
        refresh = self.creds.refresh_token()
        outcome, provider, description = self._revoke(refresh)
        self.creds.disconnected(outcome)
        if outcome == "refused":
            raise ActRefusal("provider-refused", provider, description)
        if outcome == "unreachable":
            raise ActRefusal("provider-unreachable", provider, description)

    # Underneath

    def _check_provider(self):
        """The provider as this program serves it: https addresses with no
        query or fragment, a client ID and an identity, a relay, a binding it
        knows, and no extra parameter the program sets itself."""
        p = self.oauth2
        try:
            addresses = [p["authorize"], p["token"], p["revoke"], p["redirect"], p["through"]["token"]]
            ok = (all(_https(one) for one in addresses) and p["clientId"] and p["identity"]
                  and p.get("binding", "none") in ("dpop", "none")
                  and all(one["name"] and one["name"] not in OWN for one in p.get("authorizeParameters", ())))
        except (KeyError, TypeError):
            ok = False
        if not ok:
            raise ActRefusal("failed")

    def _drop(self):
        try:
            self.creds.drop_sign_in()
        except Exception:
            # The sweep of the system's directory ends it.
            pass

    def _sweep(self):
        now = self.clock()
        for state in [one for one, (_, end) in self.pending.items() if now >= end]:
            del self.pending[state]

    def _call(self, form, jti):
        """One exchange or renewal through the relay: the tokens, or _Said.
        With a binding it carries a proof: the first with the last nonce, and
        once more with the nonce Google gives when it asks for one (RFC 9449,
        section 8)."""
        p = self.oauth2
        nonce = self.nonce
        for proofs in range(1, MOST_PROOFS + 1):
            headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
            if p.get("binding") == "dpop":
                headers["DPoP"] = self.creds.sign(nonce=nonce, jti=jti)
            answer = self._post(p["through"]["token"], headers, form)
            given = answer.headers.get("dpop-nonce")
            if given is not None and _NONCE.fullmatch(given):
                self.nonce = given
            else:
                given = None
            # Whose answer it is, the relay says in Account-Linking. Passed is the
            # provider's; refused is the relay's own, with nothing sent on;
            # failed is a provider it couldn't reach or whose answer it
            # couldn't pass on; none is not the relay's but its host's.
            said = answer.headers.get("account-linking")
            if said == "refused":
                raise _Said("relay")
            if said != "passed":
                raise _Said("unreachable")
            if answer.status == 200:
                tokens = read_tokens(answer.body)
                if tokens is None:
                    raise _Said("unreachable")
                return tokens
            held = provider_error(answer.body)
            if held is None:
                raise _Said("unreachable")
            if (held[0] == "use_dpop_nonce" and p.get("binding") == "dpop" and given is not None
                    and proofs < MOST_PROOFS):
                nonce = given
                continue
            raise _Said("provider", *held)
        raise _Said("unreachable")

    def _revoke(self, refresh):
        """The revocation, as (outcome, provider, description). Google takes
        one with 200, and says a token already gone is invalid_token."""
        try:
            answer = self._post(self.oauth2["revoke"], {"Content-Type": "application/x-www-form-urlencoded"},
                                _form(("token", refresh)))
        except _Said:
            return "unreachable", None, None
        if answer.status == 200:
            return "revoked", None, None
        held = provider_error(answer.body) or (None, None)
        if answer.status == 400 and held[0] == "invalid_token":
            return "gone", None, None
        if answer.status >= 500:
            return "unreachable", held[0], held[1]
        return "refused", held[0], held[1]

    def _post(self, url, headers, body):
        try:
            return self.net.post(url, headers=headers, body=body, timeout=CALL_SECONDS, limit=ANSWER_BYTES)
        except Exception:
            raise _Said("unreachable") from None


def _form(*fields):
    """Fields as a form body (application/x-www-form-urlencoded)."""
    return "&".join(quote_plus(name) + "=" + quote_plus(value) for name, value in fields).encode("ascii")


def _refusal(said):
    """An exchange's failure as the act's code. The relay refusing the call
    itself is the program's fault, not the provider's."""
    if said.kind == "provider":
        return ActRefusal("provider-refused", *bounded(said.provider, said.description))
    if said.kind == "relay":
        return ActRefusal("failed")
    return ActRefusal("provider-unreachable")


def _outcome(said):
    """A renewal's failure as the outcome the system records."""
    if said.kind == "provider":
        if said.provider in ("invalid_grant", "invalid_dpop_proof"):
            return said.provider
        return "refused"
    return "refused" if said.kind == "relay" else "unreachable"


def _connect_code(error):
    return "connect-busy" if getattr(error, "code", None) == "busy" else "failed"


def _finish_code(error):
    code = getattr(error, "code", None)
    if code == "busy":
        return "connect-busy"
    if code in ("no-sign-in", "no-act"):
        return "connect-ended"
    if code == "no-refresh-token":
        return "not-connectable"
    return "failed"


def _https(text):
    """An absolute https address with a host, and no user, query or fragment."""
    if not isinstance(text, str) or any(one in text for one in "#?"):
        return False
    try:
        u = urlsplit(text)
        return u.scheme == "https" and bool(u.hostname) and u.username is None and not u.query and not u.fragment
    except ValueError:
        return False


def _printable(value, longest):
    """1 to longest characters, none a control character or a space."""
    return (isinstance(value, str) and 0 < len(value) <= longest and value.isprintable()
            and not any(one.isspace() for one in value))


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")
