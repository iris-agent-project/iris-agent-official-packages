# Agents in this repository

This repository is part of The My Agent Project. Before you change anything, read `AGENTS.md` and `docs/foundations.md` in `iris-agent-core`, then this repository's `README.md`. They apply here.

## What belongs in a package

Read `docs/extensions.md` in `iris-agent-core` before you design, build or change a package. It's the one home of the boundary, and says where each piece of an extension goes.

In short: everything about a provider goes in its package here, its limits, cached answers, errors, sign-in and fake included. My Agent's core knows nothing about any package, and a package talks to it only through the SDK.

## Past work and where to write

The project keeps its spikes, research, notes and history in its private `maintainers` repository, the project's record, checked out beside this one.

- Before you design or change anything, read its `core/INDEX.md` and open every source your work touches.
- Before you write down an experiment, something seen while trying the product, or research, read its `project-map.md`. That says where each goes.
- Without access, say so, and put your notes in the pull request or issue.

Never put server numbers or addresses, machine names, home paths or personal details in this repository, and never link from it into `maintainers`.
