"""Retired names stay retired, and private details are counted.

The rebrand's guard (openspec/changes/prepare-the-rebrand: tasks 1.1, 1.2,
2.2, 2.3 and 4.1; specs retired-names and open-repositories; decisions
rename-map-is-data, system-in-code, guard-one-source and
private-details-check).

Where this lives. The guard's one source is the organization's `.github`
repository, in its folder retired-names/ (decision guard-one-source). Each
repository runs it there, as the composite action in this folder at a pinned
commit, or from a synced copy: core keeps one for its offline checks, and a
public repository keeps one while `.github` is private, since a public
repository can't use a private repository's action. `sync` writes a copy
with a FROM line naming the `.github` commit. Nothing here reads outside this
folder except the repository it is given. A repository's paths are data in
the map, under its name, never code.

The rename map (map.json). Each entry retires an old name in some layers:
screens, developer, internal or all. Its forms are the written forms matched,
listed or generated from the old name (`generated_forms`). A planned entry
is counted and never fails; a done entry fails wherever a form of its old
name appears in a live path of a layer it names:

- internal (and all) reads every live path, since code and records sit
  beside the other layers' words; developer reads the repository's developer
  paths. A file's own path is read as well as its text.
- screens is held by each client's copy checker, which reads only what a
  screen shows (server/internal/webserve/copycheck in core). Here a screens
  entry is counted in the repository's screen paths and never fails.
- History keeps its words: the history paths, third parties' files and the
  guard's own files are never read for retired names. An exception is a path
  or an exact phrase in the map, never a marker in a file.

A form matches where its ends meet a word's ends, a camel join included:
`iris` in `irisDir`, `load_iris` and `iris-package`, and `Iris` in
`AskedByIris`, but not `iris` in `osiris` or `Irish`. A form that ends in a
letter also matches its plural, in its own case (`s`, `es`; `S`, `ES`). The
Go copy checker implements the same rule; forms-cases.json holds the cases
both pass.

The private-details check (private-details.json) counts the general
patterns in every file, history included, and fails only when the
repository's own call turns it on (`--enforce-private-details`). It reports
counts, paths and lines, never the matched text.

The map-and-glossary check (`--glossary`, core only): each row of the
glossary's decided renames table is one or more entries' `row`, with the
same layers, its current words holding each entry's old name and its decided
words each entry's new one. One rule, two readers.

Python 3.9+ and Git. No network, and nothing is written but by `sync`.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from fnmatch import fnmatchcase
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
MAP = HERE / "map.json"
PRIVATE = HERE / "private-details.json"
FROM = HERE / "FROM"

LAYERS = ("screens", "developer", "internal")
STATES = ("planned", "done")
LOWER = frozenset("abcdefghijklmnopqrstuvwxyz")
UPPER = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
DIGITS = frozenset("0123456789")
ALNUM = LOWER | UPPER | DIGITS
NAME = re.compile(r"[A-Za-z0-9]+(?:[ _-][A-Za-z0-9]+)*")


# --- Forms -----------------------------------------------------------------

def words_of(name: str) -> list[str]:
    """The name's words: split at spaces, hyphens, underscores and camel humps."""
    out = []
    for part in re.split(r"[ _-]+", name):
        out += re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", part)
    return out


def generated_forms(name: str) -> list[str] | None:
    """The written forms of a name, or None for a name that can't generate them.

    A name generates its forms when it is letters and digits joined by single
    spaces, hyphens or underscores. A one-word name gives `Iris`, `iris`,
    `IRIS`, `iris-` and `iris_` (camel joins are the matching rule's). A name
    of several words gives itself with its first letter in either case, its
    lower, sentence and title case when it is spaced, and its joined forms:
    kebab, snake, camel, Pascal, upper snake and run together.
    """
    if not NAME.fullmatch(name):
        return None
    words = [w.lower() for w in words_of(name)]
    forms = [name, name[0].lower() + name[1:], name[0].upper() + name[1:]]
    if len(words) == 1:
        w = words[0]
        forms += [w, w.capitalize(), w.upper(), w + "-", w + "_"]
    else:
        if " " in name:
            lower = name.lower()
            forms += [lower, lower.capitalize(), " ".join(w.capitalize() for w in lower.split(" "))]
        forms += ["-".join(words), "_".join(words), words[0] + "".join(w.capitalize() for w in words[1:]),
                  "".join(w.capitalize() for w in words), "_".join(words).upper(), "".join(words),
                  "".join(words).upper()]
    seen, out = set(), []
    for f in forms:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def forms_of(entry: dict) -> list[str]:
    if "forms" in entry:
        return list(entry["forms"])
    return generated_forms(entry["old"]) or []


def _starts(text: str, i: int, form: str) -> bool:
    if i == 0:
        return True
    before, first = text[i - 1], form[0]
    if first in LOWER:
        return before not in ALNUM
    if first in UPPER:
        if len(form) > 1 and form[1] in LOWER:
            return True  # a capitalised word starts at any letter: a camel hump or an acronym's end
        return before not in UPPER and before not in DIGITS
    if first in DIGITS:
        return before not in DIGITS
    return True


def _end(text: str, j: int, form: str) -> int | None:
    """Where the match ends, or None when the form runs on into a word."""
    last, n = form[-1], len(text)
    if last in LOWER:
        for k, suffix in ((j, ""), (j + 1, "s"), (j + 2, "es")):
            if text[j:k] == suffix and (k >= n or (text[k] not in LOWER and text[k] not in DIGITS)):
                return k
        return None
    if last in UPPER:
        for k, suffix in ((j, ""), (j + 1, "S"), (j + 2, "ES")):
            if text[j:k] != suffix or k > n:
                continue
            if k < n and (text[k] in LOWER or text[k] in DIGITS):
                continue
            if k < n and text[k] in UPPER and not (k + 1 < n and text[k + 1] in LOWER):
                continue
            return k
        return None
    if last in DIGITS:
        return None if j < n and text[j] in DIGITS else j
    return j


def find_form(text: str, form: str) -> list[tuple[int, int]]:
    """Every place the form matches in the text, as (start, end)."""
    out, i = [], text.find(form)
    while i >= 0:
        if _starts(text, i, form):
            end = _end(text, i + len(form), form)
            if end is not None:
                out.append((i, end))
        i = text.find(form, i + 1)
    return out


def phrase_spans(text: str, phrases: list[str]) -> list[tuple[int, int]]:
    spans = []
    for p in phrases:
        i = text.find(p)
        while i >= 0:
            spans.append((i, i + len(p)))
            i = text.find(p, i + 1)
    return spans


def matches(text: str, forms: list[str], excepted: list[tuple[int, int]]) -> list[int]:
    """The starts of the forms' matches that no exception's span holds."""
    starts = set()
    for form in forms:
        for start, end in find_form(text, form):
            if not any(a <= start and end <= b for a, b in excepted):
                starts.add(start)
    return sorted(starts)


# --- The map ---------------------------------------------------------------

def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _strings(value, empty_ok=False) -> bool:
    return (isinstance(value, list) and all(isinstance(v, str) and v for v in value)
            and len(set(value)) == len(value) and (empty_ok or bool(value)))


def schema_problems(data) -> list[str]:
    """Every way the map breaks its schema. Unknown keys are refused."""
    if not isinstance(data, dict):
        return ["the map is not a JSON object"]
    out = []
    keys = {"about", "repositories", "exceptions", "entries"}
    if set(data) != keys:
        out.append(f"the map's keys are {sorted(data)}; they are {sorted(keys)}")
    if not isinstance(data.get("about"), str) or not data.get("about"):
        out.append("the map has no about")
    layout_keys = {"developer", "screens", "history", "third_party", "guard", "exceptions"}
    repositories = data.get("repositories")
    if not isinstance(repositories, dict) or not repositories:
        out.append("the map names no repository")
    else:
        for name, layout in repositories.items():
            where = f"repository {name!r}"
            if not isinstance(layout, dict) or set(layout) != layout_keys:
                out.append(f"{where}: its keys are {sorted(layout_keys)}")
                continue
            for key in layout_keys - {"exceptions"}:
                if not _strings(layout[key], empty_ok=True):
                    out.append(f"{where}: {key} is a list of distinct paths")
            exceptions = layout["exceptions"]
            if not isinstance(exceptions, list) or not all(
                    isinstance(e, dict) and set(e) == {"path", "note"}
                    and all(isinstance(e[k], str) and e[k] for k in e) for e in exceptions):
                out.append(f"{where}: each exception is a path with a note")
    phrases = data.get("exceptions")
    if not isinstance(phrases, list) or not all(
            isinstance(e, dict) and set(e) == {"phrase", "note"} and all(isinstance(e[k], str) and e[k] for k in e)
            for e in phrases):
        out.append("each of the map's exceptions is a phrase with a note")
    elif len({e["phrase"] for e in phrases}) != len(phrases):
        out.append("an exception's phrase is listed twice")
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        return out + ["the map has no entries"]
    seen = set()
    allowed = {"old", "new", "layers", "forms", "state", "note", "row"}
    for n, entry in enumerate(entries, 1):
        where = f"entry {n}"
        if not isinstance(entry, dict):
            out.append(f"{where}: not an object")
            continue
        if isinstance(entry.get("old"), str):
            where = f"entry {n} ({entry['old']})"
        for key in sorted(set(entry) - allowed):
            out.append(f"{where}: unknown key {key!r}")
        for key in ("old", "new", "layers", "state"):
            if key not in entry:
                out.append(f"{where}: no {key}")
        for key in ("old", "new", "note", "row"):
            if key in entry and (not isinstance(entry[key], str) or not entry[key]):
                out.append(f"{where}: {key} is a string")
        if "state" in entry and entry["state"] not in STATES:
            out.append(f"{where}: state is planned or done")
        layers = entry.get("layers")
        if "layers" in entry:
            if not _strings(layers) or not set(layers) <= set(LAYERS) | {"all"}:
                out.append(f"{where}: layers are screens, developer, internal or all")
            elif "all" in layers and len(layers) > 1:
                out.append(f"{where}: all stands alone")
        if "forms" in entry and not _strings(entry["forms"], empty_ok=True):
            out.append(f"{where}: forms is a list of distinct written forms")
        if "forms" not in entry and isinstance(entry.get("old"), str) and generated_forms(entry["old"]) is None:
            out.append(f"{where}: its old name can't generate forms, so it lists them")
        if all(isinstance(entry.get(k), str) for k in ("old", "new")) and _strings(layers or []):
            key = (entry["old"], entry["new"], tuple(sorted(layers)))
            if key in seen:
                out.append(f"{where}: the same old name, new name and layers as an earlier entry")
            seen.add(key)
    return out


def entry_layers(entry: dict) -> set[str]:
    return set(LAYERS) if "all" in entry["layers"] else set(entry["layers"])


# --- Paths -----------------------------------------------------------------

def glob(pattern: str) -> re.Pattern:
    """A path glob: `**` is any run of folders, `*` and `?` stay within one."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


class Layout:
    """A repository's paths, as the map names them."""

    def __init__(self, layout: dict):
        def compiled(patterns):
            return [glob(p) for p in patterns]
        self.developer = compiled(layout["developer"])
        self.screens = compiled(layout["screens"])
        self.history = compiled(layout["history"])
        self.third_party = compiled(layout["third_party"])
        self.guard = compiled(layout["guard"])
        self.exceptions = compiled(e["path"] for e in layout["exceptions"])

    @staticmethod
    def _in(path: str, patterns) -> bool:
        return any(p.match(path) for p in patterns)

    def live(self, path: str) -> bool:
        """A path retired names are read in: not history, a third party's, the guard's or an exception."""
        return not any(self._in(path, ps) for ps in (self.history, self.third_party, self.guard, self.exceptions))

    def private_read(self, path: str) -> bool:
        """A path private details are read in: everything but third parties' and the guard's own."""
        return not (self._in(path, self.third_party) or self._in(path, self.guard))

    def layers(self, path: str) -> set[str]:
        out = {"internal"}
        if self._in(path, self.developer):
            out.add("developer")
        if self._in(path, self.screens):
            out.add("screens")
        return out


def tracked(root: Path) -> list[str]:
    """The repository's files: tracked, and untracked but not ignored."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        env=dict(os.environ, GIT_OPTIONAL_LOCKS="0")).stdout
    names = sorted({os.fsdecode(n) for n in out.split(b"\0") if n})
    return [n for n in names if (root / n).is_file() and not (root / n).is_symlink()]


def read_text(path: Path) -> str | None:
    raw = path.read_bytes()
    if b"\0" in raw:
        return None
    return raw.decode("utf-8", errors="replace")


def line_of(starts: list[int], offset: int) -> int:
    return bisect_right(starts, offset)


def line_starts(text: str) -> list[int]:
    return [0] + [m.end() for m in re.finditer("\n", text)]


# --- Retired names ---------------------------------------------------------

class Entry:
    def __init__(self, n: int, data: dict):
        self.n, self.data = n, data
        self.old, self.new, self.state = data["old"], data["new"], data["state"]
        self.layers = entry_layers(data)
        self.forms = forms_of(data)
        self.needles = {f.lower() for f in self.forms}

    def reads(self, layers: set[str]) -> tuple[bool, bool]:
        """(read, enforced) for a path in these layers."""
        enforced = bool(self.layers & layers & {"internal", "developer"})
        return enforced or bool(self.layers & layers), enforced


class Retired:
    def __init__(self):
        self.counts: dict[int, dict[str, int]] = {}
        self.paths: dict[int, dict[str, int]] = {}
        self.findings: list[str] = []
        self.files = 0
        self.excepted: dict[str, int] = {}


def retired_names(root: Path, data: dict, repository: str, names: list[str] | None = None) -> Retired:
    layout = Layout(data["repositories"][repository])
    phrases = [e["phrase"] for e in data["exceptions"]]
    entries = [Entry(n, e) for n, e in enumerate(data["entries"], 1)]
    result = Retired()
    for e in entries:
        result.counts[e.n] = {"enforced": 0, "screens": 0}
        result.paths[e.n] = {}
    result.excepted = {p: 0 for p in phrases}
    for name in names if names is not None else tracked(root):
        if not layout.live(name):
            continue
        text = read_text(root / name)
        if text is None:
            continue
        result.files += 1
        for p in phrases:
            result.excepted[p] += text.count(p) + name.count(p)
        layers = layout.layers(name)
        lowered, lowered_name = text.lower(), name.lower()
        excepted = name_excepted = starts = None
        for e in entries:
            read, enforced = e.reads(layers)
            if not read or not e.forms:
                continue
            in_text = any(n in lowered for n in e.needles)
            in_name = any(n in lowered_name for n in e.needles)
            if not (in_text or in_name):
                continue
            hits = []
            if in_name:
                if name_excepted is None:
                    name_excepted = phrase_spans(name, phrases)
                hits += [("path", 0)] * len(matches(name, e.forms, name_excepted))
            if in_text:
                if excepted is None:
                    excepted, starts = phrase_spans(text, phrases), line_starts(text)
                hits += [("line", line_of(starts, s)) for s in matches(text, e.forms, excepted)]
            if not hits:
                continue
            result.counts[e.n]["enforced" if enforced else "screens"] += len(hits)
            result.paths[e.n][name] = result.paths[e.n].get(name, 0) + len(hits)
            if e.state == "done" and enforced:
                for kind, line in hits:
                    where = f"{name} (its path)" if kind == "path" else f"{name}:{line}"
                    result.findings.append(
                        f"{where}: {e.old!r} is retired from {', '.join(sorted(e.layers))}; say {e.new!r}")
    return result


# --- The glossary ----------------------------------------------------------

def _cells(line: str) -> list[str]:
    cells, current, code = [], "", False
    for ch in line.strip().strip("|"):
        if ch == "`":
            code = not code
        if ch == "|" and not code:
            cells.append(current.strip())
            current = ""
        else:
            current += ch
    return cells + [current.strip()]


def decided_renames(text: str) -> list[dict]:
    """The rows of the glossary's decided renames table: current, decided, layers."""
    _, found, section = text.partition("\n## Decided renames\n")
    if not found:
        raise ValueError("the glossary has no Decided renames section")
    section = section.split("\n## ", 1)[0]
    lines = [l for l in section.splitlines() if l.startswith("|")]
    if len(lines) < 3 or _cells(lines[0])[:3] != ["Current word", "Decided word", "Layer"]:
        raise ValueError("the Decided renames section has no table of current word, decided word and layer")
    rows = []
    for line in lines[2:]:
        cells = _cells(line)
        if len(cells) < 3:
            raise ValueError(f"a decided renames row has too few cells: {line}")
        layers = set()
        for word in re.split(r"[,;]", cells[2]):
            word = word.strip().lower()
            if word == "all":
                layers |= set(LAYERS)
            elif word in LAYERS:
                layers.add(word)
            else:
                raise ValueError(f"the row {cells[0]!r} names the layer {word!r}")
        rows.append({"current": cells[0], "decided": cells[1], "layers": layers})
    return rows


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def glossary_problems(data: dict, text: str) -> list[str]:
    """Where the map and the glossary's decided renames table disagree."""
    try:
        rows = decided_renames(text)
    except ValueError as error:
        return [str(error)]
    by_row: dict[str, list[dict]] = {}
    for entry in data["entries"]:
        if "row" in entry:
            by_row.setdefault(entry["row"], []).append(entry)
    out, current = [], {r["current"] for r in rows}
    for row in rows:
        entries = by_row.get(row["current"])
        if not entries:
            out.append(f"the glossary's decided renames row {row['current']!r} has no entry in the map")
            continue
        layers = set().union(*(entry_layers(e) for e in entries))
        if layers != row["layers"]:
            out.append(f"the row {row['current']!r} is retired from {sorted(row['layers'])}; "
                       f"its entries say {sorted(layers)}")
        for e in entries:
            if not _words(e["old"]) <= _words(row["current"]):
                out.append(f"the row {row['current']!r} doesn't name its entry's old name {e['old']!r}")
            if not _words(e["new"]) <= _words(row["decided"]):
                out.append(f"the row {row['current']!r} doesn't decide its entry's new name {e['new']!r}")
    for name in sorted(set(by_row) - current):
        out.append(f"the map's row {name!r} is no row of the glossary's decided renames")
    return out


# --- Private details -------------------------------------------------------

NAT64 = ipaddress.ip_network("64:ff9b::/96")


class Kind:
    def __init__(self, data: dict):
        self.kind, self.what = data["kind"], data["what"]
        self.pattern = re.compile(data["pattern"])
        self.allowed = data["allowed"]
        self.networks = ([ipaddress.ip_network(a) for a in self.allowed] if self.kind == "address" else [])
        # A value allowed in one file alone, with the reason it must stay there.
        self.allowed_at = {(a["path"], a["value"]) for a in data.get("allowed_at", [])}

    def counts(self, part: str) -> bool:
        if self.kind == "address":
            try:
                address = ipaddress.ip_address(part)
            except ValueError:
                return False
            if address.version == 6 and address in NAT64:
                # A NAT64 address is judged by the IPv4 address inside it.
                return self.counts(str(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)))
            if address.is_multicast or (address.version == 4 and part.endswith(".0")):
                return False
            if address.version == 6 and len([g for g in part.split(":") if g]) < 3:
                return False
            return address.is_global and not any(address in n for n in self.networks)
        return not any(fnmatchcase(part.lower(), a.lower()) for a in self.allowed)

    def find(self, text: str, path: str | None = None) -> list[int]:
        out = []
        for m in self.pattern.finditer(text):
            part = next((g for g in m.groups() if g is not None), m.group(0))
            if (path, part) in self.allowed_at or not self.counts(part):
                continue
            if self.kind == "email" and in_userinfo(text, m.start()):
                continue
            out.append(m.start())
        return out


def in_userinfo(text: str, start: int) -> bool:
    """Whether start lies in a URL's userinfo: after its :// and before its host's next /."""
    begin = start
    while begin > 0 and text[begin - 1] not in " \t\r\n\"'`<>()[]":
        begin -= 1
    word = text[begin:start]
    scheme = word.rfind("://")
    return scheme >= 0 and "/" not in word[scheme + 3:]


def private_schema_problems(data) -> list[str]:
    if not isinstance(data, dict) or set(data) != {"about", "kinds"} or not isinstance(data["kinds"], list):
        return ["the private-details patterns are an object of about and kinds"]
    out = []
    for n, k in enumerate(data["kinds"], 1):
        if not isinstance(k, dict) or not {"kind", "what", "pattern", "allowed"} <= set(k) <= {
                "kind", "what", "pattern", "allowed", "allowed_at"}:
            out.append(f"private-details kind {n}: its keys are kind, what, pattern, allowed and allowed_at")
            continue
        for a in k.get("allowed_at", []):
            if not isinstance(a, dict) or set(a) != {"path", "value", "why"} or not all(
                    isinstance(a[x], str) and a[x] for x in ("path", "value", "why")):
                out.append(f"private-details kind {k['kind']!r}: each allowed_at is a path, a value and why")
            elif not re.fullmatch(k["pattern"], a["value"]):
                out.append(f"private-details kind {k['kind']!r}: {a['path']}'s allowed value isn't one the pattern finds")
        try:
            Kind(k)
        except (re.error, ValueError, TypeError) as error:
            out.append(f"private-details kind {k.get('kind')!r}: {error}")
    return out


class Private:
    def __init__(self):
        self.counts: dict[str, int] = {}
        self.paths: dict[str, dict[str, int]] = {}
        self.lines: list[str] = []


def private_details(root: Path, data: dict, layout: Layout, names: list[str] | None = None) -> Private:
    kinds = [Kind(k) for k in data["kinds"]]
    result = Private()
    for k in kinds:
        result.counts[k.kind] = 0
        result.paths[k.kind] = {}
    for name in names if names is not None else tracked(root):
        if not layout.private_read(name):
            continue
        text = read_text(root / name)
        if text is None:
            continue
        starts = None
        for k in kinds:
            found = k.find(text, name)
            in_name = k.find(name)
            if not found and not in_name:
                continue
            result.counts[k.kind] += len(found) + len(in_name)
            result.paths[k.kind][name] = len(found) + len(in_name)
            if in_name:
                result.lines.append(f"{name} (its path): {k.what}")
            if found:
                starts = starts or line_starts(text)
                result.lines += [f"{name}:{line_of(starts, s)}: {k.what}" for s in found]
    return result


# --- Sync ------------------------------------------------------------------

def sync(source: Path, destination: Path, origin: str) -> str:
    """Copy the guard from a checkout of its source into destination, with a FROM line.

    The source is a clean Git checkout holding the guard's folder; its files
    become destination's, files destination has and the source lacks are
    removed, and FROM names the source's commit. Returns the FROM line.
    """
    def git(*arguments: str) -> str:
        return subprocess.run(["git", "-C", str(source), *arguments], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=True, text=True).stdout
    top = Path(git("rev-parse", "--show-toplevel").strip()).resolve()
    if git("status", "--porcelain", "--untracked-files=normal", "--", "."):
        raise ValueError(f"{source} has changes not committed; sync copies a commit")
    commit = git("rev-parse", "HEAD").strip()
    folder = source.resolve().relative_to(top).as_posix()
    names = [n for n in git("ls-files", "-z", "--", ".").split("\0") if n and n != "FROM"]
    if "map.json" not in names or "retired_names.py" not in names:
        raise ValueError(f"{source} holds no map.json and retired_names.py")
    destination.mkdir(parents=True, exist_ok=True)
    for old in destination.iterdir():
        if old.is_file() and old.name not in names and old.name != "FROM":
            old.unlink()
    for name in names:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((source / name).read_bytes())
        target.chmod((source / name).stat().st_mode & 0o777)
    line = f"FROM {origin} {commit} {folder or '.'}"
    (destination / "FROM").write_text(line + "\n", encoding="utf-8")
    return line


# --- The command -----------------------------------------------------------

def source_line() -> str:
    if FROM.is_file():
        return FROM.read_text(encoding="utf-8").strip()
    return "source: this repository"


def git_root() -> Path:
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, check=True, text=True).stdout.strip()
    return Path(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="check a repository (the default)")
    check.add_argument("--root", type=Path, help="the repository to read (default: the current one)")
    check.add_argument("--repository", default="core", help="its name in the map (default: core)")
    check.add_argument("--map", type=Path, default=MAP)
    check.add_argument("--private-details", type=Path, default=PRIVATE)
    check.add_argument("--glossary", type=Path, help="compare the map with this glossary's decided renames table")
    check.add_argument("--enforce-private-details", action="store_true",
                       help="fail on private details; the repository's own call turns it on once it is clean")
    check.add_argument("--counts", action="store_true", help="list each entry's count")
    check.add_argument("--paths", metavar="OLD", action="append", default=[],
                       help="list the paths and counts of the entries with this old name; private for private details")
    copy = sub.add_parser("sync", help="copy the guard from a checkout of its source, with a FROM line")
    copy.add_argument("source", type=Path, help="the guard's folder in a clean checkout of its source")
    copy.add_argument("--to", type=Path, default=HERE, help="where to copy it (default: this folder)")
    copy.add_argument("--origin", default="iris-agent-project/.github", help="the source's name for the FROM line")
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv if argv[:1] in (["check"], ["sync"]) else ["check", *argv])
    if args.command == "sync":
        try:
            print(sync(args.source, args.to, args.origin))
        except (ValueError, subprocess.CalledProcessError) as error:
            print(f"sync failed: {error}", file=sys.stderr)
            return 1
        return 0
    return run_check(args)


def run_check(args) -> int:
    root = (args.root or git_root()).resolve()
    data, patterns = load(args.map), load(args.private_details)
    problems = schema_problems(data) + private_schema_problems(patterns)
    if not problems and args.repository not in data["repositories"]:
        problems.append(f"the map has no layout for the repository {args.repository!r}")
    if problems:
        for p in problems:
            print(f"{args.map.name}: {p}")
        print(f"{len(problems)} problems: the map or the patterns break their schema.")
        return 1
    failed = False
    print(f"Retired names ({source_line()}), repository {args.repository}.")
    if args.glossary:
        disagree = glossary_problems(data, args.glossary.read_text(encoding="utf-8"))
        for p in disagree:
            print(p)
        failed |= bool(disagree)
        print(f"{len(disagree)} disagreements between the map and the glossary's decided renames."
              if disagree else "The map and the glossary's decided renames agree.")
    names = tracked(root)
    result = retired_names(root, data, args.repository, names)
    entries = data["entries"]
    done = [e for e in entries if e["state"] == "done"]
    planned_hits = sum(sum(result.counts[n].values()) for n, e in enumerate(entries, 1) if e["state"] == "planned")
    print(f"{len(entries)} entries: {len(entries) - len(done)} planned, {len(done)} done; "
          f"{result.files} live files read.")
    print(f"Planned: {planned_hits} occurrences, counted and not enforced.")
    if args.counts:
        for n, e in enumerate(entries, 1):
            c = result.counts[n]
            forms = "no forms: review holds it" if not forms_of(e) else f"{c['enforced']} enforced"
            print(f"  {e['state']:7} {e['old']!r} -> {e['new']!r} [{', '.join(e['layers'])}]: {forms}, "
                  f"{c['screens']} in screen paths, {len(result.paths[n])} files")
    if args.counts:
        for phrase, count in result.excepted.items():
            print(f"  exception {phrase!r}: {count} in live files, which pass")
    for old in args.paths:
        if old == "private":
            continue
        for n, e in enumerate(entries, 1):
            if e["old"] == old:
                print(f"  {old!r} -> {e['new']!r}:")
                for path, count in sorted(result.paths[n].items()):
                    print(f"    {path}: {count}")
    for f in result.findings:
        print(f)
    failed |= bool(result.findings)
    print(f"Done: {len(result.findings)} found." if result.findings else "Done: nothing found.")
    private = private_details(root, patterns, Layout(data["repositories"][args.repository]), names)
    summary = ", ".join(f"{k.kind} {private.counts[k.kind]} in {len(private.paths[k.kind])} files"
                        for k in (Kind(k) for k in patterns["kinds"]))
    total = sum(private.counts.values())
    if "private" in args.paths:
        for kind, paths in private.paths.items():
            for path, count in sorted(paths.items()):
                print(f"  {kind}: {path}: {count}")
    if args.enforce_private_details:
        for line in private.lines:
            print(line)
        failed |= bool(total)
        print(f"Private details (enforced): {summary}.")
    else:
        print(f"Private details (counted, not enforced): {summary}.")
    print("Retired names check failed." if failed else "Retired names check passed.")
    return int(failed)
