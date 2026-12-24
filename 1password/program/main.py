"""The 1Password package's program: the system's six requests of a credential
store, for the vaults a person's service account opens.

The key is a service account's token. It never leaves this program: 1Password's
own library signs in with what the token holds (onepassword.py). The system
alone asks, one request at a time for one person's connection, and nothing
here logs or raises a value, a name or a key.

An item is used in one of two ways:

    login   a Login, and a Password that has a website
    key     an API Credential, and a Password that has none

Every other kind of item is left out.
"""
import re
import threading

from my_agent_sdk import StoreFailure, credentials, serve, store

import onepassword

# The accounts' addresses the package reaches (manifest.json, reaches).
ADDRESSES = ("my.1password.com", "my.1password.ca", "my.1password.eu")

# 1Password's ids, and an entry's: its vault's and its own, as an item is
# asked for by both.
_ID = r"[a-z0-9]{26}"
_ENTRY = "(" + _ID + r")\.(" + _ID + ")"

_MOST_ENTRIES = 10000

_one_at_a_time = threading.Lock()


def account():
    """The account the request's key opens."""
    token = credentials.get().value
    held = onepassword.address(token)
    if held is None:
        raise StoreFailure("refused")
    if re.sub(r"^https://|/$", "", held) not in ADDRESSES:
        # An account at an address of its own, which the package can't reach.
        raise StoreFailure("failed")
    return onepassword.Account(token)


def shown(text):
    """A name as the system takes it: printable, and shortened."""
    text = "".join(one for one in str(text) if one.isprintable())[:254].strip()
    return text or "Unnamed"


def fits(text, longest):
    return isinstance(text, str) and 1 <= len(text) <= longest and text.isprintable()


def kind(item):
    """How an item is used, or None for one that isn't."""
    category = item.get("category")
    if category == "Login" or category == "Password" and item.get("websites"):
        return "login"
    return "key" if category in ("ApiCredentials", "Password") else None


def opened(held):
    """The vaults the key opens. 1Password doesn't say whether it may save in
    one."""
    return [{"id": vault["id"], "name": shown(vault["title"]), "saves": None}
            for vault in held.ask("VaultsList", params=None)]


def field(item, id):
    """One of an item's own fields, by 1Password's id for it."""
    return next((one for one in item["fields"] if one["id"] == id), None)


def secret(item):
    """The field that holds an item's password or key."""
    return field(item, "credential" if item["category"] == "ApiCredentials" else "password")


def whole(held, entry):
    """An entry's item, with its values."""
    found = re.fullmatch(_ENTRY, entry)
    if found is None:
        raise StoreFailure("not-found")
    item = held.ask("ItemsGet", vault_id=found[1], item_id=found[2])
    if kind(item) is None or secret(item) is None:
        raise StoreFailure("not-found")
    return item


@store("prove")
def prove():
    with _one_at_a_time:
        return opened(account())


@store("list")
def entries():
    with _one_at_a_time:
        held = account()
        places, found = opened(held), []
        for place in places:
            for item in held.ask("ItemsList", vault_id=place["id"], filters=[]):
                used = kind(item)
                if used is None or item.get("state") != "active":
                    continue
                entry = {"id": place["id"] + "." + item["id"], "kind": used, "name": shown(item["title"]),
                         "place": place["id"], "changed": item["updatedAt"]}
                if used == "login":
                    entry["sites"] = [site["url"] for site in item["websites"] if fits(site["url"], 2048)][:32]
                found.append(entry)
                if len(found) > _MOST_ENTRIES:
                    raise StoreFailure("too-large")
    return {"places": places, "entries": found}


@store("read")
def read(entry):
    with _one_at_a_time:
        item = whole(account(), entry)
    said = {"value": secret(item)["value"], "version": str(item["version"])}
    name = field(item, "username")
    if name is not None and fits(name["value"], 254):
        said["username"] = name["value"]
    return said


@store("code")
def code(entry):
    """The login's one-time code now, as 1Password's library works it out."""
    with _one_at_a_time:
        item = whole(account(), entry)
    for one in item["fields"]:
        if one["fieldType"] == "Totp":
            now = ((one.get("details") or {}).get("content") or {}).get("code")
            if now:
                return now
    raise StoreFailure("not-found")


@store("save")
def save(place, kind, name, value, site=None, username=None):
    fields = [{"id": "password" if kind == "login" else "credential", "title": "password" if kind == "login" else "credential",
               "fieldType": "Concealed", "value": value}]
    item = {"category": "Login" if kind == "login" else "ApiCredentials", "vaultId": place, "title": name, "fields": fields}
    if username is not None:
        fields.insert(0, {"id": "username", "title": "username", "fieldType": "Text", "value": username})
    if site is not None:
        item["websites"] = [{"url": site, "label": "website", "autofillBehavior": "AnywhereOnWebsite"}]
    if re.fullmatch(_ID, place) is None:
        raise StoreFailure("not-found")
    with _one_at_a_time:
        # Sent once: an answer that never arrives says unreachable, and the
        # person finds the item in the next list.
        made = account().ask("ItemsCreate", writes=True, params=item)
    return {"entry": place + "." + made["id"], "version": str(made["version"])}


@store("update")
def update(entry, version, value):
    with _one_at_a_time:
        held = account()
        item = whole(held, entry)
        if str(item["version"]) != version:
            raise StoreFailure("changed")
        if item["files"] or item["document"]:
            # The library writes an item back without part of what it holds of
            # a file, so an item with one is changed in 1Password alone.
            raise StoreFailure("failed")
        # The whole item goes back, with the password alone changed. The
        # library refuses an item with a field it can't write back, and
        # 1Password one that has changed since it was read.
        secret(item)["value"] = value
        return str(held.ask("ItemsPut", writes=True, item=item)["version"])


serve()
