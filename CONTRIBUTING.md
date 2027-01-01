# Contributing

Issues and pull requests are welcome. A security problem goes through [SECURITY.md](SECURITY.md), never into a
public issue.

## Run the checks

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
mypy          # strict: the package, the examples and the README's write examples
```

They need Python 3.10 or newer, and no store and no token.

## Rules of the road

- **The SDK is a client of the public contract.** It does what the files in `contract/` say and never relies on
  behaviour that isn't in them. These files come from the store's software: please don't edit them by hand.
- **Both clients move together.** `Shop` and `AsyncShop` get the same methods, and every new operation gets a method,
  models and tests.
- **Writes stay careful.** A retry can't repeat a change, and a two-step write shows its effect before it is confirmed.
- **The README runs.** The tests check its examples, so change both together.
- **Failing test first.** A fix comes with a test that fails without it. Never weaken an assertion to get a green run.
- **No secrets, no real stores.** Use `.example` hosts and obviously fake tokens, and no buyer's or merchant's data.
- **Write it down.** Add a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).
