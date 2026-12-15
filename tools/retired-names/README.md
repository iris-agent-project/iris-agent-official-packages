<!-- context: current -->
# Retired names

The rebrand's guard. It keeps the names the project retires from coming back, and counts private details. It comes from the `prepare-the-rebrand` change: the [rename map](https://github.com/iris-agent-project/iris-agent-core/blob/main/openspec/changes/prepare-the-rebrand/design.md#rename-map-is-data), the [system-in-code rule](https://github.com/iris-agent-project/iris-agent-core/blob/main/openspec/changes/prepare-the-rebrand/design.md#system-in-code), the [one source](https://github.com/iris-agent-project/iris-agent-core/blob/main/openspec/changes/prepare-the-rebrand/design.md#guard-one-source) and the [private-details check](https://github.com/iris-agent-project/iris-agent-core/blob/main/openspec/changes/prepare-the-rebrand/design.md#private-details-check).

## Where it lives

This folder, in the organization's `.github` repository, is the guard's one source. Every repository runs it, in one of two ways:

- **The step:** a private repository of the organization uses this folder as an action, at a pinned commit, after checking itself out. `.github` allows the organization's repositories to use its actions.

  ```yaml
  - uses: iris-agent-project/.github/retired-names@<commit>
    with:
      repository: cloud
  ```

- **A synced copy:** `sync` copies this folder into a repository with a `FROM` line naming the `.github` commit. Core keeps one, at `tools/retired-names/`, because its local checks run offline. The two public repositories, the packages and the catalogue, keep one there too, because a public repository can't use a private repository's action. Their copies go once `.github` is public, and they use the step instead.

A copy is never edited by hand. Change this folder, then sync each copy. `.github`'s scheduled job lists the organization's repositories and the commit each runs, and fails on one that doesn't run the guard, runs a copy that differs from its commit, or runs a commit behind a done entry.

Nothing in this folder reads outside it, except the repository it checks. A repository's paths are data in the map, under the repository's name. Without a `FROM` file, the check reports this repository as its source.

## Files

| File | What it is |
|---|---|
| `map.json` | The rename map: every retired name, what replaces it and where, and each repository's paths |
| `private-details.json` | The general private-details patterns. The project's own patterns never sit in a repository that opens. |
| `forms-cases.json` | The cases the matching rule passes. The Go copy checker's tests read them too. |
| `retired_names.py` | The check, the map-and-glossary comparison and the sync |
| `check`, `sync` | The commands |
| `action.yml` | The step a repository's workflow uses |
| `retired_names_test.py` | The break-it tests |

## Run it

In core, `tools/repo-check` runs it. To run it alone, from the repository's root, with the folder where the repository keeps it (`tools/retired-names` in a copy, `retired-names` here):

```sh
tools/retired-names/check --glossary docs/glossary.md
tools/retired-names/check --counts
tools/retired-names/check --paths listener
tools/retired-names/check --repository packages
python3 -B -m unittest discover -s tools/retired-names -p "*_test.py"
tools/retired-names/sync ../.github/retired-names
```

- `--counts` lists each entry's count.
- `--paths OLD` lists the paths of the entries with that old name. `--paths private` lists the paths where private details are counted.
- `--enforce-private-details` fails on any private detail. A repository turns it on once it's clean.
- `--repository NAME` picks the repository's paths in the map: `core`, `.github`, `cloud`, `website`, `packages` or `catalogue`. The default is `core`.
- `sync SOURCE` copies the guard from `SOURCE`, the folder in a clean checkout of `.github`, into this folder, and writes `FROM`.

## The map

Each entry has:

- `old` and `new`.
- `layers`: `screens`, `developer`, `internal` or `all`.
- `forms`: the written forms to match. Without `forms`, they're generated from the old name. An empty list means no written form can tell the name from an ordinary word, so review holds it.
- `state`: `planned` or `done`. Every entry starts planned. The rename pass flips each one to done in the PR that completes it.
- `note`, optional.
- `row`, for an entry from the glossary's decided renames: that row's current word, exactly as the table gives it.

The map is strict. An unknown key, a missing state or a layer that doesn't exist fails the check.

## The rules

- **A planned entry** is counted and never fails.
- **A done entry** fails wherever a form of its old name appears in a live path of a layer it names. The `internal` and `all` layers read every live path. The `developer` layer reads the repository's developer paths. A file's path is read as well as its text.
- **The screens layer** is held by each client's copy checker, which reads only what a screen shows. In core that's `server/internal/webserve/copycheck`. This check only counts a screens entry, in the repository's screen paths.
- **History keeps its words.** The history paths, third parties' files and the guard's own files are never read for retired names. An exception is a path or an exact phrase in the map, never a marker in a file.
- **A form matches where its ends meet a word's ends**, a camel join included. `iris` matches in `irisDir`, `load_iris` and `iris-package`. `Iris` matches in `AskedByIris`. Neither matches in `osiris` or `Irish`. A form that ends in a letter also matches its plural, in its own case: `iris` matches `irises`, and `IRIS` matches `IRISES`. Run-together names such as Go's `addonbroker` give no word boundary, so they're listed as forms.
- **Private details** are counted in every file, history included, except third parties' and the guard's own. Reports give counts, paths and lines, never the matched text.
- **The map and the glossary agree.** With `--glossary`, each row of the glossary's [decided renames](https://github.com/iris-agent-project/iris-agent-core/blob/main/docs/glossary.md#decided-renames) table must be one or more entries' `row`, with the same layers. The row's current words must hold each entry's old name, and its decided words each entry's new one.
