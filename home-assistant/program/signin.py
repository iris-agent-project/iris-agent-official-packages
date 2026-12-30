"""Signing in to a person's own Home Assistant, renewing it and ending it.

It's OAuth 2.0 with PKCE (RFC 7636) at three paths of the address the person's
administrator approved, which credentials.address() gives. Home Assistant
registers no app: it knows one by its web address, which credentials.client()
gives. It has no scopes and doesn't say who signed in, so neither is asked for
or reported.

Home Assistant also advertises sign-in addresses of its own, which can name
another host or port. Nothing here reads them. Nothing here logs a token, a
code or an address.
"""
import base64
import hashlib
import os
import re
import time
from urllib.parse import urlencode

from my_agent_sdk import ActFailure, Failure, credentials, http, log

AUTHORIZE, TOKEN, REVOKE = "/auth/authorize", "/auth/token", "/auth/revoke"

# Each sign-in's PKCE verifier under way, by its state, with when it ends. In
# memory alone: a sign-in that a restart cuts short ends with connect-ended.
VERIFIERS = {}
MOST_UNDER_WAY = 256
# How long one request of a sign-in may take, and the most of its answer read.
SECONDS, BYTES = 25, 65536
# An error's own code, in the form an act's failure takes one.
PROVIDER = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def form(path, fields):
    """One form to the approved address: the answer's status, and its JSON
    object, or an empty one where it holds none."""
    answer = http.post(credentials.address() + path, body=urlencode(fields), timeout=SECONDS, limit=BYTES,
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        said = answer.json()
    except (ValueError, RecursionError):
        said = None
    return answer.status, said if isinstance(said, dict) else {}


def provider_code(said):
    """Home Assistant's own error code, or None."""
    code = said.get("error")
    return code if isinstance(code, str) and PROVIDER.fullmatch(code) else None


def life(said):
    """An access token's life in seconds, or None where the answer gives none
    that the system takes."""
    given = said.get("expires_in")
    return given if type(given) is int and 1 <= given <= 86400 else None


def begin():
    """Begins a sign-in: the address the person's browser goes to."""
    try:
        begun = credentials.begin_sign_in()
    except Failure as refused:
        raise ActFailure("connect-busy" if refused.code == "busy" else "connect-ended") from None
    now = time.monotonic()
    for state in [state for state, (_, ends) in list(VERIFIERS.items()) if ends <= now]:
        VERIFIERS.pop(state, None)
    if len(VERIFIERS) >= MOST_UNDER_WAY:
        credentials.drop_sign_in()
        raise ActFailure("connect-busy")
    app, verifier = credentials.client(), b64(os.urandom(32))
    VERIFIERS[begun.state] = (verifier, now + begun.expires_in)
    return credentials.address() + AUTHORIZE + "?" + urlencode({
        "response_type": "code", "client_id": app.id, "redirect_uri": app.redirect, "state": begun.state,
        "code_challenge": b64(hashlib.sha256(verifier.encode("ascii")).digest()), "code_challenge_method": "S256"})


def finish(state, code, error):
    """Takes the sign-in the browser came back from, and saves its tokens."""
    if error is not None or not code:
        VERIFIERS.pop(state, None)
        raise ActFailure("declined", provider=error if error and PROVIDER.fullmatch(error) else None)
    held = VERIFIERS.pop(state, None)
    try:
        credentials.take_sign_in(state)
    except (Failure, ValueError):
        raise ActFailure("connect-ended") from None
    if held is None:
        raise ActFailure("connect-ended")
    app = credentials.client()
    try:
        status, said = form(TOKEN, {"grant_type": "authorization_code", "code": code, "client_id": app.id,
                                    "redirect_uri": app.redirect, "code_verifier": held[0]})
    except Failure:
        raise ActFailure("provider-unreachable") from None
    if status != 200:
        raise ActFailure("provider-refused", provider=provider_code(said))
    access, refresh = said.get("access_token"), said.get("refresh_token")
    if not isinstance(access, str) or not isinstance(refresh, str) or not access or not refresh:
        raise ActFailure("not-connectable")
    credentials.save_sign_in(access, refresh, expires_in=life(said))
    log.event("home.connected")


def renew():
    """Renews one connection's access token, and reports how it went."""
    try:
        refresh = credentials.refresh_token()
    except Failure as refused:
        if refused.code == "not-due":
            return
        raise
    try:
        status, said = form(TOKEN, {"grant_type": "refresh_token", "refresh_token": refresh,
                                    "client_id": credentials.client().id})
    except Failure:
        credentials.renewal_failed("unreachable")
        return
    access = said.get("access_token")
    if status != 200 or not isinstance(access, str) or not access:
        ended = status != 200 and said.get("error") == "invalid_grant"
        credentials.renewal_failed("invalid_grant" if ended else "unreachable" if status == 200 or status >= 500 else "refused")
        return
    try:
        # Home Assistant gives no new refresh token: the connection keeps its own.
        credentials.save_renewal(access, expires_in=life(said))
    except Failure as refused:
        if refused.code != "stale":
            raise
    log.event("home.renewed")


def end():
    """Ends the sign-in at Home Assistant, which ends its access tokens too."""
    refresh = credentials.refresh_token()
    try:
        status, said = form(REVOKE, {"token": refresh})
    except Failure:
        credentials.disconnected("unreachable")
        raise ActFailure("provider-unreachable") from None
    if status != 200:
        credentials.disconnected("refused")
        raise ActFailure("provider-refused", provider=provider_code(said))
    credentials.disconnected("revoked")
    log.event("home.disconnected")
