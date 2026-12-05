# Contributing to crystal-studio-api

This page is for working on the API's own source. To write an adapter *against*
the API, see [docs/writing-an-adapter.md](docs/writing-an-adapter.md) instead.

## Setting up

Clone the repository:

```bash
git clone https://github.com/ricccec/crystal-studio-api
```

Then install it in editable mode, with the optional static-check tools enabled.
Also install `pret-toolkit` and `crystal-studio`, naming them by URL, because
neither is on PyPI:

```bash
cd crystal-studio-api
python3 -m venv .venv && . .venv/bin/activate
pip install git+https://github.com/ricccec/pret-toolkit \
            git+https://github.com/ricccec/crystal-studio \
            -e '.[checks]'
```

> Name the two repos and `-e '.[checks]'` in the same `pip install`: pip
> resolves the bare dependency names only against URLs given in the same
> command.

Some test cases check the API against every adapter installed, and this repo
ships none. That is why the command installs crystal-studio too: it comes with
two adapters.

## Running the tests

The suite runs on [`pret-test`](https://github.com/ricccec/pret-toolkit/blob/main/docs/pret-test.md),
which comes with pret-toolkit:

```bash
pret-test               # pyflakes and mypy, then the tests, against the pinned trees
pret-test --checks      # only the static checks
pret-test --worktree    # the tests against your own checkouts, edits and all
```

The tests pin one disassembly tree, [pret/pokecrystal](https://github.com/pret/pokecrystal)
at `31880ea`, in `pyproject.toml` under `[tool.pret-test.upstreams]`.

## Before you open a pull request

- `pret-test` passes, with no new skips you can't explain.
- A change to a protocol or a record is a change to every adapter. Check it
  against [crystal-studio](https://github.com/ricccec/crystal-studio) and
  [pokeprism-devtools](https://github.com/ricccec/pokeprism-devtools) too.
