"""A stand-in for 1Password's service, for the conformance run and the tests.

It plays the service's side of what 1Password's own library asks: the sign-in
of a service account, its keysets, the vaults it reaches, their items, and a
write of one. The library encrypts and checks everything itself, so what this
says has to be encrypted as the service's is. Every key, name and value here
is made up, and nothing here is 1Password's: the shapes were learned from what
the library asks for.

    POST   /api/v3/auth/start               a sign-in begins
    POST   /api/v2/auth                     the two sides' halves of a key
    POST   /api/v2/auth/confirm-key         each shows it has the key
    POST   /api/v2/auth/complete            the session is open
    GET    /api/v2/account/keysets          the account's own keys
    GET    /api/v1/vaults                   the vaults it reaches
    GET    /api/v3/vault/{vault}            one vault
    GET    /api/v1/vault/{vault}/items/overviews
    GET    /api/v1/vault/{vault}/item/{item}
    PATCH  /api/v3/vault/{vault}/{version}/items

After the sign-in, each body is encrypted with the session's key.

It holds its items in memory for the run. TOKEN is the token it takes and
REFUSED_TOKEN one it refuses. Beside answer it says what it holds, contents,
and changes an item as its owner would, touch.
"""
import base64
import hashlib
import hmac
import json
import os

HOST = "my.1password.com"


# --- AES-GCM and RSA, which Python's own library doesn't have. Slow, and for
# --- made-up values alone.

def _tables():
    box, power = [0] * 256, 1
    inverse = 1
    while True:
        power ^= (power << 1) ^ (0x11B if power & 0x80 else 0)
        power &= 0xFF
        for shift in (1, 2, 4):
            inverse ^= inverse << shift
        inverse &= 0xFF
        if inverse & 0x80:
            inverse ^= 0x09
        turned = inverse
        for shift in (1, 2, 3, 4):
            turned ^= ((inverse << shift) | (inverse >> (8 - shift))) & 0xFF
        box[power] = turned ^ 0x63
        if power == 1:
            break
    box[0] = 0x63
    return box


_BOX = _tables()
_TWICE = [((n << 1) ^ (0x1B if n & 0x80 else 0)) & 0xFF for n in range(256)]


def _rounds(key):
    words = [list(key[at:at + 4]) for at in range(0, 32, 4)]
    round = 1
    for at in range(8, 60):
        word = words[-1]
        if at % 8 == 0:
            word = [_BOX[one] for one in word[1:] + word[:1]]
            word[0] ^= round
            round <<= 1
        elif at % 8 == 4:
            word = [_BOX[one] for one in word]
        words.append([a ^ b for a, b in zip(words[at - 8], word)])
    return [sum(words[at:at + 4], []) for at in range(0, 60, 4)]


def _block(rounds, block):
    state = [a ^ b for a, b in zip(block, rounds[0])]
    for number in range(1, 15):
        state = [_BOX[state[(at + 4 * (at % 4)) % 16]] for at in range(16)]
        if number < 14:
            mixed = []
            for at in range(0, 16, 4):
                a, b, c, d = state[at:at + 4]
                every = a ^ b ^ c ^ d
                mixed += [a ^ every ^ _TWICE[a ^ b], b ^ every ^ _TWICE[b ^ c],
                          c ^ every ^ _TWICE[c ^ d], d ^ every ^ _TWICE[d ^ a]]
            state = mixed
        state = [a ^ b for a, b in zip(state, rounds[number])]
    return bytes(state)


def _hash(key, data):
    """GHASH of data, with no additional data."""
    key, held = int.from_bytes(key, "big"), 0
    padded = data + b"\0" * (-len(data) % 16) + (len(data) * 8).to_bytes(16, "big")
    for at in range(0, len(padded), 16):
        held ^= int.from_bytes(padded[at:at + 16], "big")
        product, turned = 0, key
        for bit in range(127, -1, -1):
            if held >> bit & 1:
                product ^= turned
            turned = (turned >> 1) ^ (0xE1 << 120 if turned & 1 else 0)
        held = product
    return held.to_bytes(16, "big")


def _counted(rounds, iv, data):
    out = bytearray()
    for at in range(0, len(data), 16):
        stream = _block(rounds, iv + (at // 16 + 2).to_bytes(4, "big"))
        out += bytes(a ^ b for a, b in zip(data[at:at + 16], stream))
    return bytes(out)


def _tag(rounds, iv, sealed):
    over = _hash(_block(rounds, bytes(16)), sealed)
    return bytes(a ^ b for a, b in zip(over, _block(rounds, iv + b"\0\0\0\1")))


def seal(key, iv, data):
    rounds = _rounds(key)
    sealed = _counted(rounds, iv, data)
    return sealed + _tag(rounds, iv, sealed)


def unseal(key, iv, sealed):
    rounds, tag, sealed = _rounds(key), sealed[-16:], sealed[:-16]
    if not hmac.compare_digest(tag, _tag(rounds, iv, sealed)):
        raise ValueError("not sealed with this key")
    return _counted(rounds, iv, sealed)


def _mask(seed, length):
    out = b"".join(hashlib.sha1(seed + n.to_bytes(4, "big")).digest() for n in range(length // 20 + 1))
    return out[:length]


def wrap(data):
    """data encrypted to the account's public key: RSA-OAEP, with SHA-1."""
    size = 256
    block = hashlib.sha1(b"").digest() + b"\0" * (size - len(data) - 42) + b"\1" + data
    seed = os.urandom(20)
    block = bytes(a ^ b for a, b in zip(block, _mask(seed, len(block))))
    seed = bytes(a ^ b for a, b in zip(seed, _mask(block, 20)))
    return pow(int.from_bytes(b"\0" + seed + block, "big"), _E, _P * _Q).to_bytes(size, "big")


# --- The account, all of it made up.

_P = int("ddec229a20125168195c81f302d3d6607e00709c1542094da0a24be60ea6138a5f250d05920d2ef08208236e4d6ef4caa9da9ead"
         "45969c9cd7119a36bad860dd19170a1a723a45877b9698cc9fe2b54705e15ef1b1b3064574ec0a3ebabcffc529f3c6e08b62ed22"
         "ff85ce3d0ba18d77880173e9158207b7ccf3d317baabd1eb", 16)
_Q = int("d44f4f975bad30c45495431a0890f29b23b107098760e83fdad32a1ded31811001fa40d187f4a2b5521a57dabf205a49071e0612"
         "b377d6b965a982ebf7266c44dccc33cde05985d99f5b5e7ecfeb3e8f2c0ec249af1452f3775e3e90fbebb6c8cb6bb2315e0fd9bf"
         "f7b70666f69f166d51554b6c99dbc4d62bd47dbead8130a5", 16)
_E = 65537


def b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _made(name, length=32):
    """The same made-up bytes on every run."""
    return hashlib.shake_256(b"made up: " + name.encode("ascii")).digest(length)


def _id(name):
    return base64.b32encode(_made(name, 16)).decode("ascii").lower().rstrip("=")


def _number(value):
    return b64(value.to_bytes((value.bit_length() + 7) // 8, "big"))


ACCOUNT, USER, KEYSET, DEVICE = _id("account"), _id("user"), _id("keyset"), _id("device")
_PRIVATE = pow(_E, -1, (_P - 1) * (_Q - 1))
_PUBLIC_KEY = {"kid": KEYSET, "kty": "RSA", "alg": "RSA-OAEP", "e": _number(_E), "n": _number(_P * _Q),
               "key_ops": ["encrypt"], "ext": True}
_PRIVATE_KEY = dict(_PUBLIC_KEY, d=_number(_PRIVATE), p=_number(_P), q=_number(_Q), dp=_number(_PRIVATE % (_P - 1)),
                    dq=_number(_PRIVATE % (_Q - 1)), qi=_number(pow(_Q, -1, _P)), key_ops=["decrypt"])

_AUTH = {"method": "SRPg-4096", "alg": "PBES2g-HS256", "iterations": 650000, "salt": b64(_made("salt", 16))}
_CONTENT = "b5+jwk+json"


def _symmetric(kid, key):
    return {"kid": kid, "kty": "oct", "alg": "A256GCM", "k": b64(key), "key_ops": ["encrypt", "decrypt"], "ext": True}


def _token(name):
    held = {
        "signInAddress": "https://" + HOST, "userAuth": _AUTH, "email": name + "@example.com",
        "srpX": _made(name + " x").hex(), "muk": _symmetric("mp", _made("muk")),
        "secretKey": "A3-MADEVP-TRYRVN23456789ABCDEFGHJKLM", "deviceUuid": DEVICE,
        "throttleSecret": {"seed": _made("throttle").hex(), "uuid": _id("throttle")},
    }
    return "ops_" + b64(json.dumps(held, separators=(",", ":")).encode("ascii"))


# The names the conformance run reads: a token is a key of a form of its own.
KEY = TOKEN = _token("madeup")
REFUSED_KEY = REFUSED_TOKEN = _token("refused")


def contents():
    """Every item whole, by the id the program gives its entry, with the
    password or key under value and the other fields beside it."""
    held = {}
    for id, item in ITEMS.items():
        details, overview = json.loads(json.dumps(item["details"])), item["overview"]
        fields = details["fields"] + [field for section in details.get("sections", ()) for field in section["fields"]]
        said = {field.get("name", field.get("n")): field.get("value", field.get("v")) for field in fields}
        one = {"name": overview["title"], "kind": "login" if item["template"] == "001" else "key",
               "place": item["vault"], "value": said.pop("password", None) or said.pop("credential", ""),
               "note": details.get("notesPlain", ""), "tags": list(overview.get("tags", [])), "more": said,
               "sites": [site["u"] for site in overview.get("URLs", [])], "changed": item["changed"],
               "version": str(item["version"])}
        if said.get("username"):
            one["username"] = said.pop("username")
        held[item["vault"] + "." + id] = one
    return held


def touch(entry):
    """Changes an item, as its owner would in 1Password."""
    item = ITEMS[entry.partition(".")[2]]
    item["details"]["notesPlain"] = item["details"].get("notesPlain", "") + " Changed by its owner."
    item["version"] += 1
    item["changed"] = "2026-06-01T00:00:00Z"
    VAULTS[item["vault"]]["version"] += 1


def envelope(kid, key, value):
    data = value if isinstance(value, bytes) else json.dumps(value, separators=(",", ":")).encode("utf-8")
    iv = os.urandom(12)
    return {"kid": kid, "enc": "A256GCM", "cty": _CONTENT, "iv": b64(iv), "data": b64(seal(key, iv, data))}


_KEYS = _made("keyset key")

# What a key may do in a vault: 32 reads its items, and 64 writes them.
READS, WRITES = 32, 0x3FFFFFF0
VAULTS = {
    _id("vault " + name): {"name": name, "version": 7, "key": _made("vault key " + name), "acl": WRITES}
    for name in ("Agents", "Team")
}
_AGENTS, _TEAM = VAULTS


def _login(title, vault, username, password, urls, more=None, sections=(), note=""):
    details = {
        "fields": [{"designation": "username", "name": "username", "type": "T", "value": username},
                   {"designation": "password", "name": "password", "type": "P", "value": password}],
        "notesPlain": note, "sections": list(sections),
    }
    overview = {"title": title, "ainfo": username, "url": urls[0], "URLs": [{"l": "website", "u": url} for url in urls],
                "tags": ["made-up"], "ps": 80}
    return {"template": "001", "vault": vault, "version": 1, "changed": "2026-05-01T09:30:00Z", "overview": overview,
            "details": dict(details, **(more or {}))}


def _key(title, vault, value):
    return {"template": "112", "vault": vault, "version": 1, "changed": "2026-01-20T11:00:00Z",
            "overview": {"title": title, "ainfo": "", "tags": []},
            "details": {"notesPlain": "", "fields": [], "sections": [{"name": "", "title": "", "fields": [
                {"k": "string", "n": "username", "t": "username", "v": ""},
                {"k": "concealed", "n": "credential", "t": "credential", "v": value}]}]}}


ITEMS = {
    _id("login mail"): _login(
        "Example mail", _AGENTS, "ada@example.org", "correct-horse-battery-staple",
        ["https://mail.example.org", "https://webmail.example.org"], note="Recovery words are in the blue notebook.",
        sections=[{"name": "extra", "title": "Extra", "fields": [
            {"k": "concealed", "n": "TOTP_made", "t": "one-time password",
             "v": "otpauth://totp/Example:ada?secret=JBSWY3DPEHPK3PXP&issuer=Example"},
            {"k": "string", "n": "answer", "t": "Security answer", "v": "a-long-made-up-answer"}]}]),
    _id("login shop"): _login("Example shop", _AGENTS, "ada", "shop-password-made-up", ["https://shop.example.com"]),
    _id("key deploy"): _key("Example deploy key", _TEAM, "sk-example-0123456789"),
}


# --- The sign-in: SRP over the 4096-bit group of RFC 5054, as the service has it.

def _wide(number):
    return number.to_bytes(512, "big")


def _sha(*parts):
    return hashlib.sha256(b"".join(parts)).digest()


def _group():
    """2^4096 - 2^4032 - 1 + 2^64 * ([2^3966 pi] + 240904), the group's own
    definition (RFC 3526)."""
    one = 1 << 4030

    def arctangent(of):
        term = total = one // of
        divisor, sign = 3, -1
        while term:
            term //= of * of
            total += sign * (term // divisor)
            divisor, sign = divisor + 2, -sign
        return total
    pi = 4 * (4 * arctangent(5) - arctangent(239)) >> 64
    return 2 ** 4096 - 2 ** 4032 - 1 + 2 ** 64 * (pi + 240904)


_N, _G = _group(), 5
_K = int.from_bytes(_sha(_wide(_N), _wide(_G)), "big")
_VERIFIER = pow(_G, int.from_bytes(_made("madeup x"), "big"), _N)



_SESSIONS = {}


def _hex(number):
    return b"%x" % number


def _began(headers, sent):
    if sent.get("email") != "madeup@example.com":
        return said(401, {"errorCode": 102, "errorMessage": "Authentication failed", "reason": "auth"})
    id = base64.b32encode(os.urandom(16)).decode("ascii").rstrip("=")
    _SESSIONS[id] = {}
    return said(200, {"status": "ok", "sessionID": id, "accountKeyFormat": "A3", "accountKeyUuid": "MADEVP",
                      "userAuth": _AUTH}, {"x-agilebits-session-id": id})


def _halves(id, session, sent):
    theirs, secret = int(sent["userA"], 16), int.from_bytes(os.urandom(32), "big")
    ours = (_K * _VERIFIER + pow(_G, secret, _N)) % _N
    both = int.from_bytes(_sha(_wide(theirs), _wide(ours)), "big")
    shared = pow(theirs * pow(_VERIFIER, both, _N), secret, _N)
    session.update(theirs=theirs, ours=ours, key=_sha(_hex(shared)))
    return said(200, {"userB": _wide(ours).hex(), "sessionID": id})


def _bytes(number):
    return number.to_bytes((number.bit_length() + 7) // 8, "big")


def _confirmed(session, sent):
    """Each side shows it has the key: the library's proof, and the
    service's over it."""
    who = _sha(b"MADEVP"), _sha(b"madeup@example.com")
    group = bytes(a ^ b for a, b in zip(_sha(_bytes(_N)), _sha(_bytes(_G))))
    proof = _sha(group, _sha(b64(_sha(*who)).encode("ascii")), unb64(_AUTH["salt"]), _bytes(session["theirs"]),
                 _bytes(session["ours"]), session["key"])
    if sent.get("clientVerifyHash") != b64(proof):
        return said(401, {"errorCode": 102, "errorMessage": "Authentication failed", "reason": "auth"})
    session["open"] = True
    return said(200, {"serverVerifyHash": b64(_sha(_bytes(session["theirs"]), proof, session["key"]))})


def answer(method, path, headers, body):
    """The stand-in's answer to one request: a status, headers and a body."""
    route = path.partition("?")[0]
    sent = json.loads(body.decode("utf-8")) if body else None
    if (method, route) == ("POST", "/api/v3/auth/start"):
        return _began(headers, sent)
    id = headers.get("x-agilebits-session-id")
    session = _SESSIONS.get(id)
    if session is None:
        return said(401, {"errorCode": 401, "errorMessage": "no session", "reason": "session"})
    if (method, route) == ("POST", "/api/v2/auth"):
        return _halves(id, session, sent)
    if (method, route) == ("POST", "/api/v2/auth/confirm-key"):
        return _confirmed(session, sent)
    if not session.get("open"):
        return said(401, {"errorCode": 401, "errorMessage": "no session", "reason": "session"})
    if sent is not None:
        sent = json.loads(unseal(session["key"], unb64(sent["iv"]), unb64(sent["data"])))
    status, value = _served(method, route, sent)
    if value is None:
        return said(status, {"errorCode": status, "errorMessage": "", "reason": ""})
    return said(status, envelope(id, session["key"], value))


def _served(method, route, sent):
    """One request of an open session, and its answer before it's encrypted."""
    parts = route.split("/")[2:]
    if (method, parts) == ("POST", ["v2", "auth", "complete"]):
        return 200, {"userUuid": USER, "accountUuid": ACCOUNT}
    if (method, parts) == ("GET", ["v2", "account", "keysets"]):
        return 200, {"version": 1, "keysets": [{
            "uuid": KEYSET, "sn": 1, "encryptedBy": "mp",
            "encSymKey": envelope("mp", _made("muk"), _symmetric(KEYSET, _KEYS)),
            "encPriKey": envelope(KEYSET, _KEYS, _PRIVATE_KEY), "pubKey": _PUBLIC_KEY}]}
    if (method, parts) == ("GET", ["v1", "vaults"]):
        return 200, [_vault(id) for id in VAULTS]
    if method == "GET" and parts[:2] == ["v3", "vault"] and len(parts) == 3:
        return (200, _vault(parts[2])) if parts[2] in VAULTS else (404, None)
    if method == "PATCH" and parts[:2] == ["v3", "vault"] and len(parts) == 5 and parts[2] in VAULTS:
        return _written(parts[2], sent)
    if parts[:2] != ["v1", "vault"] or len(parts) < 4 or parts[2] not in VAULTS:
        return 404, None
    vault, rest = parts[2], parts[3:]
    if method == "GET" and rest == ["items", "overviews"]:
        return 200, {"contentVersion": VAULTS[vault]["version"], "batchComplete": True, "deletedItemUuids": [],
                     "items": [_item(id, False) for id, item in ITEMS.items() if item["vault"] == vault]}
    if method == "GET" and rest[0] == "item" and len(rest) == 2:
        if rest[1] not in ITEMS or ITEMS[rest[1]]["vault"] != vault:
            return 404, None
        return 200, {"contentVersion": VAULTS[vault]["version"], "item": _item(rest[1], True)}
    return 404, None


def _written(vault, sent):
    """Items written whole, each only over the version it was read at."""
    held = VAULTS[vault]
    if not held["acl"] & 64:
        return 403, None
    if any(one["itemVersion"] != (ITEMS[one["uuid"]]["version"] if one["uuid"] in ITEMS else 0) for one in sent):
        return 409, None
    written = {}
    for one in sent:
        overview, details = (json.loads(unseal(held["key"], unb64(one[part]["iv"]), unb64(one[part]["data"])))
                             for part in ("encOverview", "encDetails"))
        ITEMS[one["uuid"]] = {"template": one["templateUuid"], "vault": vault, "version": one["itemVersion"] + 1,
                              "changed": one["updatedAt"], "overview": overview, "details": details}
        written[one["uuid"]] = one["itemVersion"] + 1
    held["version"] += 1
    return 200, {"contentVersion": held["version"], "updatedItems": written, "failedItems": {}}


def _vault(id):
    held = VAULTS[id]
    access = {"vaultUuid": id, "accessorType": "user", "accessorUuid": USER, "acl": held["acl"], "leaseTimeout": 0,
              "accessVersion": 1, "vaultKeySN": 1, "encryptedBy": KEYSET,
              "encVaultKey": {"kid": KEYSET, "enc": "RSA-OAEP", "cty": _CONTENT,
                              "data": b64(wrap(json.dumps(_symmetric(id, held["key"]), separators=(",", ":")).encode("ascii")))}}
    return {"uuid": id, "type": "U", "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:00Z",
            "attrVersion": 1, "contentVersion": held["version"], "activeItemCount": 2,
            "encAttrs": envelope(id, held["key"], {"name": held["name"], "desc": "", "avatar": "", "type": "U"}),
            "clientAccess": held["acl"], "combinedAccess": access}


def _item(id, whole):
    item = ITEMS[id]
    key = VAULTS[item["vault"]]["key"]
    held = {"uuid": id, "templateUuid": item["template"], "trashed": "N", "faveIndex": 0, "changerUuid": USER,
            "createdAt": "2026-01-01T00:00:00Z", "updatedAt": item["changed"], "itemVersion": item["version"],
            "encryptedBy": item["vault"], "encOverview": envelope(item["vault"], key, item["overview"])}
    if whole:
        held["encDetails"] = envelope(item["vault"], key, item["details"])
    return held


def end_sessions():
    """Every session ends, as one does after a while."""
    _SESSIONS.clear()


def said(status, value, headers=None):
    return status, dict({"content-type": "application/json"}, **(headers or {})), json.dumps(value).encode("utf-8")
