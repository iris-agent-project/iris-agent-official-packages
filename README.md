# My Agent's official packages

This repository holds the extension packages that The My Agent Project makes. My Agent is a self-hosted platform for a personal AI agent. A package is what an administrator adds to an instance of My Agent: one folder whose top holds a manifest, `manifest.json`.

The My Agent Project writes this repository. Each package is one folder:

| Folder | Package |
|---|---|
| [`1password`](1password/README.md) | 1Password: lets agents use the logins and keys an account keeps in 1Password, and saves new ones there |
| [`firecrawl-search`](firecrawl-search/manifest.json) | Firecrawl search: the tools `web_search` and `web_extract` through Firecrawl, with the account's own key, for heavier use |
| [`google`](google/manifest.json) | Google: tools that read and change events in Google Calendar and tasks in Google Tasks, with the account's own Google account |
| [`home-assistant`](home-assistant/README.md) | Home Assistant: lets agents check an account's home and control everyday things in it, through the account's own Home Assistant |
| [`tailscale`](tailscale/README.md) | Tailscale: lets the people of an instance reach it from away, through their own Tailscale network |

## How a package reaches an instance

A package here isn't offered to any instance until the project's catalogue names it. The catalogue is a list in its own repository, [iris-agent-package-catalogue](https://github.com/iris-agent-project/iris-agent-package-catalogue). Each line of the list names a folder of this repository, one commit and the package's digest.

A push to this repository publishes nothing by itself. The push reaches instances when the project moves the package's line to the pushed commit. A line moves only to a higher version.

A package is its folder at one commit, with no archive. An instance builds nothing and fetches no dependency. A file outside a package's folder, such as this page, isn't part of any package.

## Check a package

You check a package with the My Agent SDK's conformance run, which proves the package against a fake of each service it reaches. The SDK carries no fake of any service: each package brings its own, in its folder's `fakes/`, and its `conformance.json` names them. With the SDK installed, run this command from the repository's top:

```sh
my-agent-sdk check firecrawl-search
```

The `1password` and `tailscale` packages carry a compiled library, which only the project's own packages may. Check them on Linux, and say they're the project's:

```sh
my-agent-sdk check --official 1password
my-agent-sdk check --official tailscale
```

The `home-assistant` package is made for the next version of the SDK, which no release serves yet:

```sh
my-agent-sdk check --next home-assistant
```

[`build/1password`](build/1password/README.md) and [`build/tailscale`](build/tailscale/README.md) say how each library is built, and pin what goes in and what comes out.

The tests in `tests/` go further than the run: they test each package's program and each of its fakes, and run each package's conformance run. They aren't part of any package. To run them, run this command from the repository's top with the release's Python, 3.14, and the SDK installed:

```sh
python3.14 -m unittest discover -s tests -t .
```

## The retired-names guard

[`tools/retired-names/`](tools/retired-names/README.md) is a synced copy of the rebrand's guard, which keeps retired names from coming back. Its one source is the organization's `.github` repository. That repository is private until the repositories open, and a public repository can't use a private repository's action, so this one runs the copy instead, in [its workflow](.github/workflows/checks.yml). The copy's `FROM` file names the `.github` commit it came from. Don't edit the copy: change `.github`, then sync. Once `.github` is public, the workflow uses its action and the copy goes.

## Licence

This repository is licensed under the [Apache License 2.0](LICENSE).
