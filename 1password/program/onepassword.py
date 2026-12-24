"""1Password's own library, held for this program.

1Password publishes the library it builds each of its SDKs on. This package
carries it as a shared library for each processor, built by the project from
1Password's file (build/1password in the repository). The library does the
signing in and all the encryption. It opens no connection: it hands each
request to this module, which sends it through the SDK.

The library holds one state for the program, and works on one request at a
time. It stops where 1Password answers something it can't read. Its state
can't be trusted after that, so the next request starts it afresh.

A signed-in client is kept for the last key alone, filed under a digest of it
that means nothing outside this program. Signing in takes five requests, and
most of a second.
"""
import base64
import ctypes
import hashlib
import hmac
import json
import os
import platform
import time

from my_agent_sdk import Failure, StoreFailure, http

LIBRARIES = {"aarch64": "aarch64", "arm64": "aarch64", "x86_64": "x86_64"}

# The most bytes of one answer, which a vault of ten thousand items is well
# under. The library takes some ten times as much memory to read one, and a
# worker has 192 MB.
LARGEST = 12 * 1024 * 1024
# The most time one request to the program may take of the 50 seconds it has.
LONGEST = 45

# An answer of 1Password's that isn't a yes, as the code a request fails with.
REFUSALS = {401: "refused", 404: "not-found", 409: "changed", 429: "limited"}
# The library's own words where it finds an item changed since it was read. It
# gives no code for it.
STALE = "not up to date"

# The headers this module leaves to the SDK or has no use for.
LEFT_OUT = ("host", "connection", "content-length", "accept-encoding")

# What the library is told of the program that holds it. It knows its own
# three languages alone, and this is the one whose file it is.
CONFIG = {
    "programmingLanguage": "Go", "sdkVersion": "0050001", "integrationName": "My Agent", "integrationVersion": "v0.1.0",
    "requestLibraryName": "net/http", "requestLibraryVersion": "go1.24", "os": "linux", "osVersion": "0.0.0",
}

_HTTP = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_uint64)
_RANDOM = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
_CLOCK = ctypes.CFUNCTYPE(ctypes.c_uint64)
_CALLS = ("init_client", "invoke", "release_client")


class Said(Exception):
    """The library answered with an error of its own. Its words may name an
    item, so they go nowhere."""

    def __init__(self, stale):
        super().__init__("the library's own error")
        self.stale = stale


class Stopped(Exception):
    """The library stopped part way."""


def where():
    """The library for this machine."""
    machine = LIBRARIES.get(platform.machine())
    if machine is None:
        raise StoreFailure("failed")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "libonepassword-" + machine + ".so")


class Library:
    """The library, with the requests it asks for sent through the SDK."""

    def __init__(self, path):
        held = ctypes.CDLL(path)
        held.op_start.argtypes = [_HTTP, _RANDOM, _CLOCK]
        held.op_answer.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_uint64]
        held.op_answer.restype = None
        held.op_call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_uint32)]
        held.op_out.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint64)]
        held.op_out.restype = ctypes.c_void_p
        held.op_clear.argtypes = held.op_stop.argtypes = []
        held.op_clear.restype = held.op_stop.restype = None
        self.held = held
        self.running = False
        # Kept for as long as the library may call them.
        self.asked = _HTTP(self._ask), _RANDOM(self._random), _CLOCK(lambda: int(time.time() * 1000))
        self.begin(0)

    def begin(self, until):
        """A new request to the program: nothing has failed yet."""
        self.until, self.failure, self.status = until, None, None

    def _random(self, at, length):
        ctypes.memmove(at, os.urandom(length), length)

    def _ask(self, request, length, body, size):
        """One request of the library's. An exception can't cross the library,
        so a failure is kept, and nothing more is sent after it."""
        status, headers, answer = 599, {}, b""
        if self.failure is None:
            try:
                wanted = json.loads(ctypes.string_at(request, length))
                left = self.until - time.monotonic()
                if left <= 0:
                    raise StoreFailure("unreachable")
                said = http.request(
                    wanted["method"], wanted["url"], timeout=left, limit=LARGEST,
                    headers={name: value for name, value in wanted["headers"].items() if name.lower() not in LEFT_OUT},
                    body=ctypes.string_at(body, size) if size else None)
                status, headers, answer = said.status, dict(said.headers), said.body
                self.status = status
            except Failure as failure:
                # Only an answer past LARGEST is too large.
                self.failure = StoreFailure("too-large") if failure.code == "too-large" else failure
            except Exception as failure:
                self.failure = failure
        headers = json.dumps(headers).encode("utf-8")
        self.held.op_answer(status, headers, len(headers), answer, len(answer))

    def call(self, name, value):
        """What one of the library's functions answers."""
        if not self.running:
            if self.held.op_start(*self.asked):
                raise Stopped()
            self.running = True
        sent, code = json.dumps(value).encode("utf-8"), ctypes.c_uint32()
        stopped = self.held.op_call(_CALLS.index(name), sent, len(sent), ctypes.byref(code))
        try:
            if self.failure is not None:
                raise self.failure
            if stopped:
                raise Stopped()
            wrong = self._out(1)
            if wrong or code.value:
                raise Said(STALE in wrong.decode("utf-8", "replace"))
            out = self._out(0)
            return json.loads(out) if out else None
        finally:
            self.held.op_clear()
            if stopped or self.failure is not None:
                self.stop()

    def _out(self, which):
        size = ctypes.c_uint64()
        at = self.held.op_out(which, ctypes.byref(size))
        return ctypes.string_at(at, size.value) if at else b""

    def stop(self):
        """Ends the library's state, with everything it held."""
        if self.running:
            self.running = False
            self.held.op_stop()


class Account:
    """The account a key opens, for one request to the program."""

    _library = None
    _secret = os.urandom(32)
    # The digest of the last key, and the client it opened.
    _kept = None

    def __init__(self, token):
        if Account._library is None:
            Account._library = Library(where())
        self.library = Account._library
        self.library.begin(time.monotonic() + LONGEST)
        self.token = token
        self.digest = hmac.new(Account._secret, token.encode("utf-8"), hashlib.sha256).digest()

    def _open(self):
        """The client for this key, and whether it was kept from before."""
        if self.library.running and Account._kept is not None:
            digest, client = Account._kept
            if hmac.compare_digest(digest, self.digest):
                return client, True
        # One key's client is held at a time, and ends with all it held.
        self.close()
        try:
            client = self.library.call("init_client", dict(
                CONFIG, serviceAccountToken=self.token,
                architecture="arm64" if platform.machine() in ("aarch64", "arm64") else "amd64"))
        except Said:
            # Before any answer, the key itself is off its form.
            status = self.library.status
            if status is None or 400 <= status < 500 and status != 429:
                raise StoreFailure("refused") from None
            raise StoreFailure(self._code()) from None
        except Stopped:
            raise StoreFailure(self._code("unreachable")) from None
        Account._kept = self.digest, client
        return client, False

    def close(self):
        Account._kept = None
        self.library.stop()

    def _code(self, otherwise="failed"):
        """The failure the last answer of 1Password's says."""
        status = self.library.status
        if status is not None and status >= 500:
            return "unreachable"
        return REFUSALS.get(status, otherwise)

    def ask(self, name, writes=False, **parameters):
        """One of the library's requests, and its answer."""
        while True:
            client, kept = self._open()
            self.library.status = None
            try:
                return self.library.call("invoke", {"invocation": {
                    "clientId": client, "parameters": {"name": name, "parameters": parameters}}})
            except Said as said:
                if self.library.status == 401 and kept:
                    # The session kept from before has ended. Nothing was
                    # done under it, so signing in again is safe.
                    self.close()
                    continue
                if said.stale:
                    code = "changed"
                elif self.library.status == 403:
                    code = "read-only" if writes else "refused"
                else:
                    code = self._code()
                raise StoreFailure(code) from None
            except Stopped:
                raise StoreFailure(self._code("unreachable")) from None


def address(token):
    """The address of the account a key is for, or None for no such key. The
    key says it itself, as base64url JSON after ops_."""
    if not token.startswith("ops_"):
        return None
    try:
        held = json.loads(base64.urlsafe_b64decode(token[4:] + "=" * (-len(token[4:]) % 4)))
        found = held["signInAddress"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return found if isinstance(found, str) else None
